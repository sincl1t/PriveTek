"""Offline next steps for saved findings; advice never upgrades the evidence."""
from copy import deepcopy
from hashlib import sha256


CATEGORIES = {
    'breach': 'breach', 'username': 'public_profile', 'avatar': 'public_avatar',
    'email': 'registration_signal', 'phone': 'registration_signal',
}


def _advice(code, title, text, *steps):
    # Only fixed application copy is returned; provider text never becomes HTML,
    # a link, an instruction, or a new disclosure of the user's search inputs.
    return dict(code=code, title=title, text=text, steps=list(steps))


def for_analysis_item(item):
    """Return fixed, conditional actions for one normalized analysis item.

    ``ownership`` is a user decision, not independent identity verification.
    Global provider categories and indirect signals cannot imply a leaked
    password. No network requests, credential changes or account recovery run.
    """
    if not isinstance(item, dict):
        item = {}
    ownership = item.get('ownership')
    if ownership == 'not_mine':
        return _advice(
            'excluded', 'Исключено по вашей отметке',
            'Вы отметили находку как «Не моё». Персональные действия по ней не предлагаются. '
            'Исходный факт сохранён; отметку можно изменить.')
    if item.get('ownership_conflict') is True:
        return _advice(
            'ownership_conflict', 'Согласуйте отметки по одному профилю',
            'Один и тот же публичный профиль получил разные отметки принадлежности '
            'в нескольких карточках. Общий владелец автоматически не выбран.',
            'Сверьте ссылку и свои отметки во всех карточках этого профиля.',
            'Если сведений недостаточно, оставьте «Не уверен». '
            'При уверенном ответе согласуйте отметки «Моё» или «Не моё».')
    if item.get('conflict') is True or item.get('reason_code') == 'conflicting_observations':
        return _advice(
            'conflict', 'Сначала уточните результат',
            'Ответы источника противоречат друг другу. Уверенный вывод по этой находке не сделан.',
            'Сверьте источник, дату проверки и подробности в отчёте.',
            'Проверьте только свой аккаунт, открыв сервис самостоятельно. '
            'До уточнения оставьте отметку «Не уверен».')
    category = item.get('category')
    if category == 'public_profile':
        if ownership == 'mine':
            return _advice(
                'profile_visibility', 'Проверьте публичность профиля',
                'Вы отметили профиль как свой. Публичный профиль сам по себе не является утечкой.',
                'Откройте настройки своего профиля и проверьте видимость контактов, '
                'фотографий и другой информации.',
                'Если данные не должны быть публичными, скройте или удалите их в самом сервисе.')
        return _advice(
            'profile_ownership', 'Сверьте профиль со своим',
            'Одинаковый username не подтверждает владельца профиля.',
            'Откройте публичный профиль и сравните ссылку и открытые сведения со своим аккаунтом.',
            'Отметьте «Моё», «Не моё» или оставьте «Не уверен», если сведений недостаточно.')
    if category == 'public_avatar':
        return _advice(
            'avatar_visibility', 'Проверьте связь почты с аватаром',
            'Публичный аватар не подтверждает утечку или личность владельца.',
            'Убедитесь, что изображение относится к вам; при сомнении оставьте «Не уверен».',
            'Если это ваш Gravatar и связь с email нежелательна, измените настройки '
            'публичности или изображение в своём аккаунте Gravatar.')
    if category == 'registration_signal':
        return _advice(
            'registration_review', 'Проверьте возможную регистрацию',
            'Ответ источника — косвенный признак регистрации. Принадлежность аккаунта не подтверждена.',
            'Откройте сервис самостоятельно и проверьте только свой аккаунт обычным способом.',
            'Если подтвердить регистрацию не удалось, оставьте «Не уверен».')
    if category == 'breach':
        scope = item.get('classes_scope')
        classes = item.get('classes')
        records = item.get('record_count')
        password_record = (
            item.get('evidence') == 'source_match'
            and item.get('record_password_category') is True
            and scope == 'per_record'
            and isinstance(classes, list) and 'password' in classes
            and type(records) is int and records > 0
        )
        if password_record:
            return _advice(
                'breach_password', 'Проверьте пароль затронутого аккаунта',
                'В записи указана категория паролей. Значение и актуальность '
                'действующего пароля не проверялись.',
                'Сверьте сервис и дату утечки со своим аккаунтом.',
                'Если это ваш аккаунт и пароль не менялся после утечки, замените его '
                'в самом сервисе. Замените также такой же пароль в других своих аккаунтах.',
                'Включите двухфакторную защиту и проверьте активные сеансы в своём аккаунте.')
        if scope in ('provider_global', 'mixed'):
            return _advice(
                'breach_global', 'Уточните состав совпадений',
                'Общие категории провайдера нельзя приписать каждой утечке. '
                'Утечка пароля по этой карточке не утверждается.',
                'Сверьте названия сервисов и даты утечек в подробностях отчёта.',
                'Откройте затронутые сервисы самостоятельно и проверьте уведомления '
                'о безопасности только своих аккаунтов.')
        return _advice(
            'breach_review', 'Проверьте сведения об утечке',
            'Совпадение источника требует проверки принадлежности данных. '
            'При отсутствии состава записи утечка пароля не предполагается.',
            'Сверьте источник, название сервиса, дату и категории данных в подробностях отчёта.',
            'Если сервис относится к вам, откройте его самостоятельно и проверьте '
            'уведомления о безопасности и настройки защиты аккаунта.')
    return _advice(
        'review', 'Уточните находку',
        'Сохранённых сведений недостаточно для конкретной персональной рекомендации.',
        'Сверьте источник и описание результата в отчёте; отсутствие точного ответа '
        'не означает отсутствие данных.')


