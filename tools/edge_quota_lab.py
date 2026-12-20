"""Disposable localhost lab. No logins, users or external network requests."""
import asyncio
import collections
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile

import httpx
import uvicorn
from cryptography.fernet import Fernet
from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import account_routes
import job_store
from private_edge import Gateway, ProtectedOrigin, PROOF, FORWARD

app = FastAPI()
wire = []
seen = []
transport_key = Fernet.generate_key()
protected = ProtectedOrigin(app, transport_key)


async def observe(scope, receive, send):
    if scope['type'] == 'http':
        wire.append((scope['client'][0], dict(scope['headers'])))
    await protected(scope, receive, send)


@app.post('/fixture')
async def endpoint(request: Request):
    data = await request.json()
    seen.append(request.client.host)
    await run_in_threadpool(account_routes.quota, request, str(data['id']), 'fixture',10)
    return {'ok':True}


async def main(nginx):
    os.environ['DATABASE_URL'] = 'postgresql://privetek_test@127.0.0.1:55467/privetek_edge_test'
    os.environ['ACCOUNT_SECRET'] = secrets.token_hex(32)
    job_store.initialize()
    gateway = Gateway('http://127.0.0.1:8767', Fernet.generate_key(), transport_key)
    servers = [uvicorn.Server(uvicorn.Config(a, host='127.0.0.1', port=p, access_log=False,
              log_level='error', proxy_headers=False)) for a,p in ((observe,8767),(gateway,8766))]
    tasks = [asyncio.create_task(s.serve()) for s in servers]
    try:
        for i in range(150):
            if all(s.started for s in servers): break
            await asyncio.sleep(.02)
        assert all(s.started for s in servers)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (root/'logs').mkdir()
            (root/'nginx.conf').write_text("""
daemon off;
master_process off;
error_log logs/error.log crit;
events { worker_connections 128; }
http {
    access_log off;
    server {
        listen 127.0.0.1:18766;
        listen [::1]:18766 ipv6only=on;
        location / {
            proxy_set_header X-Forwarded-For $remote_addr;
            proxy_pass http://127.0.0.1:8766;
        }
    }
}""")
            proc=subprocess.Popen([nginx,'-p',td+'/', '-c',str(root/'nginx.conf')])
            try:
                for i in range(100):
                    if proc.poll() is not None: raise RuntimeError('lab nginx not available')
                    try:
                        socket.create_connection(('127.0.0.1',18766),timeout=.1).close()
                        break
                    except OSError:
                        await asyncio.sleep(.03)
                assert proc.poll() is None
                async with httpx.AsyncClient(trust_env=False,timeout=10) as client:
                    async def attempt(i,host='127.0.0.1'):
                        r=await client.post(f'http://{host}:18766/fixture',json={'id':i},
                            headers={'X-Forwarded-For':f'192.0.2.{i}', 'X-Real-IP':'192.0.2.1',
                                     'X-Privetek-Edge-Proof':'not-a-proof'})
                        return r.status_code
                    results=[]
                    for group in range(0,36,6):
                        results.extend(await asyncio.gather(*(attempt(i) for i in range(group,group+6))))
                    assert collections.Counter(results)=={200:30,429:6},collections.Counter(results)
                    assert len(set(seen))==1
                    assert await attempt(37,'[::1]')==200 and len(set(seen))==2
                    assert [await attempt(80,'[::1]') for _ in range(11)]==[200]*10+[429]
                    # Check one account across two peers independently of the first batch.
                    os.environ['ACCOUNT_SECRET']=secrets.token_hex(32)
                    peers=['127.0.0.1','[::1]'] * 5 + ['127.0.0.1']
                    assert [await attempt(90,peer) for peer in peers]==[200]*10+[429]
                    assert await attempt(91,'[::1]')==200
                    assert len({peer for peer,_ in wire})==1
                    for _,h in wire:
                        assert not set(h)-FORWARD-{b'host',b'content-length',PROOF}
                        assert b'192.0.2.' not in str(h).encode()
                    assert len({h[PROOF] for _,h in wire})==len(wire)
                    assert (await client.post('http://127.0.0.1:8767/fixture',json={})).status_code==403
                    print('36 fixtures in batches of 6: 30 accepted, 6 limited. IPv6 independent.')
                    print('Per-account across IPv4/IPv6: 10 accepted, 11th limited. One upstream peer, no address headers.')
                    # Separate counter namespace via a disposable secret, never reset existing rows.
                    os.environ['ACCOUNT_SECRET']=secrets.token_hex(32)
                    from types import SimpleNamespace
                    from fastapi import HTTPException
                    for i in range(301):
                        req=SimpleNamespace(client=SimpleNamespace(host=f'fixture-{i}'))
                        try:
                            account_routes.quota(req,str(i),'fixture',10)
                            assert i<300
                        except HTTPException as error:
                            assert error.status_code==429 and i==300
                    print('Global quota accepted 300, blocked 301.')
            finally:
                proc.terminate()
                proc.wait(timeout=5)
    finally:
        for s in servers: s.should_exit=True
        await asyncio.gather(*tasks)


if __name__=='__main__':
    asyncio.run(main(sys.argv[1]))
