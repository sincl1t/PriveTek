"""Same-origin account API. Never accepts caller-supplied job owners or file paths."""
import json
import os
import re
import secrets
import job_store
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.encoders import jsonable_encoder
from starlette.concurrency import run_in_threadpool
import account_crypto as crypto
import account_store as store
import email_sender
import acquisition

router = APIRouter()
COOKIE = '__Host-privetek_session'
ASSETS = Path(__file__).parent / 'account_ui'
HEADERS = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
           'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY',
           'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}


def ready():
    if not crypto.enabled():
        raise HTTPException(404, 'Личный кабинет пока не подключён')
    try:
        crypto.validate_settings()
    except Exception:
        raise HTTPException(503, 'Личный кабинет ещё не настроен') from None


def origin(request):
    if request.headers.get('origin') != os.getenv('ACCOUNT_ORIGIN') or request.headers.get('sec-fetch-site') == 'cross-site':
        raise HTTPException(403, 'Откройте личный кабинет на сайте PriveTek')


def result(data, status=200):
    return JSONResponse(jsonable_encoder(data), status_code=status, headers=HEADERS)


async def body(request, max_bytes=4096):
    if request.headers.get('content-type', '').split(';')[0] != 'application/json':
        raise HTTPException(415, 'Ожидается JSON')
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > max_bytes:
            raise HTTPException(413, 'Слишком большой запрос')
    try:
        value = json.loads(content)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (ValueError, UnicodeError):
        raise HTTPException(400, 'Не удалось прочитать запрос') from None


def address(data):
    try:
        value = data.get('email')
        if not isinstance(value, str) or len(value) > 254:
            raise ValueError()
        return email_sender.mailbox(value.strip()).casefold()
    except Exception:
        raise HTTPException(422, 'Введите корректный email') from None


def quota(request, email, action, per_email=5):
    # Never trust client-supplied X-Forwarded-For. Configure trusted proxy at uvicorn.
    ip = request.client.host if request.client else 'unknown'
    if not store.quota([(action + ':email', email, per_email),
                        (action + ':ip', ip, 30), ('account:global', 'all', 300)]):
        raise HTTPException(429, 'Слишком много попыток. Повторите через час', headers={'Retry-After': '3600'})


def issue(data, request, purpose):
    email = address(data)
    quota(request, email, 'code', 3)
    pending_hash = None
    if purpose == 'register':
        try:
            pending_hash = crypto.password_hash(data.get('password'))
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
    email_sender.validate_settings()
    challenge = secrets.token_hex(24)
    code = ''.join(secrets.choice('0123456789') for _ in range(8))
    if store.put_code(challenge, email, purpose, crypto.digest('code', challenge + ':' + code), pending_hash):
        try:
            email_sender.send_account_code(email, code, purpose)
        except Exception:
            store.cancel_code(challenge)
            raise HTTPException(503, 'Не удалось отправить код. Попробуйте позже') from None
    if purpose == 'register':
        acquisition.safe(acquisition.bind_challenge, request, challenge)
    # Uniform HTTP response even when the account exists / does not exist.
    return result(dict(challenge_id=challenge, expires_in=600,
                       message='Если действие доступно для этого адреса, код придёт на почту. Проверьте также папку «Спам».'))


