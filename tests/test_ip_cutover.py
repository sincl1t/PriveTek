"""Synthetic credentials, TEST database only. Never adjust a live coverage timestamp."""

import hashlib
import os
import secrets
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography.fernet import Fernet
from starlette.testclient import TestClient

import account_store as store
import edge_cutover as gate
import job_store
import server
import timeweb_ingress as ingress
from account_crypto import digest
from deploy.timeweb.signer import Signer
from test_accounts import db, settings, register, login, ORIGIN, PASSWORD
from test_mfa import challenge, finish, post

IP = '192.0.2.9'
KEY = 'b' * 64
TAG = 'edge-v1-' + '7' * 64
PAIR = gate.VerifiedPair(TAG, KEY, IP)
PRIVATE = gate.VerifiedPair(TAG, KEY)


def run(action, key=KEY):
    with job_store.connect() as conn:
        return gate.change(conn, action, key)


def elapsed(minutes=66):
    with job_store.connect() as conn:
        conn.execute(
            "UPDATE privetek_edge_transition SET covered_since=now()-%s*interval '1 minute'",
            (minutes,),
        )


def stats(name, value):
    with job_store.connect() as conn:
        return conn.execute(
            'SELECT requests,window_start FROM privetek_account_limits WHERE key=%s',
            (digest('quota:' + name, value),),
        ).fetchone()


def charge(source, name='login:ip', limit=30):
    return store.quota([(name, source, limit), ('account:global', 'all', 300)])


@pytest.fixture
def database(db):
    assert os.environ['DATABASE_URL'] == os.environ['ACCOUNTS_TEST_DATABASE_URL']
    try:
        yield db
    finally:
        with job_store.connect() as conn:
            conn.execute(
                "UPDATE privetek_edge_transition SET phase='legacy',key_id=NULL,covered_since=NULL"
            )


def test_operator_gate_and_loss_of_proof(database):
    assert charge(IP)
    run('mirror')
    run('start')
    for bad in (IP, TAG, PRIVATE, gate.VerifiedPair(TAG, 'a' * 64, IP)):
        with pytest.raises(gate.CutoverBlocked):
            charge(bad)
    assert stats('account:global', 'all')['requests'] == 1
    elapsed(64)
    with pytest.raises(gate.CutoverBlocked):
        run('activate')
    run('invalidate')
    with pytest.raises(gate.CutoverBlocked):
        run('activate')
    run('start')
    elapsed()
    with pytest.raises(gate.CutoverBlocked):
        run('activate', 'a' * 64)
    run('activate')
    for action in ['activate', 'cancel', 'start', 'invalidate']:
        with pytest.raises(gate.CutoverBlocked):
            run(action)
    with pytest.raises(gate.CutoverBlocked):
        charge(IP)


@pytest.mark.parametrize(
    'name,limit',
    [
        ('login:ip', 30),
        ('mfa-login:ip', 30),
        ('mfa-email-send:ip', 30),
        ('draft:ip', 100),
        ('analytics-visit:ip', 300),
        ('analytics-event:ip', 1000),
    ],
)
def test_transition_preserves_active_block_and_clock(database, name, limit):
    assert charge(IP, name, limit)
    with job_store.connect() as conn:
        conn.execute(
            "UPDATE privetek_account_limits SET requests=%s,window_start=now()-interval '51 minutes' WHERE key=%s",
            (limit, digest('quota:' + name, IP)),
        )
    before = stats(name, IP)
    run('mirror')
    run('start')
    assert not charge(PAIR, name, limit)
    assert stats(name, TAG) == stats(name, IP)
    elapsed()
    run('activate')
    assert not charge(PAIR, name, limit)  # late mirror transport during reload
    assert not charge(PRIVATE, name, limit)
    assert stats(name, TAG) == dict(requests=limit + 3, window_start=before['window_start'])
    assert stats('account:global', 'all')['requests'] == 4
    with job_store.connect() as conn:
        conn.execute("UPDATE privetek_account_limits SET window_start=now()-interval '61 minutes'")
    assert charge(PRIVATE, name, limit)
    assert stats(name, TAG)['requests'] == 1


