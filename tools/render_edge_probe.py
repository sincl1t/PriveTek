"""Run from the repo root via python -B - < tools/render_edge_probe.py. Offline by default."""
import asyncio
import hmac
from ipaddress import ip_address
import os
import re
import time

import httpx
from cryptography.fernet import Fernet
from private_edge import Gateway, PROOF, FORWARD, TTL


async def run(key, tester, relay, base, network):
    def fp(value):
        return hmac.digest(key, b'observed:' + ip_address(value).packed, 'sha256').hex()

    clients = [tester, '192.0.2.7', '2001:db8::7', '2001:db8::8']
    assert fp(relay) not in {fp(c) for c in clients}
    unwanted = {fp(c) for c in clients} | {fp('198.51.100.10')}
    tags, proofs = {}, set()

    class TestLink(httpx.AsyncBaseTransport):
        async def handle_async_request(self, req):
            assert req.url.path == '/fixture' and not req.url.query
            assert not set(k.lower() for k, v in req.headers.raw) - FORWARD - {
                b'host', b'content-length', PROOF}
            self.last = {k:v for k,v in req.headers.raw if k.lower() != b'host'}
            assert req.headers[PROOF.decode()] not in proofs
            proofs.add(req.headers[PROOF.decode()])
            out = httpx.Request('POST', base + '/fixture', content=req.content,
                                headers=self.last, extensions=req.extensions)
            wire = repr((out.headers.raw, out.content, out.url)).lower()
            assert all(x.lower() not in wire for x in clients + ['198.51.100.10', 'lab-canary'])
            return await network.handle_async_request(out)

    link = TestLink()
    gateway = Gateway('http://127.0.0.1:8767', Fernet.generate_key(), key, link)
    local = httpx.ASGITransport(app=gateway, client=('127.0.0.1', 42))
    async with httpx.AsyncClient(transport=local, base_url='https://lab.invalid') as via, \
            httpx.AsyncClient(transport=network, base_url=base, trust_env=False, timeout=60) as direct:
        assert (await direct.get('/')).status_code == 200
        for path, headers in [('/fixture', {}), ('/fixture', {'x-privetek-edge-proof':'invalid'}),
                              ('/', {}), ('/account', {})]:
            assert (await direct.post(path, headers=headers, content=b'1')).status_code == 403
        assert (await direct.get('/account')).status_code == 403
        assert (await direct.get('/?q=1')).status_code == 403
        print('Direct: 6 denied, health OK', flush=True)

        async def check(i, n, expected):
            addr = clients[i]
            if i == 1 and n % 2:
                addr = '::ffff:' + addr
            response = await via.post('/fixture', content=str(n).encode(), headers={
                'x-forwarded-for':addr, 'x-real-ip':addr, 'forwarded':'for='+addr,
                'true-client-ip':'198.51.100.10', 'cf-connecting-ip':addr,
                'user-agent':'lab-canary', 'x-privetek-edge-proof':'lab-canary',
                'x-test':'lab-canary', 'content-type':'application/octet-stream'})
            assert response.status_code == expected, (len(proofs), response.status_code, expected)
            result = response.json()
            assert not result['canary'] and not unwanted.intersection(result['observed'])
            assert fp(relay) in result['observed'], 'relay address not observed'
            assert tags.setdefault(i, result['bucket']) == result['bucket']
            assert len(tags) == len(set(tags.values()))
            assert PROOF.decode() not in response.headers

        await check(0, 0, 200)
        for path, body in [('/fixture', b'1'), ('/fixture?other=1', b'0')]:
            assert (await direct.post(path, headers=link.last, content=body)).status_code == 403
        proof = next(k for k in link.last if k.lower() == PROOF)
        box = Fernet(key)
        expired = box.encrypt_at_time(box.decrypt(link.last[proof]), int(time.time()) - TTL - 90)
        assert (await direct.post('/fixture', headers={**link.last, proof:expired},
                                  content=b'0')).status_code == 403
        print('Body, query, expired proof: 3 denied', flush=True)
        for n in range(1,32):
            await check(1, n, 200 if n <= 30 else 429)
        await check(2, 32, 200)
        print('Same IPv4 incl mapped: 30+429, IPv6 accepted', flush=True)
        for n in range(11):
            await check(2 + n % 2, 100, 200 if n < 10 else 429)
        await check(2, 101, 200)
        print('Same account alternating two IPv6: 10+429, other accepted', flush=True)
        await check(3, 9998, 200)
        await check(2, 9999, 429)
        print('Global prefill 299: 200 then 429. Checked',len(proofs),
              'transfers, isolated buckets', len(tags), flush=True)


if __name__ == '__main__':
    if 'LAB_URL' in os.environ:
        url = os.environ['LAB_URL']
        if not re.fullmatch(r'https://privetek-edge-check-1220(?:-[a-z0-9]+)?\.onrender\.com', url):
            raise ValueError('Not the dedicated lab')
        asyncio.run(run(os.environ['LAB_TRANSPORT_KEY'].encode(), os.environ['LAB_TESTER'],
                        os.environ['LAB_RELAY'], url, httpx.AsyncHTTPTransport(trust_env=False)))
    else:
        from render_edge_lab import receiver
        key = Fernet.generate_key()
        asyncio.run(run(key, '203.0.113.45','192.0.2.9', 'https://receiver.invalid',
                        httpx.ASGITransport(app=receiver(key), client=('192.0.2.9', 42))))
