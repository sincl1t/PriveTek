"""Presentation metadata and exact-record deduplication; never infer identity."""
from copy import deepcopy
from datetime import datetime, timezone
import json

SOURCE_URLS = {
    'GitHub': 'https://github.com/',
    'HIBP': 'https://haveibeenpwned.com/',
    'Spotify': 'https://www.spotify.com/',
    'Instagram': 'https://www.instagram.com/',
    'Amazon': 'https://www.amazon.com/',
    'Gravatar': 'https://gravatar.com/',
}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def unique_records(rows):
    seen, result = set(), []
    for row in rows:
        canonical = deepcopy(row)
        if isinstance(canonical.get('data_classes'), list):
            canonical['data_classes'] = sorted(set(canonical['data_classes']))
        key = json.dumps(canonical, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            result.append(canonical)
    return result


def prepare(data):
    from public_sources import SOURCES
    from discovery import SOURCES as DISCOVERY_SOURCES
    SOURCE_URLS.update({row[0]: row[1] for row in SOURCES + DISCOVERY_SOURCES})
    SOURCE_URLS['LeakCheck'] = 'https://leakcheck.io/'
    result = deepcopy(data)
    # Missing presentation defaults and their explicit values are the same
    # observation. Normalize them before deduplication so prepare is idempotent
    # across the search, saved snapshot and PDF pipelines.
    for check in result.get('checks', []):
        source = check.get('source')
        check.setdefault('source_url', SOURCE_URLS.get(source, '') if isinstance(source, str) else '')
        check.setdefault('checked_at', None)
        check.setdefault('profile_url', None)
        check.setdefault('reason', '')
        check.setdefault('status', 'unknown')
    removed = 0
    for key in ('checks', 'email_breach'):
        if isinstance(result.get(key), list):
            original = result[key]
            result[key] = unique_records(original)
            removed += len(original) - len(result[key])
    result['schema_version'] = 1
    result['duplicates_removed'] = result.get('duplicates_removed', 0) + removed
    return result


def leakcheck_breach_summary(data):
    for check in data.get('checks') or []:
        if not isinstance(check, dict):
            continue
        summary = check.get('breach_summary')
        if (check.get('source') == 'LeakCheck' and check.get('kind') == 'breach'
                and check.get('status') == 'found' and isinstance(summary, dict)):
            return summary

    # Older results stored the shared categories on each source row.
    breaches = data.get('email_breach')
    if not isinstance(breaches, list):
        return None
    rows = [row for row in breaches if isinstance(row, dict) and row.get('source') == 'LeakCheck']
    if not rows:
        return None
    classes = set()
    for row in rows:
        fields = row.get('data_classes')
        if isinstance(fields, list):
            classes.update(field for field in fields if isinstance(field, str))
    return dict(source_count=len(rows), data_classes=sorted(classes))


def display_time(value):
    if not value:
        return 'время не записано'
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            return 'часовой пояс не указан'
        return stamp.astimezone(timezone.utc).strftime('%d.%m.%Y %H:%M:%S UTC')
    except (TypeError, ValueError, AttributeError):
        return 'время не распознано'
