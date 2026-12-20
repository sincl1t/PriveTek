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
    legacy: str | None = field(default=None, repr=False)

    def __post_init__(self):
        if not re.fullmatch(r'edge-v1-[0-9a-f]{64}', self.tag):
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


def keys(db, name, pair):
    if not name.endswith(':ip'):
        raise CutoverBlocked('wrong counter type')
    # Held until the entire quota transaction commits, including failed attempts.
    row = db.execute('''SELECT phase FROM privetek_edge_transition
                        WHERE singleton = TRUE FOR SHARE''').fetchone()
    if not row:
        raise CutoverBlocked('missing transition state')
    target = digest('quota:' + name, pair.tag)
    if row['phase'] == 'private':
        return target, None
    if row['phase'] != 'mirror' or pair.legacy is None:
        raise CutoverBlocked('old source required during overlap')
    return digest('quota:' + name, pair.legacy), target


def mirror(db, target, row):
    # The INSERT on the legacy key already locked this exact window. A shadow
    # must not overwrite an active unrelated or more advanced counter.
    copied = db.execute('''INSERT INTO privetek_account_limits AS shadow
        (key,window_start,requests) VALUES (%s,%s,%s)
        ON CONFLICT (key) DO UPDATE SET
          window_start=EXCLUDED.window_start, requests=EXCLUDED.requests
        WHERE shadow.window_start < CURRENT_TIMESTAMP - INTERVAL '1 hour'
           OR (shadow.window_start=EXCLUDED.window_start
               AND shadow.requests < EXCLUDED.requests)
        RETURNING requests''', (target,row['window_start'],row['requests'])).fetchone()
    if copied is None:
        raise CutoverBlocked('counter divergence')


def activate(db):
    # Operators must first drain legacy-only writers and confirm every ingress
    # is covered. A missing row, early activation or repeated flip is rejected.
    changed = db.execute('''UPDATE privetek_edge_transition SET phase='private'
        WHERE singleton = TRUE AND phase='mirror'
          AND covered_since < clock_timestamp() - INTERVAL '65 minutes'
        RETURNING phase''').fetchone()
    if not changed:
        raise CutoverBlocked('coverage window incomplete or already private')