def identify(request, mutation=False):
    token = request.cookies.get(COOKIE, '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
        raise HTTPException(401, 'Войдите в личный кабинет')
    user = store.session(crypto.digest('session', token))
    if not user:
        raise HTTPException(401, 'Сессия завершилась. Войдите снова')
    if mutation:
        supplied = request.headers.get('x-csrf-token', '')
        if not secrets.compare_digest(supplied.encode(), crypto.digest('csrf', token).encode()):
            raise HTTPException(403, 'Обновите страницу и повторите действие')
    return user, token


def session_response(request, token):
    previous = request.cookies.get(COOKIE)
    if previous:
        store.logout(crypto.digest('session', previous))
    response = result(dict(message='Вы вошли'))
    response.set_cookie(COOKIE, token, max_age=7 * 86400, secure=True, httponly=True, samesite='strict', path='/')
    return response


def action(data, request, name):
    ready()
    if name in ('sms-start', 'sms-verify'):
        import sms_provider
        if not sms_provider.configured():
            raise HTTPException(404, 'Вход по SMS пока не подключён')
    store.cleanup()
    if name in ('sms-start', 'sms-verify'):
        import phone_auth
        import sms_provider
        if not sms_provider.configured():
            raise HTTPException(404, 'Вход по SMS пока не подключён')
        if name == 'sms-start':
            phone = data.get('phone')
            from search_inputs import normalize_phone
            try:
                phone = normalize_phone(phone)
            except (ValueError, TypeError):
                raise HTTPException(422, 'Укажите номер с кодом страны') from None
            if not phone:
                raise HTTPException(422, 'Укажите номер с кодом страны')
            quota(request, phone, 'sms-send', 3)
            try:
                challenge = phone_auth.issue(phone, 'login')
            except ValueError as error:
                raise HTTPException(429, str(error)) from None
            return result(dict(challenge_id=challenge, expires_in=300,
                message='Если номер подключён и входит в пилот, код придёт по SMS. Принятие запроса не подтверждает доставку.'))
        challenge, code = data.get('challenge_id'), data.get('code')
        quota(request, str(challenge), 'sms-verify', 10)
        token = secrets.token_urlsafe(32)
        outcome = phone_auth.redeem(challenge, code, 'login', session_hash=crypto.digest('session', token))
        if not outcome:
            raise HTTPException(400, 'Код неверен, истёк или не подтверждён. Можно войти по email')
        if isinstance(outcome, tuple):
            import account_mfa
            challenge, email_code = outcome
            try:
                with job_store.connect() as db:
                    row = db.execute('SELECT u.email FROM privetek_users u JOIN privetek_mfa_challenges c ON c.user_id=u.id WHERE c.token_hash=%s',
                                     (crypto.digest('mfa-login', challenge),)).fetchone()
                quota(request, row['email'], 'mfa-email-send', 5)
                email_sender.send_account_code(row['email'], email_code, 'mfa')
            except HTTPException:
                account_mfa.cancel_login(challenge)
                raise
            except Exception:
                account_mfa.cancel_login(challenge)
                raise HTTPException(503, 'Не удалось отправить второй фактор. Войдите по email') from None
            return result(dict(mfa_required=True, method='email', challenge_id=challenge, expires_in=300))
        if isinstance(outcome, str):
            return result(dict(mfa_required=True, challenge_id=outcome, expires_in=300))
        return session_response(request, token)
    if name in ('register', 'forgot-password'):
        return issue(data, request, 'register' if name == 'register' else 'reset')
    if name in ('verify', 'reset-password'):
        challenge, code = data.get('challenge_id', ''), data.get('code', '')
        if not isinstance(challenge, str) or not re.fullmatch(r'[0-9a-f]{48}', challenge) or not isinstance(code, str) or not re.fullmatch(r'[0-9]{8}', code):
            raise HTTPException(422, 'Введите восьмизначный код из письма')
        # In addition to the persistent five-attempt challenge bound, cap verification work.
        quota(request, challenge, 'verify', 10)
        new_hash = None
        if name == 'reset-password':
            try:
                new_hash = crypto.password_hash(data.get('password'))
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
        if not store.redeem(challenge, crypto.digest('code', challenge + ':' + code),
                            'register' if name == 'verify' else 'reset', new_hash):
            raise HTTPException(400, 'Код неверен, истёк или уже использован. Запросите новый')
        return result(dict(message='Email подтверждён. Теперь можно войти.' if name == 'verify' else 'Пароль изменён. Войдите с новым паролем.'))
    if name == 'login':
        email = address(data)
        quota(request, email, 'login', 10)
        password = data.get('password')
        if not isinstance(password, str) or not 1 <= len(password) <= 128:
            raise HTTPException(401, 'Неверный email или пароль')
        token = secrets.token_urlsafe(32)
        outcome = store.login(email, password, crypto.digest('session', token))
        if not outcome:
            raise HTTPException(401, 'Неверный email или пароль; email должен быть подтверждён')
        if isinstance(outcome, tuple):
            import account_mfa
            challenge, code = outcome
            try:
                quota(request, email, 'mfa-email-send', 5)
                email_sender.send_account_code(email, code, 'mfa')
            except HTTPException:
                account_mfa.cancel_login(challenge)
                raise
            except Exception:
                account_mfa.cancel_login(challenge)
                raise HTTPException(503, 'Не удалось отправить код входа. Попробуйте позже') from None
            return result(dict(mfa_required=True, method='email', challenge_id=challenge, expires_in=300))
        if isinstance(outcome, str):
            return result(dict(mfa_required=True, challenge_id=outcome, expires_in=300))
        return session_response(request, token)
    if name == 'mfa-verify':
        import account_mfa
        challenge, code = data.get('challenge_id'), data.get('code')
        if not isinstance(challenge, str) or not re.fullmatch(r'[0-9a-f]{48}', challenge) or not isinstance(code, str) or len(code) > 64:
            raise HTTPException(422, 'Введите код входа или резервный код')
        quota(request, challenge, 'mfa-login', 10)
        token = secrets.token_urlsafe(32)
        if not account_mfa.finish_login(challenge, code.strip(), crypto.digest('session', token)):
            raise HTTPException(400, 'Код неверен, уже использован или вход истёк. Проверьте код или начните вход заново')
        return session_response(request, token)
    if name == 'logout':
        _, token = identify(request, mutation=True)
        store.logout(crypto.digest('session', token))
        response = result(dict(message='Вы вышли'))
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite='strict', path='/')
        return response
    raise HTTPException(404, 'Действие не найдено')


