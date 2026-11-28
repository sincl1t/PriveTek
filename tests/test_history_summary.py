"""History summaries count source checks without revealing saved identity details."""
import json
from unittest.mock import MagicMock
import pytest
import account_crypto as crypto
import account_store as store
import job_store
from report_overview import summarize
from test_accounts import settings, db, client, register, login  # noqa: F401


def coverage_snapshot():
    statuses = ['found', 'found', 'possible', 'not_found', 'unavailable', 'unknown', 'skipped', 'disabled']
    return {'coverage': {'entries': [dict(status=s, source='private site', reason='private email@example.com') for s in statuses], 'omitted': 2},
            'findings': [{'title': 'private identity', 'decision': 'not_mine'}], 'identifiers': ['private phone'],
            'summary': {'mine': 100}, 'owner_group': ['private node']}


def test_summary_counts_checks_not_people_or_owner_decisions():
    result = summarize(coverage_snapshot())
    assert result == dict(found=2, possible=1, not_found=1, unavailable=1, uncertain=1, skipped=1, disabled=1, total=10, omitted=2)
    assert all(type(value) is int for value in result.values())
    assert 'private' not in json.dumps(result) and 'email' not in json.dumps(result)


@pytest.mark.parametrize('value', [None, [], {}, {'coverage': {}}, {'coverage': {'entries': 'invalid'}},
    {'coverage': {'entries': [None]}}, {'coverage': {'entries': [], 'omitted': True}},
    {'coverage': {'entries': [], 'omitted': -1}}, {'coverage': {'entries': [{}] * 101}}])
def test_unknown_or_invalid_coverage_is_not_a_zero_finding_claim(value):
    assert summarize(value) is None


def test_empty_recorded_coverage_and_future_statuses_stay_explicit():
    assert summarize({'coverage': {'entries': []}}) == dict(found=0, possible=0, not_found=0, unavailable=0, uncertain=0, skipped=0, disabled=0, total=0, omitted=0)
    result = summarize({'coverage': {'entries': [{'status': 'future_status'}, {'status': ['invalid']}], 'omitted': 0}})
    assert result['uncertain'] == result['total'] == 2 and result['not_found'] == 0


def test_history_uses_one_owner_scoped_query_and_never_returns_ciphertext(settings, monkeypatch):
    context = MagicMock(); connection = context.__enter__.return_value
    encrypted = crypto.report_cipher().encrypt(json.dumps(coverage_snapshot()).encode())
    connection.execute.return_value.fetchall.return_value = [
        {'id': 'a' * 32, 'history_snapshot': encrypted},
        {'id': 'b' * 32, 'history_snapshot': b'unreadable ciphertext'},
        {'id': 'c' * 32, 'history_snapshot': None}]
    monkeypatch.setattr(job_store, 'connect', lambda: context)
    history = store.list_jobs('verified-owner', limit=2, offset=3)
    assert connection.execute.call_count == 1
    query, params = connection.execute.call_args.args
    assert 'o.email_key = %s' in query and params == ('verified-owner', 3, 3)
    assert 'CASE WHEN r.expires_at > CURRENT_TIMESTAMP THEN r.identity_ciphertext END' in query
    assert history['has_more'] and history['offset'] == 3
    assert history['items'][0]['summary']['found'] == 2
    assert history['items'][1]['summary'] is None
    assert all('history_snapshot' not in item for item in history['items'])
    assert 'private' not in json.dumps(history)


@pytest.mark.parametrize('payload', [b'not-json', b'\xff', b'[' * 1500 + b'0' + b']' * 1500])
def test_unreadable_encrypted_snapshot_does_not_break_history(settings, monkeypatch, payload):
    context = MagicMock(); connection = context.__enter__.return_value
    connection.execute.return_value.fetchall.return_value = [
        {'id': 'a' * 32, 'history_snapshot': crypto.report_cipher().encrypt(payload)}]
    monkeypatch.setattr(job_store, 'connect', lambda: context)
    assert store.list_jobs('owner')['items'] == [{'id': 'a' * 32, 'summary': None}]


def test_db_history_summary_owner_isolation_legacy_corruption_and_expiry(db, tmp_path):
    owner = client(); other = client()
    register(owner, db); register(other, db, 'other@example.com'); login(owner); login(other, 'other@example.com')
    pdf = tmp_path / 'report.pdf'; pdf.write_bytes(b'%PDF-test')
    jobs = dict(valid='a' * 32, legacy='b' * 32, corrupt='c' * 32, expired='d' * 32, foreign='e' * 32)
    for kind, job in jobs.items():
        email = 'other@example.com' if kind == 'foreign' else 'owner@example.com'
        job_store.record(job, 'provider_accepted', email)
        store.save_report(job, pdf, None if kind == 'legacy' else coverage_snapshot())
    with job_store.connect() as connection:
        connection.execute('UPDATE privetek_account_reports SET identity_ciphertext=%s WHERE job_id=%s', (b'not-a-fernet-token', jobs['corrupt']))
        connection.execute("UPDATE privetek_account_reports SET expires_at=now()-interval '1 minute' WHERE job_id=%s", (jobs['expired'],))
    response = owner.get('/api/account/jobs'); assert response.status_code == 200
    items = {item['id']: item for item in response.json()['items']}
    assert set(items) == set(jobs.values()) - {jobs['foreign']}
    assert items[jobs['valid']]['summary']['found'] == 2
    for kind in ['legacy', 'corrupt', 'expired']:
        assert items[jobs[kind]]['summary'] is None
    assert not items[jobs['expired']]['report_available']
    assert all('history_snapshot' not in item for item in items.values())
    foreign = other.get('/api/account/jobs').json()['items']
    assert [item['id'] for item in foreign] == [jobs['foreign']]
    assert foreign[0]['summary']['possible'] == 1
