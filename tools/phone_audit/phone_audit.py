"""Run a phone-only product search and save evidence for one agreed control."""

import argparse
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
import re
import sys
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
from pypdf import PdfReader

import osint
from pdf_gen import create_report
from search_inputs import normalize_phone


SCENARIOS = {'unspecified': 'Привязка номера к аккаунту Amazon не указана',
             'linked': 'Номер привязан к тестовому аккаунту Amazon',
             'unlinked': 'По данным команды номер не привязан к аккаунту Amazon'}
EXPECTED = {'linked': 'Положительный признак регистрации', 'unlinked': 'Нет находки'}
LABELS = {'found': 'Найдены сведения', 'not_found': 'Находок в источнике нет',
          'possible': 'Возможная регистрация', 'unknown': 'Неопределённый результат',
          'unavailable': 'Проверка недоступна', 'skipped': 'Не проверялось',
          'disabled': 'Проверка отключена'}
AMAZON_PATHS = {'/ap/signin', '/ap/signin/', '/ap/register', '/ax/claim',
                '/ax/claim/intent', '/ax/aaut/verify/ap/challenge'}


def safe_route(url):
    if url.scheme == 'https' and url.host == 'www.amazon.com' and url.path in AMAZON_PATHS:
        return f'https://www.amazon.com{url.path}'
    return '[скрыто]'


async def log_request(request, *, trace):
    url = request.url
    if url.scheme != 'https' or url.host != 'www.amazon.com' or url.port not in (None, 443):
        raise httpx.RequestError('Запрос вне телефонного аудита', request=request)
    request.extensions['phone_audit_started'] = monotonic()
    trace(f'AUDIT | Amazon | ЗАПРОС | {request.method} {safe_route(url)}')


async def log_response(response, *, trace):
    request = response.request
    elapsed = round((monotonic() - request.extensions['phone_audit_started']) * 1000)
    location = response.headers.get('location')
    if location:
        try:
            location = safe_route(request.url.join(location))
        except (httpx.InvalidURL, ValueError):
            location = '[скрыто]'
    trace(f'AUDIT | Amazon | ОТВЕТ | HTTP {response.status_code}', ms=elapsed, redirect=location or '—')


def pdf_panels(pdf_path, sources):
    text = '\n'.join(page.extract_text() or '' for page in PdfReader(pdf_path).pages)
    phone_section = text.partition('Регистрации телефона на сайтах')[2]
    phone_section = phone_section.partition('Публичные профили по username')[0]
    names = '|'.join(re.escape(source) for source in sources)
    headers = list(re.finditer(rf'^({names}): ([^\n]+)$', phone_section, re.MULTILINE))
    panels = []
    for index, header in enumerate(headers):
        end = headers[index + 1].start() if index + 1 < len(headers) else len(phone_section)
        panels.append((header[1], header[2].strip(), ' '.join(phone_section[header.end():end].split())))
    return panels


def control_result(source, status, scenario):
    if status == 'disabled':
        return 'Проверка отключена'
    if status == 'unavailable':
        return 'Проверка недоступна'
    if scenario == 'unspecified':
        return 'Ожидание не задано'
    if source != 'Amazon' or status not in ('found', 'possible', 'not_found'):
        return 'Недостаточно данных для сравнения'
    if (status in ('found', 'possible')) == (scenario == 'linked'):
        return 'Совпало с ожиданием'
    return 'Расходится с ожиданием'


def table_cell(value):
    return ' '.join(value.split()).replace('|', r'\|')


