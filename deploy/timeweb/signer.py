"""Unix socket only. Never accept a credential, address or mode from a public header."""

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import os
from pathlib import Path
import struct
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


class Signer:
    def __init__(self, source, signing):
        if len(source) != 44 or len(signing) != 32:
            raise ValueError('invalid credentials')
        self.source = source
        self.signing = Ed25519PrivateKey.from_private_bytes(signing)
        self.generation = hmac.digest(source, b'privetek/edge-generation/v1', 'sha256')

    def metadata(self):
        public = self.signing.public_key().public_bytes_raw()
        return public.hex(), hashlib.sha256(public + self.generation).hexdigest()

    def sign(self, raw, mode, now):
        if mode not in (b'M', b'P') or b'%' in raw:
            raise ValueError
        addr = ipaddress.ip_address(raw.decode('ascii'))
        addr = getattr(addr, 'ipv4_mapped', None) or addr
        tag = hmac.digest(self.source, b'privetek/quota/v1\0' + addr.packed, 'sha256')
        data = struct.pack('!cQ32s32s', mode, now, self.generation, tag)
        bound = raw if mode == b'M' else b''
        signature = self.signing.sign(b'privetek/edge-quota/v1\0' + data + bound)
        return base64.urlsafe_b64encode(data + signature)

    async def handle(self, reader, writer):
        status = b'403 Forbidden'
        try:
            head = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'), 1)
            lines = head.split(b'\r\n')
            if not lines[0].startswith(b'GET /signal HTTP/'):
                raise ValueError

            def single(name):
                (value,) = [
                    v.strip()
                    for line in lines[1:]
                    for k, _, v in [line.partition(b':')]
                    if k.lower() == name
                ]
                return value

            mode = single(b'x-mode')
            peer = single(b'x-peer')
            proof = self.sign(peer, mode, int(time.time()))
            status = b'204 No Content\r\nX-Quota-Proof: ' + proof
            if mode == b'M':
                status += b'\r\nX-Legacy: ' + peer
        except (
            ValueError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
            asyncio.TimeoutError,
        ):
            pass
        try:
            writer.write(
                b'HTTP/1.1 ' + status + b'\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'
            )
            await writer.drain()
        except OSError:
            pass
        finally:
            writer.close()


def from_files():
    directory = Path(os.environ['CREDENTIALS_DIRECTORY'])
    return Signer((directory / 'source').read_bytes(), (directory / 'sign').read_bytes())


async def run():
    signer = from_files()
    socket = Path(os.environ['RUNTIME_DIRECTORY']) / 'signal.sock'
    server = await asyncio.start_unix_server(signer.handle, socket, limit=2048)
    socket.chmod(0o660)
    async with server:
        await server.serve_forever()


if __name__ == '__main__':
    import sys

    if sys.argv[1:] == ['--metadata']:
        public, key_id = from_files().metadata()
        print('EDGE_QUOTA_VERIFY=' + public)
        print('key_id=' + key_id)
    elif len(sys.argv) == 1:
        asyncio.run(run())
    else:
        sys.exit('Use --metadata or no arguments')