@router.post('/api/account/auth/{name}')
async def auth(name: str, request: Request):
    ready()
    origin(request)
    data = await body(request)
    try:
        return await run_in_threadpool(action, data, request, name)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, 'Сервис временно недоступен. Попробуйте позже') from None


@router.get('/api/account/auth/capabilities')
def auth_capabilities():
    import sms_provider
    ready()
    return result(dict(sms_login=sms_provider.configured()))


@router.get('/api/account/phone')
def phone_status(request: Request):
    import phone_auth
    import sms_provider
    ready()
    user, _ = identify(request)
    if not sms_provider.configured():
        return result(dict(available=False, linked=False, masked_phone=None))
    return result(dict(available=True, **phone_auth.status(user['id'])))


@router.post('/api/account/phone/{action}')
async def phone_manage(action: str, request: Request):
    import phone_auth
    import sms_provider
    ready()
    origin(request)
    user, _ = identify(request, mutation=True)
    if not sms_provider.configured():
        raise HTTPException(404, 'SMS пока не подключены')
    data = await body(request)
    def execute():
        quota(request, user['email'], 'sms-manage', 5)
        if action == 'verify':
            if not phone_auth.redeem(data.get('challenge_id'), data.get('code'), 'bind', user_id=user['id']):
                raise HTTPException(400, 'Код неверен или истёк')
            return result(dict(message='Телефон подтверждён'))
        with job_store.connect() as db:
            row = db.execute('SELECT password_hash FROM privetek_users WHERE id=%s', (user['id'],)).fetchone()
        if not row or not crypto.password_matches(row['password_hash'], data.get('password')):
            raise HTTPException(400, 'Проверьте пароль')
        if action == 'start' and data.get('consent') is True:
            try:
                challenge = phone_auth.issue(data.get('phone'), 'bind', user['id'])
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
            return result(dict(challenge_id=challenge, message='Если номер доступен для пилота, код придёт по SMS.'))
        if action == 'delete':
            with job_store.connect() as db:
                db.execute('SELECT id FROM privetek_users WHERE id=%s FOR UPDATE', (user['id'],))
                db.execute('DELETE FROM privetek_account_phones WHERE user_id=%s', (user['id'],))
                db.execute('DELETE FROM privetek_phone_codes WHERE user_id=%s', (user['id'],))
            return result(dict(message='Телефон отвязан. Вход по email сохранён'))
        raise HTTPException(422, 'Подтвердите согласие и выберите действие')
    try:
        return await run_in_threadpool(execute)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, 'Не удалось выполнить действие с телефоном') from None


@router.delete('/api/account/me')
async def remove_account(request: Request):
    ready()
    origin(request)
    data = await body(request)

    def execute():
        user, token = identify(request, mutation=True)
        if data.get('confirmed') is not True:
            raise HTTPException(422, 'Подтвердите удаление аккаунта и его данных')
        quota(request, user['email'], 'account-delete')
        if not store.delete_account(user['id'], user['email_key'],
                                    crypto.digest('session', token), data.get('password')):
            raise HTTPException(400, 'Проверьте пароль и повторите попытку')
        from guest_order import clear
        response = result(dict(message='Аккаунт и связанные данные в личном кабинете удалены.'))
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite='strict', path='/')
        clear(response)
        return response

    try:
        return await run_in_threadpool(execute)
    except store.AccountDeletionBusy:
        raise HTTPException(409, 'Дождитесь окончания проверки или отправки письма и повторите удаление.') from None
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, 'Не удалось удалить аккаунт. Попробуйте позже.') from None


