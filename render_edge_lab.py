"""Single-worker, synthetic Render test receiver. Never mount in the account app."""
from collections import Counter
import hmac
import ipaddress
import os
import re
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

import account_routes
from private_edge import ProtectedOrigin, FORWARD


def fingerprints(scope, key):
    """Compare at the sender without echoing any raw addresses or headers."""
    candidates = [scope['client'][0]] + [v.decode('latin1') for _, v in scope['headers']]
    seen = set()
    for value in candidates:
        for word in re.split(r'[\s,\[\];="]+', value):
            if '.' not in word and ':' not in word:
                continue
            try:
                addr = ipaddress.ip_address(re.sub(r'^([0-9.]+):\d+$', r'\1', word))
            except ValueError:
                continue
            addr = getattr(addr, 'ipv4_mapped', None) or addr
            seen.add(hmac.digest(key, b'observed:' + addr.packed, 'sha256').hex())
    return sorted(seen)


def receiver(key):
    counts, stats = Counter(), Counter()

    def charge(items):
        # A short run in a single process, no connection to customer databases.
        for name, value, limit in items:
            counts[name, value] += 1
        return all(counts[name, value] <= limit for name, value, limit in items)

    async def fixture(scope, receive, send):
        if scope['path'] == '/' and scope['method'] == 'GET':
            return await Response(b'ok')(scope, receive, send)
        if scope['path'] != '/fixture' or scope['method'] != 'POST':
            return await Response(status_code=404)(scope, receive, send)
        req = Request(scope, receive)
        data = await req.body()
        if not re.fullmatch(rb'[0-9]{1,4}', data):
            return await Response(status_code=400)(scope, receive, send)
        if not re.fullmatch(r'edge-v1-[0-9a-f]{64}', req.client.host) or (
            set(dict(scope['headers'])) - FORWARD - {b'host', b'content-length'}
        ):
            return await Response(status_code=500)(scope, receive, send)
        if len(counts) > 1024:
            return await Response(status_code=503)(scope, receive, send)
        # A signed boundary fixture avoids generating hundreds of network calls.
        if data == b'9998':
            counts['account:global', 'all'] = max(299, counts['account:global', 'all'])
        status = 200
        # Synchronous, without yielding while the store is substituted.
        with patch.object(account_routes.store, 'quota', charge):
            try:
                account_routes.quota(req, data.decode(), 'login', 10)
            except HTTPException as error:
                status = error.status_code
        result = dict(observed=scope['observed'], canary=scope['canary'],
                      bucket=hmac.digest(key, b'compare:' + req.client.host.encode(), 'sha256').hex())
        await JSONResponse(result, status_code=status, headers={'Cache-Control': 'no-store'})(
            scope, receive, send)

    protected = ProtectedOrigin(fixture, key)

    async def lab(scope, receive, send):
        if scope['type'] != 'http' or (scope['method'] == 'GET' and scope['path'] == '/'
                                       and not scope['query_string']):
            return await protected(scope, receive, send)
        observed = fingerprints(scope, key)
        marker = any(b'lab-canary' in v for _, v in scope['headers'])

        async def record(event):
            if event['type'] == 'http.response.start':
                status = event['status']
                stats[status] += 1
                if status != 200 or stats[200] % 10 == 0:
                    print(f"lab accepted={stats[200]} denied={stats[403]} limited={stats[429]}",
                          flush=True)
            await send(event)

        await protected(dict(scope, observed=observed, canary=marker), receive, record)

    return lab


def create_app():
    if os.getenv('DATABASE_URL') or os.getenv('ACCOUNT_SECRET'):
        raise RuntimeError('Test receiver requires isolated environment')
    if os.getenv('LAB_ROUTE_MODE') == 'observe':
        from route_observer import receiver as observe
        return observe(os.environ['LAB_TRANSPORT_KEY'].encode('ascii'))
    return receiver(os.environ['LAB_TRANSPORT_KEY'].encode('ascii'))
