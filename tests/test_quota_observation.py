import base64
import logging
import os
import struct
import time
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from starlette.requests import Request
from starlette.testclient import TestClient

import account_store
import job_store
import quota_observation as obs
from account_crypto import digest
from privacy_logging import PrivacyFilter
import server


IP = "192.0.2.3"
TAG = 'edge-v1-' + '01'*32


@pytest.fixture
def clock(monkeypatch):
    k = Ed25519PrivateKey.generate()
    monkeypatch.setattr(obs, 'PUBLIC', k.public_key())
    now = int(time.time())
    monkeypatch.setattr(obs, 'EXPIRES', now + 9000)
    monkeypatch.setattr(obs, 'started', 0)
    monkeypatch.setattr(obs, 'last_log', -1)
    monkeypatch.setattr(obs, 'counts', [0]*len(obs.counts))
    def signed(host=IP, start=now, stamp=now):
        part = struct.pack('!II32s', stamp, start, b'\x01'*32)
        return base64.urlsafe_b64encode(part+k.sign(obs.DOMAIN+part+host.encode())).decode()
    token = obs.current.set(None)
    yield now, signed
    obs.current.reset(token)


def request(proof, ip=IP):
    return Request(dict(type='http', client=(ip,0), path='/account/start', scheme='https',
                        headers=[(obs.HEADER.encode(),proof.encode())], server=('localhost',443)))


def test_authenticated_source_and_strict_period(clock,monkeypatch):
    now,sign=clock
    assert obs.begin(request(sign(start=0))) is None
    assert obs.started==0
    assert obs.begin(request(sign())) == (IP,TAG,now)
    for ip in ['::ffff:192.0.2.3','2001:db8::8']:
        expected=TAG+(':mapped' if 'ffff' in ip else '')
        assert obs.begin(request(sign(ip),ip))==(ip,expected,now)
    assert not obs.begin(request(sign(), '192.0.2.4'))
    assert not obs.begin(request(sign(stamp=now-80)))
    assert not obs.begin(request('broken'))
    assert not obs.begin(request(sign(start=now+10000)))
    assert obs.counts[1]==4
    monkeypatch.setattr(obs,'time',SimpleNamespace(time=lambda:now+obs.DURATION))
    assert obs.begin(request(sign(stamp=now+obs.DURATION))) is None


def test_scheduled_start(clock):
    now,sign=clock
    assert obs.begin(request(sign(start=now+5))) is None
    assert obs.started==now+5 and not any(obs.counts)


def test_summary_filter(clock,caplog):
    now,sign=clock
    obs.begin(request(sign()))
    with caplog.at_level(logging.INFO):
        obs.report()
        obs.report()
    assert len(caplog.records)==1
    r=caplog.records[0]
    PrivacyFilter().filter(r)
    assert 'minute=0 ok=1' in r.msg and TAG not in r.msg and IP not in r.msg


@pytest.fixture
def data(clock,monkeypatch):
    url=os.getenv('ACCOUNTS_TEST_DATABASE_URL')
    if not url or os.getenv('PRIVETEK_TEST_ALLOW_RESET')!='1':
        pytest.skip('disposable PostgreSQL required')
    monkeypatch.setenv('DATABASE_URL',url)
    monkeypatch.setenv('ACCOUNT_SECRET','test-only-quota-secret-'*3)
    job_store.initialize()
    with job_store.connect() as db:
        db.execute('TRUNCATE privetek_account_limits')
    return clock


def stats(name, value):
    with job_store.connect() as db:
        return db.execute('SELECT requests,window_start FROM privetek_account_limits WHERE key=%s',
                          (digest('quota:'+name,value),)).fetchone()


@pytest.mark.parametrize('name',['login:ip','mfa-login:ip','mfa-email-send:ip','draft:ip','analytics-visit:ip','analytics-event:ip'])
def test_window_including_denials(data,name,monkeypatch):
    now,sign=data
    items=[(name,IP,2),('action:global','all',50)]
    assert account_store.quota(items)
    first=stats(name,IP)
    obs.current.set(obs.begin(request(sign())))
    assert account_store.quota(items)
    assert not account_store.quota(items)
    assert stats(name,TAG)==stats(name,IP)==dict(requests=3,window_start=first['window_start'])
    assert stats('action:global','all')['requests']==3
    assert obs.counts[obs.groups[name]]==2
    monkeypatch.setattr(obs,'time',SimpleNamespace(time=lambda:now+obs.DURATION))
    assert not account_store.quota(items)
    assert stats(name,TAG)['requests']==3 and stats(name,IP)['requests']==4


def test_parallel_and_gap_never_rewrites_legacy(data):
    now,sign=data
    items=[('draft:ip',IP,7)]
    pair=obs.begin(request(sign()))
    def run(_):
        obs.current.set(pair)
        return account_store.quota(items)
    with ThreadPoolExecutor(5) as pool:
        assert sum(pool.map(run,range(15)))==7
    assert stats('draft:ip',TAG)==stats('draft:ip',IP)
    assert not account_store.quota(items)
    assert not run(0)
    assert stats('draft:ip',TAG)['requests']==15 and stats('draft:ip',IP)['requests']==17
    assert obs.counts[6:9]==[1,1,0]


def test_shadow_sql_error_keeps_old_limit(data,monkeypatch):
    now,sign=data
    obs.current.set(obs.begin(request(sign())))
    monkeypatch.setattr(obs,'digest',lambda *args:None)
    items=[('login:ip',IP,1)]
    assert account_store.quota(items)
    assert not account_store.quota(items)
    assert stats('login:ip',IP)['requests']==2 and obs.counts[8]==2


def test_middleware_isolates_context(clock,monkeypatch):
    now,sign=clock
    seen=[]
    async def reply(request, call_next):
        from starlette.concurrency import run_in_threadpool
        from starlette.responses import Response
        seen.append(await run_in_threadpool(obs.current.get))
        return Response(status_code=204)
    monkeypatch.setattr(server,'protected_response',reply)
    c=TestClient(server.app)
    assert c.get('/account/start',headers={obs.HEADER:sign('testclient')}).status_code==204
    assert seen==[None]
    monkeypatch.setattr(obs,'verify',lambda *args:(now,TAG))
    c.get('/account/start',headers={obs.HEADER:sign()})
    c.get('/account/start')
    assert seen[1:]==[('testclient',TAG,now),None]
    assert obs.current.get() is None


def test_success_diagnostics_require_signed_request(clock):
    now,sign=clock
    req=request(sign())
    pair=obs.begin(req)
    for (method,path),index in obs.responses.items():
        req.scope.update(method=method,path=path)
        req=Request(req.scope)
        obs.current.set(None)
        obs.response(req,200)
        obs.current.set(pair)
        obs.response(req,401)
        assert not obs.counts[index]
        obs.response(req,200)
        assert obs.counts[index]==1


def test_unsigned_request_cannot_seed_shadow_or_bypass_legacy(data):
    now,sign=data
    obs.begin(request(sign()))
    obs.current.set(obs.begin(request('')))
    items=[('login:ip',IP,1)]
    assert account_store.quota(items)
    assert not account_store.quota(items)
    assert stats('login:ip',IP)['requests']==2
    assert stats('login:ip',TAG) is None
    assert obs.counts[6]==2 and obs.counts[1]==1
