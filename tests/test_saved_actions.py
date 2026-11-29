from copy import deepcopy
import pytest
import finding_advice
import job_store
import account_store as store
from test_identity_resolution import snapshot, create_private
from test_accounts import settings, db, client


def action(snapshot):
    view = finding_advice.decorate(snapshot)
    finding = next(row for row in view['findings'] if row['next_steps']['actions'])
    return finding['id'], finding['next_steps']['actions'][0]['id']


def test_progress_is_reversible_and_does_not_change_evidence():
    original = snapshot()
    item, step = action(original)
    saved = finding_advice.mark_action(original, item, step, True)
    assert original == snapshot()
    assert saved['summary'] == original['summary']
    expected = deepcopy(original); expected['revision'] += 1
    next(row for row in expected['findings'] if row['id'] == item)['completed_actions'] = [step]
    assert saved == expected
    assert action(saved) == (item, step)
    assert next(row for row in finding_advice.decorate(saved)['findings'] if row['id'] == item)['next_steps']['actions'][0]['completed']
    undone = finding_advice.mark_action(saved, item, step, False)
    assert next(row for row in undone['findings'] if row['id'] == item)['completed_actions'] == []
    for bad_item, bad_action, value in [('identifier-email', step, True), (item, 'a'*24, True), (item, step, 1)]:
        with pytest.raises(ValueError):
            finding_advice.mark_action(original, bad_item, bad_action, value)
    from identity_resolution import decide
    excluded = decide(saved, item, 'not_mine')
    assert not next(row for row in finding_advice.decorate(excluded)['findings'] if row['id'] == item)['next_steps']['actions']
    with pytest.raises(ValueError):
        finding_advice.mark_action(excluded, item, step, True)


def test_saved_actions_private_encrypted_and_revision_guarded(db, tmp_path):
    c = client(); csrf, job = create_private(c, db, tmp_path)
    read = '/api/account/jobs/' + job + '/identity'
    route = '/api/account/jobs/' + job + '/actions'
    before = c.get(read).json(); item, step = action(before)
    body = dict(revision=1, item_id=item, action_id=step, completed=True)
    headers = {'X-CSRF-Token': csrf}
    assert c.put(route, json=body).status_code == 403
    assert c.put(route, json=body, headers={**headers, 'Origin':'https://evil.test'}).status_code == 403
    assert c.put(route, json={**body, 'completed':'true'}, headers=headers).status_code == 422
    assert c.put(route, json={**body, 'action_id':'a'*24}, headers=headers).status_code == 422
    assert c.put(route, json=body, headers=headers).status_code == 200
    assert c.put(route, json=body, headers=headers).status_code == 409
    saved = c.get(read).json()
    finding = next(row for row in saved['findings'] if row['id'] == item)
    assert finding['next_steps']['actions'][0]['completed'] is True
    assert saved['summary'] == before['summary'] and saved['check_summary'] == before['check_summary']
    with job_store.connect() as conn:
        raw = bytes(conn.execute('SELECT identity_ciphertext FROM privetek_account_reports WHERE job_id=%s', (job,)).fetchone()['identity_ciphertext'])
        assert step.encode() not in raw and b'completed_actions' not in raw
    foreign = 'b'*32; job_store.record(foreign, 'accepted', 'other@example.com')
    pdf = tmp_path/'other.pdf'; pdf.write_bytes(b'%PDF-test'); store.save_report(foreign, pdf, snapshot())
    assert c.put(route.replace(job, foreign), json=body, headers=headers).status_code == 404
    assert c.put(route, json={**body,'revision':2,'completed':False}, headers=headers).status_code == 200
    assert not next(row for row in c.get(read).json()['findings'] if row['id']==item)['next_steps']['actions'][0]['completed']
    with job_store.connect() as conn:
        conn.execute("UPDATE privetek_account_reports SET expires_at=CURRENT_TIMESTAMP-INTERVAL '1 second'")
    assert c.put(route, json={**body,'revision':3}, headers=headers).status_code == 404


def test_demo_is_public_static_and_csp_compatible():
    c = client()
    page = c.get('/demo')
    assert page.status_code == 200
    assert 'вымышленные данные' in page.text
    assert '<script' not in page.text and '<form' not in page.text and '<style' not in page.text
    assert 'style-src \'self\'' in page.headers['Content-Security-Policy']
    assert c.get('/account/assets/demo.css').status_code == 200
