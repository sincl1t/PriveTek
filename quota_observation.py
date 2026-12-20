"""Short, signed observation only. No private phase and no change in admission."""
from contextvars import ContextVar
import base64
import ipaddress
import logging
import struct
import threading
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from account_crypto import digest

# Verification only. The one-off signing key and source HMAC never leave Timeweb.
PUBLIC = Ed25519PublicKey.from_public_bytes(bytes.fromhex(
    '76502b698f3bfff64bbf705d2506cd0f1523932d5b4ea599e8e99d2bfc027ef0'))
DOMAIN = b'privetek/observe/78\0'
DURATION = 12 * 60
EXPIRES = 1797876000
HEADER = 'x-privetek-observation'
current = ContextVar('observation', default=None)
lock = threading.Lock()
started = 0
last_log = -1
counts = [0] * 15  # fixed numeric fields only
groups = {'draft:ip': 3, 'analytics-visit:ip': 4, 'analytics-event:ip': 5,
          'login:ip': 9, 'mfa-login:ip': 10, 'mfa-email-send:ip': 11}
responses = {('POST', '/api/account/auth/login'): 12,
             ('POST', '/api/account/auth/mfa-verify'): 13,
             ('GET', '/api/account/me'): 14}
logger = logging.getLogger('privetek')


def verify(value, host, now):
    if len(value) != 140 or '%' in host:
        raise ValueError
    address = ipaddress.ip_address(host)
    raw = base64.b64decode(value, altchars=b'-_', validate=True)
    if len(raw) != 104:
        raise ValueError
    PUBLIC.verify(raw[40:], DOMAIN + raw[:40] + host.encode('ascii'))
    stamp, start, tag = struct.unpack('!II32s', raw[:40])
    if not now - 45 <= stamp <= now + 5 or start + DURATION > EXPIRES:
        raise ValueError
    mapped = getattr(address, 'ipv4_mapped', None) is not None
    return start, 'edge-v1-' + tag.hex() + (':mapped' if mapped else '')


def begin(request):
    global started
    now = int(time.time())
    if now >= EXPIRES or (started and now >= started + DURATION):
        return None
    if request.url.path == '/' and request.method == 'GET':
        return None
    headers = request.headers.getlist(HEADER)
    if not headers and not started:
        return None
    host = request.client.host if request.client else ''
    try:
        value, = headers
        start, slot = verify(value, host, now)
    except Exception:
        if headers or started:
            with lock:
                if started <= now < started + DURATION:
                    counts[1] += 1
        return None
    if not start:
        # A controlled preflight only. No writes or public success indicator.
        if request.url.path == '/account/start':
            logger.info('quota observation preflight verified')
        return None
    with lock:
        if not started:
            started = start
        if start != started or not start <= now < start + DURATION:
            return None
        counts[0] += 1
    return host, slot, start


def copy_window(db, name, value, row):
    """The original UPSERT holds its row lock. Copy only an exact successor."""
    now = int(time.time())
    if not started or not started <= now < started + DURATION:
        return None
    pair = current.get()
    if not pair or pair[0] != value or pair[2] != started:
        return 6
    try:
        target = digest('quota:' + name, pair[1])
        # Observation faults must never replace a legacy allow/deny decision.
        with db.transaction():
            saved = db.execute("""INSERT INTO privetek_account_limits AS shadow
                (key,window_start,requests) VALUES (%s,%s,%s)
                ON CONFLICT (key) DO UPDATE SET
                window_start=EXCLUDED.window_start, requests=EXCLUDED.requests
                WHERE (shadow.window_start=EXCLUDED.window_start
                       AND shadow.requests+1=EXCLUDED.requests)
                   OR (shadow.window_start < CURRENT_TIMESTAMP - INTERVAL '1 hour'
                       AND EXCLUDED.requests=1)
                RETURNING window_start,requests""",
                (target, row['window_start'], row['requests'])).fetchone()
            if saved != row:
                return 7
        return groups.get(name, 2)
    except Exception:
        return 8


def committed(index):
    if index is not None:
        with lock:
            counts[index] += 1


def response(request, status):
    # Only signed requests during this run. Never inspect credentials or cookies.
    pair = current.get()
    index = responses.get((request.method, request.url.path))
    if (index is not None and status == 200 and pair and pair[2] == started
            and started <= time.time() < started + DURATION):
        committed(index)


def report():
    global last_log
    if not started:
        return
    elapsed = int(time.time()) - started
    with lock:
        if elapsed < 0 or last_log >= DURATION // 60 or elapsed // 60 <= last_log:
            return
        last_log = min(DURATION // 60, elapsed // 60)
        logger.info('quota observation minute=%d ok=%d invalid=%d account=%d draft=%d visit=%d event=%d missing=%d conflict=%d errors=%d login=%d mfa=%d send=%d login_ok=%d mfa_ok=%d me_ok=%d',
                    last_log, *counts)
