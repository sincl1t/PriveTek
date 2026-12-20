"""Opt-in Timeweb gateway and fail-closed ASGI origin. No effect on server:app."""
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path

import httpx
from cryptography.fernet import Fernet, InvalidToken
from starlette.requests import Request, ClientDisconnect
from starlette.responses import Response

PROOF = b'x-privetek-edge-proof'
FORWARD = frozenset((b'origin', b'cookie', b'x-csrf-token', b'content-type', b'accept',
                     b'sec-fetch-site', b'dnt', b'sec-gpc', b'authorization', b'x-webhook-secret'))
DROP_RESPONSE = frozenset((PROOF, b'connection', b'keep-alive', b'proxy-authenticate',
                           b'proxy-authorization', b'te', b'trailer', b'transfer-encoding',
                           b'upgrade', b'server', b'date', b'x-forwarded-for', b'x-real-ip', b'forwarded'))
MAX_BODY = 6 * 1024 * 1024
TTL = 45


def credential(name):
    key = (Path(os.environ['CREDENTIALS_DIRECTORY']) / name).read_bytes().strip()
    if len(key) != 44:
        raise RuntimeError('Invalid edge credential')
    return key


def values(scope, key):
    return [v for k, v in scope['headers'] if k.lower() == key]


def safe_headers(scope):
    pairs = [(k.lower(), v) for k, v in scope['headers'] if k.lower() in FORWARD]
    if len({k for k, v in pairs}) != len(pairs):
        raise ValueError('duplicate header')
    return sorted(pairs)


def binding(scope, headers, body):
    # Content-Length and Host are rebuilt by the transport.
    data = [scope['method'], scope['raw_path'].hex(), scope['query_string'].hex(),
            [[k.hex(), v.hex()] for k, v in headers], hashlib.sha256(body).hexdigest()]
    return hashlib.sha256(json.dumps(data, separators=(',', ':')).encode()).digest()


def source_tag(scope, key):
    # Only for a loopback listener behind Nginx with $remote_addr replacing XFF.
    # Run both uvicorn instances with --no-proxy-headers.
    if not scope.get('client') or scope['client'][0] != '127.0.0.1':
        raise ValueError('untrusted peer')
    raw, = values(scope, b'x-forwarded-for')
    if b'%' in raw:
        raise ValueError('zone not allowed')
    addr = ipaddress.ip_address(raw.decode('ascii'))
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return hmac.digest(key, b'privetek/quota/v1\x00' + addr.packed, 'sha256')


async def payload(scope, receive):
    chunks = bytearray()
    async for chunk in Request(scope, receive).stream():
        if len(chunks) + len(chunk) > MAX_BODY:
            raise OverflowError
        chunks.extend(chunk)
    return bytes(chunks)


async def reject(status, scope, receive, send):
    await Response(status_code=status, headers={'Cache-Control': 'no-store'})(scope, receive, send)


class Gateway:
    def seal(self, scope, tag, request_binding):
        return self.box.encrypt(tag + request_binding)

    def __init__(self, base, ip_key, transport_key, transport=None):
        # Pilot cannot be pointed at production or a client-selected upstream.
        if base != 'http://127.0.0.1:8767' or ip_key == transport_key:
            raise ValueError('invalid pilot settings')
        Fernet(ip_key)
        self.base = httpx.URL(base)
        self.key = ip_key
        self.box = Fernet(transport_key)
        self.transport = transport or httpx.AsyncHTTPTransport(
            trust_env=False, retries=0, limits=httpx.Limits(max_connections=40))

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan':
            await receive()
            await send({'type': 'lifespan.startup.complete'})
            await receive()
            await self.transport.aclose()
            await send({'type': 'lifespan.shutdown.complete'})
            return
        if scope['type'] != 'http':
            return await send({'type': 'websocket.close', 'code': 1008})
        try:
            tag = source_tag(scope, self.key)
            headers = safe_headers(scope)
            path = scope['raw_path']
            if not path.startswith(b'/') or path.startswith(b'//'):
                raise ValueError('invalid path')
            target = path + (b'?' + scope['query_string'] if scope['query_string'] else b'')
            url = self.base.copy_with(raw_path=target)
            if url.raw_path != target or url.host != self.base.host:
                raise ValueError('invalid target')
            body = await payload(scope, receive)
            proof = self.seal(scope, tag, binding(scope, headers, body))
            # Direct transport avoids a shared cookie jar, default UA and redirect following.
            req = httpx.Request(scope['method'], url, content=body,
                                headers=headers + [(PROOF, proof)],
                                extensions={'timeout': httpx.Timeout(160, connect=5, pool=3).as_dict()})
            upstream = await self.transport.handle_async_request(req)
        except ClientDisconnect:
            return
        except OverflowError:
            return await reject(413, scope, receive, send)
        except (ValueError, httpx.InvalidURL):
            return await reject(400, scope, receive, send)
        except httpx.HTTPError:
            return await reject(502, scope, receive, send)
        try:
            response_headers = [(k.lower(), v) for k, v in upstream.headers.raw
                                if k.lower() not in DROP_RESPONSE]
            await send({'type': 'http.response.start', 'status': upstream.status_code,
                        'headers': response_headers})
            async for chunk in upstream.aiter_raw():
                await send({'type': 'http.response.body', 'body': chunk, 'more_body': True})
            await send({'type': 'http.response.body', 'body': b''})
        finally:
            await upstream.aclose()


class ProtectedOrigin:
    """Always require proof when installed. Never trust a client-selected quota ID."""
    def __init__(self, app, transport_key):
        self.app = app
        self.box = Fernet(transport_key)

    def verified_scope(self, scope, data, request_binding):
        if len(data) != 64 or not hmac.compare_digest(data[32:], request_binding):
            raise InvalidToken
        return dict(scope, client=('edge-v1-' + data[:32].hex(), 0), scheme='https',
                    headers=[(k, v) for k, v in scope['headers']
                             if k.lower() in FORWARD | {b'host', b'content-length'}])

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan':
            return await self.app(scope, receive, send)
        if scope['type'] != 'http':
            return await send({'type': 'websocket.close', 'code': 1008})
        proofs = values(scope, PROOF)
        if not proofs and scope['method'] == 'GET' and scope['path'] == '/' and not scope['query_string']:
            return await self.app(scope, receive, send)
        try:
            proof, = proofs
            if len(proof) > 256:
                raise InvalidToken
            data = self.box.decrypt(proof, ttl=TTL)
            headers = safe_headers(scope)
            body = await payload(scope, receive)
            forwarded = self.verified_scope(scope, data, binding(scope, headers, body))
        except ClientDisconnect:
            return
        except OverflowError:
            return await reject(413, scope, receive, send)
        except (InvalidToken, ValueError):
            return await reject(403, scope, receive, send)

        # The existing four quota sites consume request.client.host. The tag is never
        # converted to an IP. PostgreSQL stores only the existing per-action digest.
        pending = True

        async def replay_body():
            nonlocal pending
            if pending:
                pending = False
                return {'type': 'http.request', 'body': body, 'more_body': False}
            return await receive()

        await self.app(forwarded, replay_body, send)


def staging_origin():
    from staging_entry import app
    return ProtectedOrigin(app, credential('edge-transport'))


def staging_gateway():
    return Gateway('http://127.0.0.1:8767', credential('edge-source'), credential('edge-transport'))