def _fallback(finding):
    observations = finding.get('observations')
    statuses = {
        row.get('status') for row in observations
        if isinstance(row, dict) and isinstance(row.get('status'), str)
    } if isinstance(observations, list) else set()
    kind = finding.get('kind')
    return dict(category=CATEGORIES.get(kind) if isinstance(kind, str) else None,
                ownership=finding.get('decision', 'unreviewed'),
                evidence=finding.get('evidence'),
                conflict='found' in statuses and 'not_found' in statuses,
                classes_scope='unknown', record_count=0)


def decorate(snapshot):
    """Add ``next_steps`` to finding cards without mutating saved evidence.

    New snapshots reuse the saved rules basis. Old snapshots without a basis
    receive conservative actions from kind/evidence only; password categories
    are never reconstructed from free text, catalogue labels, or URLs.
    """
    result = deepcopy(snapshot)
    if not isinstance(result, dict) or not isinstance(result.get('findings'), list):
        return result
    items = {}
    basis = result.get('analysis_basis')
    if isinstance(basis, dict) and basis.get('version') == 1:
        # Import lazily to keep this presentation helper usable without any
        # optional provider dependencies and avoid module import cycles.
        from analysis_layer import analyze
        try:
            analysis = analyze({'identity_resolution': result})
            items = {item['link_id']: item for item in analysis['items']}
        except (KeyError, TypeError, ValueError, AttributeError):
            # An old/incomplete basis must not make the whole card unreadable.
            items = {}
    for finding in result['findings']:
        if not isinstance(finding, dict):
            continue
        node_id = finding.get('id')
        item = items.get(node_id) if isinstance(node_id, str) else None
        if item is None and items:
            from analysis_layer import finding_link_id
            link_id = finding_link_id(finding)
            if link_id is not None:
                item = items.get(link_id)
        advice_basis = dict(item) if item is not None else _fallback(finding)
        # A user's current decision always wins, including multi-username nodes
        # whose stored graph ID contains an additional query identifier.
        advice_basis['ownership'] = finding.get('decision', 'unreviewed')
        if advice_basis['ownership'] in ('mine', 'not_mine'):
            # An aggregate conflict needs review in the shared summary; a card
            # with its own clear choice keeps that explicit per-query context.
            advice_basis['ownership_conflict'] = False
        finding['next_steps'] = for_analysis_item(advice_basis)
        advice = finding['next_steps']
        completed = finding.get('completed_actions', [])
        advice['actions'] = [dict(id=sha256((advice['code'] + '\0' + step).encode()).hexdigest()[:24], label=step)
                             for step in advice['steps'][:4]]
        for action in advice['actions']:
            action['completed'] = action['id'] in completed
    return result


def mark_action(snapshot, item_id, action_id, completed):
    """Save a user's checklist without changing evidence or ownership."""
    if type(completed) is not bool:
        raise ValueError('Invalid completion')
    view = decorate(snapshot)
    finding = next((row for row in view.get('findings', []) if row.get('id') == item_id), None)
    if finding is None or action_id not in {a['id'] for a in finding['next_steps']['actions']}:
        raise ValueError('Unknown action')
    result = deepcopy(snapshot)
    target = next(row for row in result['findings'] if row['id'] == item_id)
    saved = set(target.get('completed_actions', []))
    saved.add(action_id) if completed else saved.discard(action_id)
    if len(saved) > 64:
        raise ValueError('Too many actions')
    target['completed_actions'] = sorted(saved)
    result['revision'] += 1
    return result
