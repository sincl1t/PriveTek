"""Restrict the production Render service to its existing Timeweb reverse proxy."""

import hashlib
import hmac
import os

from cryptography.exceptions import InvalidSignature
from starlette.responses import PlainTextResponse

import edge_proof
import mirror_run
from edge_cutover import CutoverBlocked

HEADER = b'x-privetek-ingress'
# Public SHA-256 verifier only. Timeweb holds a random 256-bit bearer credential.
VERIFIER = bytes.fromhex('6f2cedf63941e04ce0509372239de290d5056520ad5bd6cca161296153c6a48c')


def required():
    # Environment only. Never infer deployment identity from HTTP headers.
    return (
        os.getenv('RENDER_SERVICE_ID') == 'srv-darsranavr4c7382au6g'
        or os.getenv('RENDER_EXTERNAL_HOSTNAME') == 'privetek.onrender.com'
    )


def health(scope):
    return (
        scope['type'] == 'http'
        and scope['method'] == 'GET'
        and scope['path'] == '/'
        and scope.get('raw_path', b'/') == b'/'
        and not scope.get('query_string')
    )


class TimewebIngress:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] not in ('http', 'websocket') or not required():
            return await self.app(scope, receive, send)
        headers = scope['headers']
        values = [v for k, v in headers if k.lower() == HEADER]
        if values:
            scope = dict(scope, headers=[(k, v) for k, v in headers if k.lower() != HEADER])
        if not health(scope) and not (
            len(values) == 1
            and len(values[0]) == 64
            and hmac.compare_digest(hashlib.sha256(values[0]).digest(), VERIFIER)
        ):
            if scope['type'] == 'websocket':
                return await send({'type': 'websocket.close', 'code': 1008})
            denied = PlainTextResponse(
                'Forbidden',
                status_code=403,
                headers={
                    'Cache-Control': 'private, no-store',
                    'X-Content-Type-Options': 'nosniff',
                },
            )
            return await denied(scope, receive, send)
        if not health(scope):
            try:
                scope = edge_proof.apply(scope)
                mirror_run.verified(scope.get("privetek.verified_pair"))
            except (ValueError, KeyError, TypeError, IndexError, InvalidSignature, CutoverBlocked):
                mirror_run.failed()
                if scope['type'] == 'websocket':
                    return await send({'type': 'websocket.close', 'code': 1008})
                return await PlainTextResponse(
                    'Forbidden', status_code=403, headers={'Cache-Control': 'no-store'}
                )(scope, receive, send)
        return await self.app(scope, receive, send)