@router.get('/api/account/me')
def me(request: Request):
    ready()
    user, token = identify(request)
    import profile_search
    payload = dict(email=user['email'], csrf_token=crypto.digest('csrf', token))
    if profile_search.enabled():
        payload['profile_search_enabled'] = True
    return result(payload)


@router.get('/api/account/subscriptions')
def subscriptions_get(request: Request):
    import subscription_store
    ready()
    user, _ = identify(request)
    try:
        return result(subscription_store.read(user['id']))
    except Exception:
        raise HTTPException(503, 'Не удалось загрузить подписки') from None


@router.put('/api/account/subscriptions')
async def subscriptions_put(request: Request):
    import subscription_store
    ready()
    origin(request)
    user, _ = identify(request, mutation=True)
    data = await body(request, max_bytes=65536)
    try:
        data = subscription_store.normalize(data)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    try:
        return result(await run_in_threadpool(subscription_store.save, user['id'], data))
    except subscription_store.Conflict:
        raise HTTPException(409, 'Список изменён в другом окне. Загрузите сохранённый список перед повторным сохранением') from None
    except Exception:
        raise HTTPException(503, 'Не удалось сохранить подписки') from None


@router.get('/api/account/profile')
def profile_get(request: Request):
    import account_profile
    ready()
    user, _ = identify(request)
    try:
        return result(dict(email=user['email'], email_verified=True, **account_profile.read(user['id'])))
    except Exception:
        raise HTTPException(503, 'Не удалось загрузить профиль. Попробуйте позже') from None


@router.put('/api/account/profile')
async def profile_put(request: Request):
    import account_profile
    ready()
    origin(request)
    user, _ = identify(request, mutation=True)
    data = await body(request)
    try:
        profile = account_profile.normalize(data)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    try:
        return result(await run_in_threadpool(account_profile.save, user['id'], profile))
    except Exception:
        raise HTTPException(503, 'Не удалось сохранить профиль. Попробуйте позже') from None


@router.get('/api/account/profile/avatar')
def profile_avatar_get(request: Request):
    import account_profile
    ready()
    user, _ = identify(request)
    try:
        content = account_profile.get_avatar(user['id'])
    except Exception:
        raise HTTPException(503, 'Не удалось загрузить аватар') from None
    if content is None:
        raise HTTPException(404, 'Фотография профиля не загружена')
    return Response(content, media_type='image/jpeg', headers={**HEADERS, 'Content-Disposition': 'inline'})


@router.put('/api/account/profile/avatar')
async def profile_avatar_put(request: Request):
    import account_avatar
    import account_profile
    ready()
    origin(request)
    user, _ = identify(request, mutation=True)
    if request.headers.get('content-type', '').split(';')[0].lower() not in account_avatar.MIME_TYPES:
        raise HTTPException(415, 'Выберите JPEG, PNG или WebP')
    await run_in_threadpool(quota, request, user['email'], 'avatar-upload', 10)
    if not account_avatar.UPLOAD_SLOTS.acquire(blocking=False):
        raise HTTPException(429, 'Сейчас загружаются другие фотографии. Попробуйте через несколько секунд')
    try:
        content = bytearray()
        async for chunk in request.stream():
            if len(chunk) > account_avatar.MAX_UPLOAD - len(content):
                raise HTTPException(413, 'Размер фотографии — до 5 МБ')
            content.extend(chunk)
        try:
            photo = await run_in_threadpool(account_avatar.canonicalize, bytes(content))
        except account_avatar.AvatarBusy:
            raise HTTPException(429, 'Обрабатывается другая фотография. Попробуйте через несколько секунд') from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        try:
            return result(await run_in_threadpool(account_profile.set_avatar, user['id'], photo))
        except Exception:
            raise HTTPException(503, 'Не удалось сохранить фотографию. Попробуйте позже') from None
    finally:
        account_avatar.UPLOAD_SLOTS.release()


