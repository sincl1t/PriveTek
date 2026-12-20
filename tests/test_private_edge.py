import time
from unittest.mock import patch

import httpx
import pytest
from cryptography.fernet import Fernet
from starlette.responses import Response
from starlette.testclient import TestClient

import private_edge as edge


def setup_pair():
    key = Fernet.generate_key()
    seen, wire = [], []

    async def app(scope, receive, send):
        seen.append((scope, await edge.payload(scope, receive)))
        response = Response(b'fixture', status_code=201)
        response.set_cookie('first', 'ok')
        response.set_cookie('second', 'ok')
        await response(scope, receive, send)

    origin = edge.ProtectedOrigin(app, key)

    async def inspect(scope, receive, send):
        wire.append(scope)
        await origin(scope, receive, send)

    gateway = edge.Gateway('http://127.0.0.1:8767', Fernet.generate_key(), key,
                           httpx.ASGITransport(app=inspect))
    return TestClient(gateway, client=('127.0.0.1', 42)), TestClient(origin), wire, seen


def test_separated_buckets_and_wire():
    c, _, wire, seen = setup_pair()
    for ip in ['192.0.2.9', '::ffff:192.0.2.9', '2001:db8::1', '2001:db8::2']:
        r = c.post('/api/account/jobs?offset=2', content=b'abc', headers={
            'X-Forwarded-For':ip, 'X-Real-IP':ip, 'Forwarded':'for='+ip, 'True-Client-IP':ip,
            'CF-Connecting-IP':ip, 'User-Agent':ip, 'X-Privetek-Edge-Proof':'custom',
            'X-Other-IP':ip, 'Origin':'https://example.test', 'X-CSRF-Token':'fixture',
            'Content-Type':'application/json','DNT':'1', 'Sec-GPC':'1'})
        assert r.status_code == 201 and len(r.headers.get_list('set-cookie')) == 2
        assert edge.PROOF.decode() not in r.headers
        header = dict(wire[-1]['headers'])
        assert not set(header) - edge.FORWARD - {edge.PROOF, b'host', b'content-length'}
        assert header[edge.PROOF] != b'custom' and ip.encode() not in repr(header).encode()
        backend, body = seen[-1]
        assert body == b'abc' and backend['query_string'] == b'offset=2'
        assert edge.PROOF not in dict(backend['headers'])
        assert header[b'x-csrf-token'] == b'fixture' and header[b'dnt'] == b'1'
    tags = [s['client'][0] for s,_ in seen]
    assert tags[0] == tags[1] and len(set(tags)) == 3
    assert len({dict(s['headers'])[edge.PROOF] for s in wire}) == 4


def test_proof_cannot_move_between_requests():
    c, direct, wire, seen = setup_pair()
    assert c.post('/account',content=b'data', headers={'X-Forwarded-For':'192.0.2.2'}).status_code==201
    headers = dict(wire[0]['headers'])
    original = headers[edge.PROOF]
    assert direct.post('/account', content=b'data').status_code==403
    assert direct.post('/',content=b'data').status_code==403
    assert direct.get('/api/account/me').status_code==403
    assert direct.get('/').status_code==201
    assert direct.post('/account', headers=headers, content=b'changed').status_code==403
    assert direct.post('/account?x', headers=headers, content=b'data').status_code==403
    assert direct.post('/other', headers=headers, content=b'data').status_code==403
    assert direct.put('/account', headers=headers, content=b'data').status_code==403
    assert direct.post('/account', headers={**headers,b'cookie':b'x=y'},content=b'data').status_code==403
    assert direct.post('/account', headers=[*headers.items(),(edge.PROOF,original)],content=b'data').status_code==403
    with patch('time.time', return_value=time.time()+edge.TTL+2):
        assert direct.post('/account',headers=headers,content=b'data').status_code==403
    assert len(seen)==2


@pytest.mark.parametrize('xff', ['', 'not-ip', '192.0.2.1, 192.0.2.2','fe80::1%12'])
def test_untrusted_or_missing_address(xff):
    c, _, wire, _ = setup_pair()
    assert c.get('/account',headers={'X-Forwarded-For':xff} if xff else {}).status_code==400
    assert not wire


def test_strict_settings_and_no_open_forwarder():
    c, _, wire, _ = setup_pair()
    with pytest.raises(ValueError):
        edge.Gateway('http://example.test',Fernet.generate_key(),Fernet.generate_key())
    with pytest.raises(ValueError):
        edge.source_tag({'client':('192.0.2.3',42),'headers':[(b'x-forwarded-for',b'192.0.2.4')]},b'x')
    assert c.get('/account',headers=[('x-forwarded-for','192.0.2.1'),('x-forwarded-for','192.0.2.2')]).status_code==400
    assert not wire
