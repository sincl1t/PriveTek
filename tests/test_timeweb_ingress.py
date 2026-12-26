"""Production boundary tests. No network calls, real credentials or production DB."""
import hashlib
import secrets
from unittest.mock import Mock

import pytest

import job_store
import quota_observation
import timeweb_ingress as edge
from test_accounts import client, db, login, register, settings, PASSWORD
from test_mfa import challenge, finish, post


@pytest.fixture
def credential(monkeypatch):
    value = secrets.token_hex(32)
    monkeypatch.setenv('RENDER_SERVICE_ID', 'srv-darsranavr4c7382au6g')
    monkeypatch.setattr(edge, 'VERIFIER', hashlib.sha256(value.encode()).digest())
    return value


def proxied(credential):
    c = client()
    c.headers['X-PriveTek-Ingress'] = credential
    return c


def test_only_health_get_passes_directly(credential, monkeypatch):
    health = Mock()
    monkeypatch.setattr(job_store, 'health', health)
    c = client()
    assert c.get('/').text == 'ok'
    health.assert_called_once()
    begin = Mock(side_effect=AssertionError('unexpected application access'))
    monkeypatch.setattr(quota_observation, 'begin', begin)
    for method, path in [('POST','/'), ('GET','/?x=1'), ('HEAD','/'), ('GET','/docs'),
                         ('GET','/openapi.json'), ('GET','/account/login'), ('GET','/account/start'),
                         ('GET','/api/account/me'), ('GET','/go'), ('POST','/webhook'),
                         ('POST','/api/account/profile/avatar'), ('POST','/api/account/auth/login'),
                         ('POST','/api/account/auth/mfa-verify'), ('POST','/api/internal/monitor/tick')]:
        r = c.request(method, path, follow_redirects=False)
        assert r.status_code == 403 and 'no-store' in r.headers['cache-control']
        assert 'set-cookie' not in r.headers
    begin.assert_not_called()


def test_reject_invalid_or_duplicate_header(credential, monkeypatch):
    monkeypatch.delenv('RENDER_SERVICE_ID')
    monkeypatch.setenv('RENDER_EXTERNAL_HOSTNAME','privetek.onrender.com')
    key = edge.HEADER.decode()
    c = client()
    for headers in [[(key,'0'*64)], [(key,credential),(key,credential)],
                    [(key,credential+','+credential)], [(key,edge.VERIFIER.hex())],
                    [('X-Forwarded-Host','lk.privetek.ru'),('X-PriveTek-Edge','timeweb')]]:
        r = c.get('/account',headers=headers)
        assert r.status_code == 403 and credential not in r.text


def test_forward_without_credential_and_preserve_peer(credential, settings, monkeypatch):
    observed = []
    def observe(request):
        observed.append((request.client.host, edge.HEADER.decode() in request.headers))
    monkeypatch.setattr(quota_observation,'begin',observe)
    c = proxied(credential)
    assert c.get('/api/account/me').status_code == 401
    assert observed == [('testclient',False)]


def test_db_authenticated_session_still_needs_ingress(credential, db):
    c = proxied(credential)
    register(c, db)
    csrf = login(c)
    assert post(c,'enable-email',{'password':PASSWORD,'code':''},csrf).status_code == 200
    other = proxied(credential)
    token = challenge(other)
    assert finish(other,token,db[-1][1]).status_code == 200
    assert other.get('/api/account/me').status_code == 200
    del other.headers['X-PriveTek-Ingress']
    assert other.get('/api/account/me').status_code == 403
    other.headers['X-PriveTek-Ingress'] = credential
    assert other.get('/api/account/me').status_code == 200


@pytest.mark.parametrize('name,subject,limit', [
    ('login:ip','testclient',30), ('login:email','owner@example.com',10),
    ('account:global','all',300), ('mfa-login:ip','testclient',30),
    ('mfa-login:email','a'*48,10),
])
def test_db_preserve_counter_and_reject_direct_before_quota(credential,db,name,subject,limit):
    from account_crypto import digest
    key = digest('quota:'+name,subject)
    with job_store.connect() as conn:
        start = conn.execute('INSERT INTO privetek_account_limits (key,requests) VALUES (%s,%s) RETURNING window_start',
                             (key,limit-1)).fetchone()['window_start']
    if name.startswith('mfa-'):
        path, data = '/api/account/auth/mfa-verify', {'challenge_id':'a'*48,'code':'000000'}
        expected = 400
    else:
        path, data = '/api/account/auth/login', {'email':'owner@example.com','password':PASSWORD}
        expected = 401
    assert client().post(path,json=data).status_code == 403
    c = proxied(credential)
    assert c.post(path,json=data).status_code == expected
    assert c.post(path,json=data).status_code == 429
    with job_store.connect() as conn:
        row = conn.execute('SELECT requests,window_start FROM privetek_account_limits WHERE key=%s',(key,)).fetchone()
        assert row == {'requests':limit+1,'window_start':start}