@router.delete('/api/account/profile/avatar')
def profile_avatar_delete(request: Request):
    import account_profile
    ready()
    origin(request)
    user, _ = identify(request, mutation=True)
    try:
        return result(account_profile.set_avatar(user['id'], None))
    except Exception:
        raise HTTPException(503, 'Не удалось удалить фотографию. Попробуйте позже') from None


@router.get('/api/account/security')
def security_status(request: Request):
    import account_mfa
    ready()
    user, _ = identify(request)
    return result(account_mfa.status(user['id']))


def security_action(data, request, name):
    import account_mfa
    ready()
    user, token = identify(request, mutation=True)
    quota(request, user['email'], 'mfa-manage', 10)
    session_hash = crypto.digest('session', token)
    if name == 'setup':
        secret = account_mfa.setup(user['id'], data.get('password'), session_hash)
        if secret is None:
            raise HTTPException(400, 'Проверьте пароль; 2FA уже может быть включена')
        import base64
        import pyotp
        import qrcode
        import qrcode.image.svg
        uri = pyotp.TOTP(secret).provisioning_uri(name=user['email'], issuer_name='PriveTek')
        qr = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathFillImage).to_string()
        return result(dict(secret=secret, qr_data='data:image/svg+xml;base64,' + base64.b64encode(qr).decode(), expires_in=600))
    code = data.get('code')
    if not isinstance(code, str) or len(code) > 64:
        raise HTTPException(422, 'Введите код подтверждения')
    if name == 'confirm':
        codes = account_mfa.confirm(user['id'], session_hash, code.strip())
    elif name == 'enable-email':
        codes = account_mfa.enable_email(user['id'], data.get('password'), code.strip(), session_hash)
    elif name in ('disable', 'recovery'):
        codes = account_mfa.manage(user['id'], data.get('password'), code.strip(), session_hash, disable=name == 'disable')
    else:
        raise HTTPException(404, 'Действие не найдено')
    if codes is None:
        raise HTTPException(400, 'Проверьте пароль и код, который требуется для текущего способа защиты')
    return result(dict(enabled=name != 'disable', recovery_codes=codes))


@router.post('/api/account/security/{name}')
async def security_change(name: str, request: Request):
    ready()
    origin(request)
    data = await body(request)
    try:
        return await run_in_threadpool(security_action, data, request, name)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, 'Не удалось изменить настройки защиты. Попробуйте позже') from None


@router.get('/api/account/jobs')
def jobs(request: Request, offset: int = 0):
    ready()
    user, _ = identify(request)
    if not 0 <= offset <= 10000:
        raise HTTPException(422, 'Неверная страница')
    return result(store.list_jobs(user['email_key'], offset=offset))


@router.get('/api/account/jobs/{job_id}/report')
def download(job_id: str, request: Request):
    ready()
    user, _ = identify(request)
    if not re.fullmatch(r'[0-9a-f]{32}', job_id):
        raise HTTPException(404, 'Отчёт не найден')
    content = store.report(user['email_key'], job_id)
    if content is None:
        raise HTTPException(404, 'Отчёт не найден или срок хранения истёк')
    acquisition.safe(acquisition.download, user, job_id)
    return Response(content, media_type='application/pdf', headers={**HEADERS,
                    'Content-Disposition': 'attachment; filename="PriveTek-report.pdf"'})


@router.delete('/api/account/jobs/{job_id}/report')
def remove_report(job_id: str, request: Request):
    ready()
    origin(request)
    user, _ = identify(request, mutation=True)
    if not re.fullmatch(r'[0-9a-f]{32}', job_id):
        raise HTTPException(404, 'Отчёт не найден')
    store.delete_report(user['email_key'], job_id)
    return result(dict(message='Копия отчёта удалена из кабинета'))


@router.get('/account/login', include_in_schema=False)
@router.get('/account/register', include_in_schema=False)
@router.get('/account', include_in_schema=False)
def page():
    if not crypto.enabled():
        raise HTTPException(404, 'Личный кабинет пока не подключён')
    return FileResponse(ASSETS / 'index.html', headers=HEADERS)


@router.get('/account/manifest.webmanifest', include_in_schema=False)
def pwa_manifest():
    return FileResponse(ASSETS / 'manifest.webmanifest', media_type='application/manifest+json', headers=HEADERS)


