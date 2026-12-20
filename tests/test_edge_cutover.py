from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI, Request
from starlette.testclient import TestClient

import account_routes
import account_store
import edge_cutover as gate
import job_store
from account_crypto import digest
from edge_overlap import MirrorGateway, TransitionOrigin
from private_edge import Gateway

IP = '192.0.2.9'
TAG = 'edge-v1-' + '7' * 64
PAIR = gate.VerifiedPair(TAG, IP)


@pytest.fixture
def database(monkeypatch):
    url = os.getenv('ACCOUNTS_TEST_DATABASE_URL')
    if not url or os.getenv('PRIVETEK_TEST_ALLOW_RESET') != '1':
        pytest.skip('disposable PostgreSQL required')
    monkeypatch.setenv('DATABASE_URL', url)
    monkeypatch.setenv('ACCOUNT_SECRET', 'a-test-secret-' * 4)
    job_store.initialize()
    with job_store.connect() as db:
        db.execute('TRUNCATE privetek_account_limits')
        db.execute((Path(__file__).parents[1] / 'deploy/edge-pilot/transition.sql').read_text(),
                   prepare=False)
    try:
        yield
    finally:
        with job_store.connect() as db:
            db.execute('DROP TABLE privetek_edge_transition')


def stats(name, value):
    with job_store.connect() as db:
        return db.execute('SELECT requests,window_start FROM privetek_account_limits WHERE key=%s',
                          (digest('quota:'+name, value),)).fetchone()


def eligible():
    # Simulated elapsed coverage, only inside the disposable fixture.
    with job_store.connect() as db:
        db.execute("UPDATE privetek_edge_transition SET covered_since=now()-interval '66 minutes'")


def flip():
    with job_store.connect() as db:
        gate.activate(db)


def client(origin, key, ip_key, mirror, peer):
    transport = httpx.ASGITransport(app=origin, client=(peer,1))
    gateway = (MirrorGateway if mirror else Gateway)('http://127.0.0.1:8767', ip_key, key, transport)
    return TestClient(gateway, client=('127.0.0.1',2), headers={'X-Forwarded-For':IP})


def test_legacy_to_private_and_application_rollback(database):
    key, ip_key = Fernet.generate_key(), Fernet.generate_key()
    app = FastAPI()
    observed = []

    @app.post('/fixture')
    def check(request: Request, n: int):
        source = gate.source(request)
        observed.append(source)
        account_routes.quota(request,str(n),'login',10)
        return {}

    old = TestClient(app, client=(IP, 7))
    protected = TransitionOrigin(app,key)
    warm = client(protected,key,ip_key,True,IP)
    mismatch = client(protected,key,ip_key,True,'192.0.2.170')
    private = client(protected,key,ip_key,False,'192.0.2.170')
    def attempt(c,n):
        return c.post('/fixture',params={'n':n}).status_code

    assert [attempt(old,i) for i in range(28)] == [200]*28
    assert attempt(mismatch,28)==403
    assert attempt(TestClient(protected),28)==403
    before = stats('login:ip',IP)
    assert attempt(warm,28)==200
    tag = observed[-1].tag
    assert stats('login:ip',tag)==stats('login:ip',IP)
    assert stats('login:ip',tag)['window_start']==before['window_start']
    assert stats('account:global','all')['requests']==29
    assert stats('login:email','28')['requests']==1
    with pytest.raises(gate.CutoverBlocked):
        attempt(private,29)
    assert stats('account:global','all')['requests']==29
    eligible()
    flip()
    # A late warm request must use the same new counter, not copy an old one.
    assert attempt(warm,29)==200
    assert attempt(private,30)==429
    assert stats('login:ip',IP)['requests']==29
    assert stats('login:ip',tag)['requests']==31
    assert stats('login:ip',tag)['window_start']==before['window_start']
    # Previous application behind the same verified private edge.
    from private_edge import ProtectedOrigin
    back = client(ProtectedOrigin(app,key),key,ip_key,False,'192.0.2.170')
    assert attempt(back,31)==429
    assert stats('login:ip',tag)['requests']==32
    assert stats('account:global','all')['requests']==32


@pytest.mark.parametrize('name,limit', [
    ('login:ip',30), ('draft:ip',100), ('analytics-visit:ip',300), ('analytics-event:ip',1000)])
