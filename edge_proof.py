"""A short-lived source assertion inside the authenticated Timeweb channel."""

import base64
import hashlib
import os
import struct
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from edge_cutover import VerifiedPair

DOMAIN = b'privetek/edge-quota/v1\0'
HEADER = b'x-privetek-quota'
FORMAT = struct.Struct('!cQ32s32s')


def verify(scope, values, public, now):
    (value,) = values
    if len(value) != 184:
        raise ValueError
    raw = base64.b64decode(value, altchars=b'-_', validate=True)
    data = raw[: FORMAT.size]
    mode, stamp, generation, tag = FORMAT.unpack(data)
    if mode not in (b'M', b'P') or not now - 45 <= stamp <= now + 5:
        raise ValueError
    if mode == b'M' and not scope.get('client'):
        raise ValueError
    old = scope['client'][0] if mode == b'M' else None
    bound = old.encode('ascii') if old is not None else b''
    Ed25519PublicKey.from_public_bytes(public).verify(raw[FORMAT.size :], DOMAIN + data + bound)
    return VerifiedPair(
        'edge-v1-' + tag.hex(), hashlib.sha256(public + generation).hexdigest(), old
    )


def apply(scope):
    values = [v for k, v in scope['headers'] if k.lower() == HEADER]
    headers = [(k, v) for k, v in scope['headers'] if k.lower() != HEADER]
    verifier = os.getenv('EDGE_QUOTA_VERIFY')
    if verifier is None:
        return dict(scope, headers=headers)
    pair = verify(scope, values, bytes.fromhex(verifier), int(time.time()))
    return dict(scope, client=(pair.tag, 0), headers=headers, **{'privetek.verified_pair': pair})
