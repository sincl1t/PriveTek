"""Opt-in counter handover. This module has no network listener or header parser."""

from dataclasses import dataclass, field
import ipaddress
import re

from account_crypto import digest


class CutoverBlocked(RuntimeError):
    """Abort the transaction. Never fall back to another source on errors."""


@dataclass(frozen=True)
class VerifiedPair:
    """Construct only inside the authenticated bridge after legacy source verification."""

    tag: str = field(repr=False)
    key_id: str = field(repr=False)
    legacy: str | None = field(default=None, repr=False)

    def __post_init__(self):
        if not re.fullmatch(r'[0-9a-f]{64}', self.key_id) or not re.fullmatch(
            r'edge-v1-[0-9a-f]{64}', self.tag
        ):
            raise CutoverBlocked('invalid source tag')
        if self.legacy is not None:
            try:
                if '%' in self.legacy:
                    raise ValueError
                ipaddress.ip_address(self.legacy)
            except ValueError:
                raise CutoverBlocked('invalid old source') from None


def source(request):
    # This ASGI extension can only be installed in process, never from HTTP fields.
    pair = request.scope.get('privetek.verified_pair')
    if pair is None:
        return request.client.host if request.client else 'unknown'
    if not isinstance(pair, VerifiedPair) or not request.client or request.client.host != pair.tag:
        raise CutoverBlocked('inconsistent source')
    return pair


def _slot(name, tag, mapped=False):
    return digest('quota:' + name, tag + (':mapped' if mapped else ''))


def _mapped(address):
    return getattr(ipaddress.ip_address(address), 'ipv4_mapped', None) is not None


def _serialize(db, primary):
    # One lock per canonical source/action, including concurrent aliases.
    number = int.from_bytes(bytes.fromhex(primary[:16]), 'big', signed=True)
    db.execute('SELECT pg_advisory_xact_lock(%s::bigint)', (number,))


def remaining(db, slot):
    if slot is None:
        return 0
    result = db.execute(
        '''SELECT requests FROM privetek_account_limits
        WHERE key=%s AND window_start >= CURRENT_TIMESTAMP - INTERVAL '1 hour' ''',
        (slot,),
    ).fetchone()
    return result['requests'] if result else 0


def tagged_keys(db, name, tag):
    primary = _slot(name, tag)
    _serialize(db, primary)
    return primary, None, _slot(name, tag, True)


def generation(key_id):
    # Bind the deployment to BOTH the Timeweb and the existing database hashing keys.
    if not isinstance(key_id, str) or not re.fullmatch(r'[0-9a-f]{64}', key_id):
        raise CutoverBlocked('invalid key generation')
    return digest('edge-generation:v1', key_id)


def keys(db, name, pair):
    if not name.endswith(':ip'):
        raise CutoverBlocked('wrong counter type')
    # Held until the entire quota transaction commits, including failed attempts.
    row = db.execute(
        '''SELECT phase,key_id FROM privetek_edge_transition
                        WHERE singleton = TRUE FOR SHARE'''
    ).fetchone()
    if not row:
        raise CutoverBlocked('missing transition state')
    if row['phase'] == 'legacy':
        if isinstance(pair, VerifiedPair):
            pair = pair.legacy
        if not pair or pair.startswith('edge-v1-'):
            raise CutoverBlocked('legacy source required')
        return digest('quota:' + name, pair), None, None
    if not isinstance(pair, VerifiedPair) or row['key_id'] != generation(pair.key_id):
        raise CutoverBlocked('missing proof or unexpected key')
    if row['phase'] == 'private':
        return tagged_keys(db, name, pair.tag)
    if row['phase'] != 'mirror' or pair.legacy is None:
        raise CutoverBlocked('old source required during overlap')
    # Two distinct legacy windows can map to a single tag. Keep their clocks
    # separate and enforce the sum. Never overwrite one copy with the other.
    _serialize(db, _slot(name, pair.tag))
    mapped = _mapped(pair.legacy)
    return (
        digest('quota:' + name, pair.legacy),
        _slot(name, pair.tag, mapped),
        _slot(name, pair.tag, not mapped),
    )


def mirror(db, target, row):
    # The INSERT on the legacy key already locked this exact window. A shadow
    # must not overwrite an active unrelated or more advanced counter.
    copied = db.execute(
        '''INSERT INTO privetek_account_limits AS shadow
        (key,window_start,requests) VALUES (%s,%s,%s)
        ON CONFLICT (key) DO UPDATE SET
          window_start=EXCLUDED.window_start, requests=EXCLUDED.requests
        WHERE shadow.window_start < CURRENT_TIMESTAMP - INTERVAL '1 hour'
           OR (shadow.window_start=EXCLUDED.window_start
               AND shadow.requests < EXCLUDED.requests)
        RETURNING requests,window_start''',
        (target, row['window_start'], row['requests']),
    ).fetchone()
    if copied != row:
        raise CutoverBlocked('counter divergence')


def change(db, action, key_id):
    """Operator-only, under the same row lock as writers. Never triggered by HTTP."""
    key_id = generation(key_id)
    sql = {
        'mirror': """SET phase='mirror', key_id=%s
                     WHERE phase='legacy'""",
        'start': """SET covered_since=clock_timestamp()
                    WHERE phase='mirror' AND key_id=%s AND covered_since IS NULL""",
        'invalidate': """SET covered_since=NULL
                         WHERE phase='mirror' AND key_id=%s""",
        'cancel': """SET phase='legacy',key_id=NULL,covered_since=NULL
                     WHERE phase='mirror' AND key_id=%s""",
        'activate': """SET phase='private'
                       WHERE phase='mirror' AND key_id=%s
                       AND covered_since < clock_timestamp() - INTERVAL '65 minutes'""",
    }
    if action not in sql:
        raise CutoverBlocked('unknown action')
    row = db.execute(
        'UPDATE privetek_edge_transition '
        + sql[action]
        + ' AND singleton RETURNING phase,covered_since',
        (key_id,),
    ).fetchone()
    if not row:
        raise CutoverBlocked('wrong phase, key or incomplete coverage')
    return row
