"""Conservative report summaries with mutually exclusive source-check counts."""
from report_data import leakcheck_breach_summary, prepare
from report_overview import from_checks, summarize as snapshot_counts


def breach_count_lines(data):
    lines = []
    hibp_count = sum(row.get('source', 'HIBP') == 'HIBP' for row in data.get('email_breach') or [])
    if hibp_count:
        lines.append(f'HIBP. Источников утечек: {hibp_count}.')
    leakcheck = leakcheck_breach_summary(data)
    if leakcheck is not None:
        counters = []
        if 'match_count' in leakcheck:
            counters.append(f"Обнаружено записей: {leakcheck['match_count']}")
        counters.append(f"Источников утечек: {leakcheck['source_count']}")
        lines.append('\n'.join(['LeakCheck', *(f'\u2002\u2002• {counter}' for counter in counters)]))
    return lines

def insights(data):
    data = prepare(data)
    checks = data.get('checks', [])
    counts = snapshot_counts(data.get('identity_resolution')) if data.get('identity_only') else None
    counts = counts or from_checks(checks)
    completed = counts['found'] + counts['not_found']
    uncertain = counts['uncertain']
    unavailable = counts['unavailable']
    skipped = counts['skipped'] + counts['disabled']
    found = counts['found']
    possible = counts['possible']
    breaches = data.get('email_breach') or []
    avatars = sum(c.get('kind') == 'avatar' and c.get('status') == 'found' for c in checks)
    profiles = sum(c.get('kind') == 'username' and c.get('status') == 'found' for c in checks)
    if not completed:
        outcome = 'Оценить цифровой след не удалось: нет проверок с определённым результатом.'
    elif breaches:
        outcome = 'В базе утечек получены совпадения. Проверьте указанные сервисы и защиту аккаунтов.'
    elif profiles:
        outcome = 'Найден публичный профиль по username. Совпадение имени не подтверждает личность владельца.'
    elif avatars:
        outcome = 'Найден публичный аватар. Это открытая информация, а не свидетельство утечки. Проверки регистраций и утечек смотрите отдельно.'
    elif found:
        outcome = 'В проверках получены находки. Сверьте их принадлежность и подробности в карточках источников.'
    else:
        outcome = 'В завершённых проверках находок нет. Неполное покрытие не позволяет считать данные защищёнными.'
    summary = [outcome,
               f'Проверок в отчёте: {counts["total"]}.',
               f'Проверки с находками: {found}. Возможные совпадения: {possible}. Без находок: {counts["not_found"]}.',
               f'Недоступные проверки: {unavailable}. Неопределённые ответы: {uncertain}. Пропущено: {counts["skipped"]}. Отключено: {counts["disabled"]}.',
               *breach_count_lines(data)]
    if not data.get('identity_only'):
        summary.append(f'Публичных аватаров: {avatars}. Публичных профилей: {profiles}.')
    from analysis_layer import analyze
    from finding_advice import for_analysis_item
    order = {'high': 0, 'review': 1, 'informational': 2}
    active = sorted((item for item in analyze(data)['items'] if item['priority'] != 'excluded'),
                    key=lambda item: order[item['priority']])
    actions = []
    for item in active:
        for step in for_analysis_item(item)['steps']:
            line = item['source'] + ': ' + step
            if line not in actions:
                actions.append(line)
    if not completed or unavailable or uncertain or possible or skipped:
        actions.append('Недоступные и неопределённые проверки не означают отсутствия данных. Для самостоятельной проверки утечек откройте https://haveibeenpwned.com/ .')
    if not actions:
        actions.append('Продолжайте использовать уникальные пароли и двухфакторную защиту: отсутствие находок не гарантирует безопасность.')
    return summary, actions