def test_parallel_switch(database):
    for _ in range(24):
        assert charge(IP)
    run('mirror')
    run('start')
    assert charge(PAIR)
    elapsed()
    with ThreadPoolExecutor(max_workers=6) as pool:
        first = [pool.submit(charge, PAIR) for _ in range(5)]
        change = pool.submit(run, 'activate')
        last = [pool.submit(charge, PAIR) for _ in range(10)]
        change.result()
        assert sum(t.result() for t in first + last) == 5
    assert stats('login:ip', TAG)['requests'] == 40
    assert stats('account:global', 'all')['requests'] == 40


def test_alias_windows_and_expiry(database):
    other = gate.VerifiedPair(TAG, KEY, '::ffff:' + IP)
    run('mirror')
    run('start')
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert (
            sum(
                pool.map(
                    lambda i: store.quota([('login:ip', PAIR if i % 2 else other, 30)]), range(40)
                )
            )
            == 30
        )
    assert (
        stats('login:ip', TAG)['requests'] == stats('login:ip', TAG + ':mapped')['requests'] == 20
    )
    elapsed()
    run('activate')
    assert not charge(PRIVATE)
    with job_store.connect() as conn:
        conn.execute(
            "UPDATE privetek_account_limits SET window_start=now()-interval '61 minutes' WHERE key=%s",
            (digest('quota:login:ip', TAG + ':mapped'),),
        )
    assert charge(PRIVATE)
    assert stats('login:ip', TAG)['requests'] == 22


def test_conflict_and_pre_activation_cancel(database):
    run('mirror')
    assert charge(PAIR)
    with job_store.connect() as conn:
        conn.execute(
            'UPDATE privetek_account_limits SET requests=10 WHERE key=%s',
            (digest('quota:login:ip', TAG),),
        )
    with pytest.raises(gate.CutoverBlocked):
        charge(PAIR)
    assert stats('login:ip', IP)['requests'] == 1
    assert stats('account:global', 'all')['requests'] == 1
    run('cancel')
    assert charge(IP)
    assert stats('login:ip', IP)['requests'] == 2


@pytest.fixture
def route(monkeypatch):
    s = Signer(Fernet.generate_key(), secrets.token_bytes(32))
    public, key = s.metadata()
    monkeypatch.setenv('EDGE_QUOTA_VERIFY', public)
    monkeypatch.setenv('RENDER_SERVICE_ID', 'srv-darsranavr4c7382au6g')
    auth = secrets.token_hex(32)
    monkeypatch.setattr(ingress, 'VERIFIER', hashlib.sha256(auth.encode()).digest())

    def make(mode=b'M', address=IP, peer=None, age=0):
        v = s.sign(address.encode(), mode, int(time.time()) - age)
        return TestClient(
            server.app,
            base_url=ORIGIN,
            client=(peer or address, 42),
            headers={'Origin': ORIGIN, 'X-PriveTek-Ingress': auth, 'X-PriveTek-Quota': v.decode()},
        )

    return make, key


def test_both_proofs_required(route, settings):
    make, _ = route
    path = '/api/account/me'
    assert make().get(path).status_code == 401
    assert make(peer='192.0.2.1').get(path).status_code == 403
    assert make(age=90).get(path).status_code == 403
    assert make(b'P', peer='192.0.2.1').get(path).status_code == 401
    for header in ['X-PriveTek-Ingress', 'X-PriveTek-Quota']:
        c = make()
        del c.headers[header]
        assert c.get(path).status_code == 403


def test_db_login_and_mfa_across_transition(database, route):
    make, key = route
    c = make()
    register(c, database)
    csrf = login(c)
    assert post(c, 'enable-email', {'password': PASSWORD, 'code': ''}, csrf).status_code == 200
    run('mirror', key)
    run('start', key)
    old = make()
    token = challenge(old)
    assert finish(old, token, database[-1][1]).status_code == 200
    assert old.get('/api/account/me').status_code == 200
    elapsed()
    run('activate', key)
    new = make(b'P', peer='192.0.2.77')
    new.cookies.update(old.cookies)
    assert new.get('/api/account/me').status_code == 200
    new.cookies.clear()
    token = challenge(new)
    assert finish(new, token, database[-1][1]).status_code == 200
    assert new.get('/api/account/me').status_code == 200
    assert stats('login:ip', IP)['requests'] == 2
    assert stats('login:ip', '192.0.2.77') is None
    assert stats('login:email', 'owner@example.com')['requests'] == 3