def test_existing_block_and_expiry(database,name,limit):
    def charge(source):
        return account_store.quota([(name,source,limit)])
    assert charge(IP)
    with job_store.connect() as db:
        db.execute("UPDATE privetek_account_limits SET requests=%s,window_start=now()-interval '53 minutes'",
                   (limit,))
    original = stats(name,IP)
    assert not charge(PAIR)
    assert stats(name,TAG)==stats(name,IP)
    eligible()
    flip()
    assert not charge(gate.VerifiedPair(TAG))
    assert stats(name,TAG)['window_start']==original['window_start']
    assert stats(name,TAG)['requests']==limit+2
    with job_store.connect() as db:
        db.execute("UPDATE privetek_account_limits SET window_start=now()-interval '61 minutes'")
    assert charge(gate.VerifiedPair(TAG))
    assert stats(name,TAG)['requests']==1


def test_gate_fail_closed(database):
    with pytest.raises(gate.CutoverBlocked):
        flip()
    with job_store.connect() as db:
        db.execute("UPDATE privetek_edge_transition SET covered_since=now()-interval '64 minutes'")
    with pytest.raises(gate.CutoverBlocked):
        flip()
    assert account_store.quota([('login:ip',TAG,30)])
    with pytest.raises(gate.CutoverBlocked):
        account_store.quota([('login:ip',PAIR,30),('account:global','all',300)])
    assert stats('account:global','all') is None
    assert stats('login:ip',IP) is None
    eligible()
    flip()
    with pytest.raises(gate.CutoverBlocked):
        flip()


def test_parallel_switch(database):
    def charge(_):
        return account_store.quota([('login:ip',PAIR,30)])
    for i in range(24):
        assert account_store.quota([('login:ip',IP,30)])
    assert charge(0)
    eligible()
    with ThreadPoolExecutor(max_workers=6) as pool:
        first = [pool.submit(charge,i) for i in range(5)]
        change = pool.submit(flip)
        last = [pool.submit(charge,i) for i in range(10)]
        change.result()
        assert sum(t.result() for t in first+last)==5
    assert stats('login:ip',TAG)['requests']==40


@pytest.mark.parametrize('expires_first', ['ipv4', 'mapped'])
def test_alias_windows_survive_private_and_expire_separately(database,expires_first):
    mapped='::ffff:'+IP
    pair=gate.VerifiedPair(TAG,mapped)
    def charge(source):
        return account_store.quota([('login:ip',source,30)])
    for source in (IP,mapped):
        for _ in range(14):
            assert charge(source)
    with job_store.connect() as db:
        db.execute("""UPDATE privetek_account_limits
                      SET window_start=now()-interval '31 minutes' WHERE key=%s""",
                   (digest('quota:login:ip',IP if expires_first=='ipv4' else mapped),))
    assert charge(PAIR) and charge(pair)
    assert not charge(PAIR)
    assert stats('login:ip',IP)==stats('login:ip',TAG)
    assert stats('login:ip',mapped)==stats('login:ip',TAG+':mapped')
    eligible()
    flip()
    assert not charge(gate.VerifiedPair(TAG))
    # Even after removing the temporary transition middleware, the sibling
    # remains authoritative until the end of its original window.
    assert not charge(TAG)
    assert charge('edge-v1-'+'8'*64)
    with job_store.connect() as db:
        db.execute("""UPDATE privetek_account_limits SET window_start=now()-interval '61 minutes'
                      WHERE window_start < now()-interval '30 minutes'""")
    assert charge(TAG)
    assert stats('login:ip',TAG)['requests']==(1 if expires_first=='ipv4' else 19)
    assert stats('login:ip',TAG+':mapped')['requests']==15


def test_concurrent_aliases_cannot_double_allowance(database):
    mapped=gate.VerifiedPair(TAG,'::ffff:'+IP)
    def charge(i):
        return account_store.quota([('login:ip',PAIR if i%2 else mapped,30)])
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(charge,range(40)))==30
    for key in (IP,'::ffff:'+IP,TAG,TAG+':mapped'):
        assert stats('login:ip',key)['requests']==20


def test_single_mapped_source_remains_limited_after_switch(database):
    mapped=gate.VerifiedPair(TAG,'::ffff:'+IP)
    assert account_store.quota([('login:ip',mapped,1)])
    eligible()
    flip()
    assert not account_store.quota([('login:ip',gate.VerifiedPair(TAG),1)])
    assert not account_store.quota([('login:ip',TAG,1)])
    assert stats('login:ip',TAG+':mapped')['requests']==1