@router.get('/account/sw.js', include_in_schema=False)
def pwa_worker():
    return FileResponse(ASSETS / 'sw.js', media_type='application/javascript',
                        headers={**HEADERS, 'Service-Worker-Allowed': '/account'})


@router.get('/account/offline', include_in_schema=False)
def pwa_offline():
    return FileResponse(ASSETS / 'offline.html', headers=HEADERS)


@router.get('/demo', include_in_schema=False)
def demo_page():
    return FileResponse(ASSETS / 'demo.html', headers=HEADERS)


@router.get('/account/assets/{name}', include_in_schema=False)
def asset(name: str):
    allowed = {'pwa.js':'application/javascript', 'pwa.css':'text/css', 'pwa-192.png':'image/png', 'pwa-512.png':'image/png', 'workspace.css':'text/css', 'account-home.js':'application/javascript', 'landing.css':'text/css', 'landing-presentation.js':'application/javascript', 'demo.css':'text/css', 'report-ui.js':'application/javascript', 'search-modes.js':'application/javascript', 'report-download.js':'application/javascript', 'phone-auth.js':'application/javascript', 'subscription-core.js':'application/javascript', 'subscriptions.js':'application/javascript', 'account-profile.js':'application/javascript', 'account-nav.js':'application/javascript', 'report-chat.js':'application/javascript', 'start.js':'application/javascript', 'landing-handoff.js':'application/javascript', 'account.css': 'text/css', 'account.js': 'application/javascript',
               'brand-logo.png': 'image/png', 'brand-background.jpg': 'image/jpeg',
               'tildasans.woff2': 'font/woff2'}
    if name not in allowed:
        raise HTTPException(404)
    return FileResponse(ASSETS / name, media_type=allowed[name], headers=HEADERS)


def identity_job(job_id):
    if not re.fullmatch(r'[0-9a-f]{32}', job_id):
        raise HTTPException(404, 'Карточка не найдена')


def identity_view(snapshot):
    """Present stored evidence with the same counters and offline next steps."""
    from report_overview import summarize
    from finding_advice import decorate
    view = decorate(snapshot)
    view['check_summary'] = summarize(snapshot)
    return view


@router.get('/api/account/jobs/{job_id}/identity')
def identity_read(job_id: str, request: Request, catalogue: bool = True):
    ready()
    user, _ = identify(request)
    identity_job(job_id)
    snapshot = store.identity_snapshot(user['email_key'], job_id)
    if snapshot is None:
        raise HTTPException(404, 'Карточка недоступна: старая проверка, истёк срок или отчёт удалён')
    view = identity_view(snapshot)
    if catalogue:
        import breach_catalogue
        view = breach_catalogue.decorate(view)
    return result(view)


def identity_update(data, request, job_id):
    user, _ = identify(request, mutation=True)
    identity_job(job_id)
    revision, item_id, decision = data.get('revision'), data.get('item_id'), data.get('decision')
    from identity_resolution import DECISIONS
    if type(revision) is not int or revision < 1 or not isinstance(item_id, str) or len(item_id) > 64 or not isinstance(decision, str) or decision not in DECISIONS:
        raise HTTPException(422, 'Неверная отметка или версия карточки')
    quota(request, user['email'], 'identity-review', 100)
    try:
        snapshot = store.identity_decision(user['email_key'], job_id, revision, item_id, decision)
    except ValueError:
        raise HTTPException(422, 'Находка не относится к этой карточке') from None
    except RuntimeError:
        raise HTTPException(409, 'Карточка изменена в другой вкладке. Откройте её снова') from None
    if snapshot is None:
        raise HTTPException(404, 'Карточка не найдена')
    return result(identity_view(snapshot))


@router.put('/api/account/jobs/{job_id}/identity')
async def identity_write(job_id: str, request: Request):
    ready()
    origin(request)
    data = await body(request)
    try:
        return await run_in_threadpool(identity_update, data, request, job_id)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, 'Не удалось сохранить отметку. Попробуйте позже') from None