def test_db_forms_and_analytics_through_both_modes(database, route):
    from test_guest_order import FIELDS

    make, key = route
    run('mirror', key)
    run('start', key)
    for mode in [b'M', b'P']:
        if mode == b'P':
            elapsed()
            run('activate', key)
        c = make(mode, peer=IP if mode == b'M' else '192.0.2.77')
        assert c.get('/account/login').status_code == 200
        assert c.post('/api/account/analytics/event', json={'event': 'form_open'}).json()[
            'accepted'
        ]
        assert c.post('/account/start', data=FIELDS, follow_redirects=False).status_code == 303
        assert c.get('/account', headers={'DNT': '1'}).status_code == 200
    for name in ('draft', 'analytics-visit', 'analytics-event'):
        assert stats(name + ':global', 'all')['requests'] == 2
        assert stats(name + ':ip', IP)['requests'] == 1
        assert stats(name + ':ip', '192.0.2.77') is None
    with job_store.connect() as conn:
        counts = conn.execute(
            'SELECT requests FROM privetek_account_limits WHERE key NOT IN (%s,%s,%s)',
            tuple(
                digest('quota:' + name + ':global', 'all')
                for name in ('draft', 'analytics-visit', 'analytics-event')
            ),
        ).fetchall()
        assert sum(row['requests'] == 2 for row in counts) == 4  # three tags and the draft email


def test_key_rotation_cannot_create_a_new_allowance(database, route):
    make, key = route
    run('mirror', key)
    run('start', key)
    assert (
        make().post('/api/account/auth/login', json={'email': 'owner@example.com'}).status_code
        == 401
    )
    with pytest.raises(gate.CutoverBlocked):
        charge(PAIR)
    assert stats('login:ip', IP)['requests'] == 1
    assert stats('account:global', 'all')['requests'] == 1


def test_source_stability_and_isolation():
    import edge_proof

    s = Signer(Fernet.generate_key(), secrets.token_bytes(32))
    public, key = s.metadata()

    def proof(addr):
        value = s.sign(addr.encode(), b'P', 1000)
        pair = edge_proof.verify(
            {'client': ('192.0.2.88', 0)}, [value], bytes.fromhex(public), 1000
        )
        assert pair.legacy is None and pair.key_id == key
        return pair.tag

    assert proof(IP) == proof('::ffff:' + IP)
    assert len({proof(IP), proof('2001:db8::1'), proof('2001:db8::2')}) == 3


def test_salt_change_cannot_reset_limits(database, monkeypatch):
    run('mirror')
    run('start')
    assert charge(PAIR)
    elapsed()
    with monkeypatch.context() as m:
        m.setenv('ACCOUNT_SECRET', 'test-only-replacement-' * 3)
        with pytest.raises(gate.CutoverBlocked):
            charge(PAIR)
        with pytest.raises(gate.CutoverBlocked):
            run('activate')
    assert stats('login:ip', TAG)['requests'] == 1
    assert stats('account:global', 'all')['requests'] == 1


def test_mirror_measurements_only_after_commit(database, route, monkeypatch):
    import logging
    import mirror_run as monitor
    import privacy_logging
    from test_guest_order import FIELDS

    make, key = route
    ev = monitor.Evidence(key)
    monkeypatch.setattr(monitor, '_run', ev)
    client = make()
    for action in (None, 'mirror'):
        if action:
            assert monitor.step(key, action) is None
        assert client.post('/account/start', data=FIELDS, headers={'DNT': '1'},
                           follow_redirects=False).status_code == 303
    assert monitor.step(key, 'start') in (0, 1)
    assert ev.snapshot() == (2, 1, 1, 1, 0, 1, 0, 0, 0, 0, 0)
    args = (0, 0, *ev.snapshot())
    record = logging.LogRecord('privetek', logging.INFO, '', 0, monitor.FORMAT, args, None)
    assert privacy_logging._diagnostic(record) == monitor.FORMAT % args
    record.args = (*args[:-1], IP)
    assert IP not in privacy_logging._diagnostic(record)
    assert make(age=90).get('/api/account/me').status_code == 403
    assert ev.snapshot()[-1] == 1
    assert monitor.step(key, 'invalidate') is None