def run_audit(phone, scenario, output_root, revision=None, *, transport=None):
    started = datetime.now(timezone.utc)
    run_id = f'{started:%Y%m%dT%H%M%SZ}-{scenario}-{uuid4().hex[:8]}'
    directory = output_root / run_id
    directory.mkdir(parents=True)
    log_path = directory / 'audit.log'

    with log_path.open('w', encoding='utf-8') as log:
        def trace(stage, **fields):
            details = ''.join(f' | {key}={value}' for key, value in fields.items())
            line = f'{stage}{details}'
            print(line, flush=True)
            print(line, file=log, flush=True)

        def routed_client(**kwargs):
            return httpx.AsyncClient(
                transport=transport, trust_env=False,
                event_hooks={'request': [partial(log_request, trace=trace)],
                             'response': [partial(log_response, trace=trace)]},
                **kwargs,
            )

        trace('TRACE | Начат телефонный поиск', scenario=scenario)
        # Limit the HTTP override to the product search module in this one-shot CLI.
        with patch.object(osint, 'httpx', SimpleNamespace(AsyncClient=routed_client)):
            result = osint.search(phone=phone)
        checks = [row for row in result['checks'] if row['kind'] == 'phone']
        for check in checks:
            trace('TRACE | Обработка источника', source=check['source'], status=check['status'], reason=check['reason'])
        trace('TRACE | Сборка PDF')
        pdf_path = Path(create_report(result, directory))
        panels = pdf_panels(pdf_path, {check['source'] for check in checks})
        revision_label = f'`{revision}`' if revision else 'не указан'

        summary = [
            '# Контрольная проверка телефона', '',
            f'- Время (UTC): {started.isoformat(timespec="seconds")}',
            f'- Коммит: {revision_label}',
            f'- Режим: {"подставные ответы" if transport is not None else "живой запрос"}',
            f'- Случай `{scenario}`: {SCENARIOS[scenario]}.',
            f'- PDF: `{pdf_path.name}`. Журнал: `{log_path.name}`.', '',
            '| Источник | Ожидание | Статус | Причина | Подпись из PDF | Итог |',
            '| --- | --- | --- | --- | --- | --- |',
        ]
        consistent = bool(checks)
        results = []
        for check in checks:
            source, status, reason = check['source'], check['status'], check['reason']
            matching = [(caption, body) for name, caption, body in panels if name == source]
            caption, body = matching[0] if len(matching) == 1 else ('Подпись не найдена', '')
            matches_pdf = caption == LABELS.get(status) and ' '.join(reason.split()) in body
            consistent = consistent and matches_pdf
            trace('TRACE | Сверка с PDF', source=source, caption=caption, matches=matches_pdf)
            expected = EXPECTED.get(scenario, '—') if source == 'Amazon' else '—'
            results.append(f'{source}: {LABELS.get(status, status)} ({status})')
            summary.append('| ' + ' | '.join(map(table_cell, (source, expected, status, reason, caption,
                                                              control_result(source, status, scenario)))) + ' |')
        summary.extend(['', f'Сверка статусов и причин с PDF: {"прошла" if consistent else "есть расхождения"}.'])
        summary_path = directory / 'summary.md'
        summary_path.write_text('\n'.join(summary) + '\n', encoding='utf-8')
    return summary_path, consistent, results


def main():
    parser = argparse.ArgumentParser(description='Проверка цифрового следа по одному тестовому телефону.')
    parser.add_argument('phone', help='Согласованный тестовый номер с кодом страны')
    parser.add_argument('--scenario', choices=EXPECTED, default='unspecified', help='Известное состояние аккаунта Amazon')
    parser.add_argument('--revision', help='Полный хеш коммита для сводки')
    args = parser.parse_args()
    if args.revision and not re.fullmatch(r'[0-9a-f]{40}', args.revision):
        parser.error('Укажите полный хеш Git.')
    try:
        phone = normalize_phone(args.phone)
    except ValueError as error:
        parser.error(str(error))
    if not phone:
        parser.error('Введите тестовый номер.')

    try:
        summary, consistent, results = run_audit(phone, args.scenario, Path('/artifacts'), args.revision)
    except Exception as error:
        print(f'Не удалось завершить прогон: {type(error).__name__}. См. каталог результатов.', file=sys.stderr)
        return 1
    print('\nРезультаты проверки')
    for result in results:
        print(f'  {result}')
    print(f'Файлы: reports/phone-audit/{summary.parent.name}/')
    return 0 if consistent else 1


if __name__ == '__main__':
    raise SystemExit(main())
