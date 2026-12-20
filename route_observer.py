"""Isolated test receiver. Apply the same Uvicorn proxy middleware as python server.py.
Return only short-lived encrypted comparisons to the authenticated test harness.
"""
from collections import Counter
import hmac
import json
import os

import uvicorn
from cryptography.fernet import Fernet
from starlette.requests import Request
from starlette.responses import Response
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from private_edge import ProtectedOrigin, values


def receiver(key):
    if os.getenv('ACCOUNT_SECRET') or os.getenv('DATABASE_URL'):
        raise RuntimeError('Isolated test only')
    box = Fernet(key)
    counts = Counter()

    def mark(kind, value):
        return hmac.digest(key, kind + b'\0' + value, 'sha256').hex()

    async def report(scope, receive, send):
        if scope['method'] == 'GET' and scope['path'] == '/' and not scope['query_string']:
            return await Response(b'ok')(scope, receive, send)
        if scope['method'] != 'POST' or scope['raw_path'] != b'/observe' or scope['query_string']:
            return await Response(status_code=404)(scope, receive, send)
        body = await Request(scope, receive).body()
        if len(body) != 32:
            return await Response(status_code=400)(scope, receive, send)
        # Bind the response to the synthetic operation, never output a raw address.
        data = dict(nonce=body.hex(), legacy=scope['legacy'], forwarded=scope['forwarded'],
                    label=mark(b'label', scope['client'][0].encode()),
                    default_trust=default_trust, version=uvicorn.__version__)
        counts['reports'] += 1
        if counts['reports'] == 1 or counts['reports'] % 30 == 0:
            print('route checked=%d' % counts['reports'], flush=True)
        return await Response(box.encrypt(json.dumps(data).encode()),
                              headers={'Cache-Control':'no-store'})(scope, receive, send)

    guarded = ProtectedOrigin(report, key)

    async def old_application(scope, receive, send):
        if scope['type'] != 'http' or not scope.get('client'):
            return await Response(status_code=503)(scope, receive, send)
        old = Request(scope,receive).client.host
        forwarded = [mark(b'legacy', token.strip()) for v in values(scope,b'x-forwarded-for')
                     for token in v.split(b',')][:16]
        await guarded(dict(scope,legacy=mark(b'legacy',old.encode()),forwarded=forwarded),
                      receive,send)

    # Outer command runs --no-proxy-headers. Apply the original defaults exactly once.
    settings = uvicorn.Config(old_application, log_config=None, access_log=False)
    default_trust = settings.forwarded_allow_ips == '127.0.0.1'
    if settings.proxy_headers:
        return ProxyHeadersMiddleware(old_application, trusted_hosts=settings.forwarded_allow_ips)
    return old_application