def test_mirror_start_only_with_fresh_operator_instruction(route, monkeypatch):
    import mirror_run as monitor
    _, key = route
    now = int(time.time())
    for value in ('', key, f'{key}:{now-1}', f'{key}:{now+4000}', f'private:{now+900}'):
        monkeypatch.setenv('EDGE_MIRROR_RUN', value)
        assert monitor.configuration() is None
    monkeypatch.setenv('EDGE_MIRROR_RUN', f'{key}:{now+900}')
    assert monitor.configuration() == (key, now+900)
    monkeypatch.delenv('RENDER_SERVICE_ID')
    assert monitor.configuration() is None


def test_reviewed_startup_keeps_the_exact_window(database, route, monkeypatch, caplog):
    import logging
    import edge_private
    import privacy_logging
    make, kid = route
    monkeypatch.setattr(edge_private, '_until', 0)
    caplog.set_level(logging.INFO, logger='privetek')
    run('mirror', kid)
    run('start', kid)
    assert make().post('/api/account/auth/login', json={'email':'owner@example.com'}).status_code == 401
    elapsed()
    with job_store.connect() as conn:
        since = int(conn.execute('SELECT covered_since FROM privetek_edge_transition').fetchone()['covered_since'].timestamp())
    key = os.environ['EDGE_QUOTA_VERIFY']
    monkeypatch.setenv('EDGE_PRIVATE_REVIEWED', f'v1:{kid}:{key}:{since}:{int(time.time())+600}')
    edge_private.activate_on_start()
    assert 'edge private committed' in caplog.messages
    assert make(b'P', peer='192.0.2.77').post('/api/account/auth/login', json={'email':'owner@example.com'}).status_code == 401
    assert 'edge private action=login continued=1 allowed=1' in caplog.messages
    record = logging.LogRecord('privetek', logging.INFO, '', 0,
                               'edge private action=%s continued=%d allowed=%d',
                               ('login', 1, 1), None)
    assert privacy_logging._diagnostic(record) == record.getMessage()
    record.args = (IP, 1, 1)
    assert privacy_logging._diagnostic(record) == 'diagnostic redacted'
    assert stats('login:ip', IP)['requests'] == 1
    assert stats('login:email', 'owner@example.com')['requests'] == 2
    assert stats('account:global', 'all')['requests'] == 2
    edge_private.activate_on_start()
    assert caplog.messages.count('edge private committed') == 1


@pytest.mark.parametrize('bad', ['review', 'key', 'verifier', 'expired', 'long', 'early',
                                 'service', 'mirror', 'empty', 'malformed', 'invalidated'])
def test_private_review_fails_closed(database, route, monkeypatch, bad):
    import edge_private
    _, kid = route
    run('mirror', kid)
    run('start', kid)
    elapsed(64 if bad == 'early' else 66)
    with job_store.connect() as conn:
        since = int(conn.execute('SELECT covered_since FROM privetek_edge_transition').fetchone()['covered_since'].timestamp())
    key = os.environ['EDGE_QUOTA_VERIFY']
    if bad == 'invalidated':
        run('invalidate', kid)
    if bad == 'review':
        since -= 10
    if bad == 'key':
        kid = 'e' * 64
    if bad == 'verifier':
        key = 'f' * 64
    if bad == 'service':
        monkeypatch.delenv('RENDER_SERVICE_ID')
    if bad == 'mirror':
        monkeypatch.setenv('EDGE_MIRROR_RUN', 'other')
    deadline = int(time.time()) + {'expired':-1, 'long':1200}.get(bad, 600)
    value = f'v1:{kid}:{key}:{since}:{deadline}'
    monkeypatch.setenv('EDGE_PRIVATE_REVIEWED', {'empty':'','malformed':'bad'}.get(bad, value))
    edge_private.activate_on_start()
    assert not edge_private._until
    with job_store.connect() as conn:
        assert conn.execute('SELECT phase FROM privetek_edge_transition').fetchone()['phase'] == 'mirror'
