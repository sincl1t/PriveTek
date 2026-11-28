"""Shared, mutually exclusive source-check counts; never infer identity or risk."""

STATUSES = ('found', 'possible', 'not_found', 'unavailable', 'uncertain', 'skipped', 'disabled')
LABELS = dict(found='Проверки с находками', possible='Возможные совпадения',
              not_found='Без находок', unavailable='Недоступные проверки',
              uncertain='Неопределённые ответы', skipped='Пропущено', disabled='Отключено')


def _count(entries, omitted=0):
    counts = dict.fromkeys(STATUSES, 0)
    for entry in entries:
        if not isinstance(entry, dict):
            return None
        status = entry.get('status')
        if not isinstance(status, str) or status not in counts:
            status = 'uncertain'
        counts[status] += 1
    return dict(counts, total=len(entries) + omitted, omitted=omitted)


def from_checks(checks):
    """Count prepared exact observations, excluding duplicate records.

    A possible match is its own category, never an uncertain result as well.
    Adapter ``unknown`` and future unrecognised statuses map to ``uncertain``.
    """
    if not isinstance(checks, list) or any(not isinstance(row, dict) for row in checks):
        return None
    from report_data import prepare
    return _count(prepare({'checks': checks})['checks'])


def _full_summary(value, recorded, omitted):
    """Trust only a bounded complete count compatible with saved observations."""
    if not isinstance(value, dict):
        return None
    keys = (*STATUSES, 'total', 'omitted')
    if any(type(value.get(key)) is not int or not 0 <= value[key] <= 100100 for key in keys):
        return None
    if value['omitted'] != 0 or value['total'] != recorded['total'] or sum(value[key] for key in STATUSES) != value['total']:
        return None
    if any(value[key] < recorded[key] for key in STATUSES):
        return None
    if not omitted and any(value[key] != recorded[key] for key in STATUSES):
        return None
    return {key: value[key] for key in keys}


def summarize(snapshot):
    """Return only counts from stored coverage, or None when coverage is unknown.

    New snapshots store full counts before limiting the detailed entries. Older
    snapshots cover only recorded entries; omitted entries are not guessed into
    a status bucket and remain explicit through a non-zero ``omitted`` field.
    User ownership decisions and finding-node counts are deliberately ignored.
    """
    if not isinstance(snapshot, dict):
        return None
    coverage = snapshot.get('coverage')
    if not isinstance(coverage, dict) or not isinstance(coverage.get('entries'), list):
        return None
    entries = coverage['entries']
    omitted = coverage.get('omitted', 0)
    if len(entries) > 100 or type(omitted) is not int or not 0 <= omitted <= 100000:
        return None
    recorded = _count(entries, omitted)
    if recorded is None:
        return None
    return _full_summary(coverage.get('check_summary'), recorded, omitted) or recorded