def action_update(data, request, job_id):
    user, _ = identify(request, mutation=True)
    identity_job(job_id)
    revision, item_id, action_id, completed = (data.get(key) for key in ('revision', 'item_id', 'action_id', 'completed'))
    if (type(revision) is not int or revision < 1 or not isinstance(item_id, str) or len(item_id) > 64
            or not isinstance(action_id, str) or not re.fullmatch(r'[0-9a-f]{24}', action_id) or type(completed) is not bool):
        raise HTTPException(422, 'Неверное действие или версия карточки')
    quota(request, user['email'], 'identity-actions', 100)
    try:
        snapshot = store.identity_action(user['email_key'], job_id, revision, item_id, action_id, completed)
    except ValueError:
        raise HTTPException(422, 'Действие не относится к этой находке') from None
    except RuntimeError:
        raise HTTPException(409, 'Карточка изменена в другой вкладке. Откройте её снова') from None
    if snapshot is None:
        raise HTTPException(404, 'Карточка не найдена')
    return result(identity_view(snapshot))


@router.put('/api/account/jobs/{job_id}/actions')
async def action_write(job_id: str, request: Request):
    ready()
    origin(request)
    data = await body(request)
    try:
        return await run_in_threadpool(action_update, data, request, job_id)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, 'Не удалось сохранить действие. Попробуйте позже') from None


@router.get('/api/account/jobs/{job_id}/identity/report')
def identity_pdf(job_id: str, request: Request):
    ready()
    user, _ = identify(request)
    identity_job(job_id)
    snapshot = store.identity_snapshot(user['email_key'], job_id)
    if snapshot is None:
        raise HTTPException(404, 'Карточка не найдена')
    quota(request, user['email'], 'identity-pdf', 10)
    import tempfile
    import pdf_gen
    with tempfile.TemporaryDirectory(prefix='privetek-identity-') as directory:
        path = pdf_gen.create_report({'identity_resolution': identity_view(snapshot), 'identity_only': True}, directory)
        content = Path(path).read_bytes()
    return Response(content, media_type='application/pdf', headers={**HEADERS,
        'Content-Disposition': 'attachment; filename="PriveTek-identity.pdf"'})


@router.post('/api/account/analytics/event')
async def analytics_event(request: Request):
    ready()
    origin(request)
    data = await body(request)
    kind = data.get('event')
    if not isinstance(kind, str) or kind not in acquisition.CLIENT_EVENTS or set(data) != {'event'}:
        raise HTTPException(422, 'Неизвестное событие')
    # Existing persistent rate limiter; no caller-selected IDs or raw error text.
    key = acquisition.visitor(request)
    if not key:
        return result({'accepted': False})
    ip = request.client.host if request.client else 'unknown'
    allowed = await run_in_threadpool(store.quota, [('analytics-event:visitor', key, 120),
        ('analytics-event:ip', ip, 1000), ('analytics-event:global', 'all', 10000)])
    if not allowed:
        raise HTTPException(429, 'Слишком много событий')
    await run_in_threadpool(acquisition.safe, acquisition.client_event, request, kind)
    return result({'accepted': True})


@router.get('/api/account/profile-search')
def profile_search_status(request: Request):
    import profile_search
    ready()
    if not profile_search.enabled():
        raise HTTPException(404, 'Поиск по username пока недоступен')
    user, _ = identify(request)
    return result(profile_search.state(user['id']))


@router.post('/api/account/profile-search')
async def profile_search_submit(request: Request):
    import profile_search
    from search_inputs import normalize_username
    ready()
    if not profile_search.enabled():
        raise HTTPException(404, 'Поиск по username пока недоступен')
    origin(request)
    data = await body(request)
    user, _ = await run_in_threadpool(identify, request, True)
    try:
        username = normalize_username(data.get('username'))
        if not username:
            raise ValueError('Введите username.')
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    if data.get('consent') is not True:
        raise HTTPException(422, 'Подтвердите согласие на проверку своего username.')
    await run_in_threadpool(quota, request, user['email'], 'profile-search', 10)
    return result(await run_in_threadpool(profile_search.submit, user['id'], username))


@router.post('/api/account/counterparty')
async def counterparty_check(request: Request):
    import counterparty

    ready()
    origin(request)
    user, _ = await run_in_threadpool(identify, request, True)
    data = await body(request)
    try:
        field, identifier = counterparty.company_identifier(data.get('identifier'))
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    token = counterparty.provider_token()
    if not token:
        raise HTTPException(503, 'Источник данных о компаниях пока не подключён.')
    await run_in_threadpool(quota, request, user['email'], 'counterparty', 10)
    return result(await run_in_threadpool(counterparty.assess, field, identifier, token))
