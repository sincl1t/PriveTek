"""One reviewed transition on the production worker. No request can trigger it."""
import logging
import os
import re
import time

import edge_cutover
import job_store

log = logging.getLogger('privetek')
_until = 0


def activate_on_start():
    global _until
    _until = 0
    command = os.getenv('EDGE_PRIVATE_REVIEWED', '')
    if not command:
        return
    try:
        if (os.getenv('RENDER_SERVICE_ID') != 'srv-darsranavr4c7382au6g'
                or os.getenv('EDGE_MIRROR_RUN')
                or not re.fullmatch(r'v1:[a-f0-9]{64}:[a-f0-9]{64}:[0-9]{10}:[0-9]{10}', command)):
            raise ValueError
        _, kid, verifier, since, deadline = command.split(':')
        if (verifier != os.getenv('EDGE_QUOTA_VERIFY')
                or not 0 < int(deadline) - time.time() <= 900):
            raise ValueError
        with job_store.connect() as db:
            # Pin the previously reviewed continuous run, not simply any old mirror.
            # The same row serializes all writers, including the retiring worker.
            row = db.execute("""
                SELECT phase FROM privetek_edge_transition
                WHERE singleton AND key_id=%s AND phase='mirror'
                  AND abs(extract(epoch FROM covered_since) - %s) <= 2
                  AND extract(epoch FROM clock_timestamp()) < %s
                FOR UPDATE""", (edge_cutover.generation(kid), int(since), int(deadline))).fetchone()
            if not row:
                raise edge_cutover.CutoverBlocked('review no longer matches')
            edge_cutover.change(db, 'activate', kid)
    except Exception:
        # Keep serving the current phase. Never reset, retry or fall back to legacy.
        log.error('edge transition not applied')
        return
    _until = time.monotonic() + 1800
    log.info('edge private committed')


def observed(name, count, allowed):
    # Only after commit, only for assertions with no legacy address. No user fields.
    if time.monotonic() >= _until:
        return
    kind = {'draft:ip': 'draft', 'login:ip': 'login', 'mfa-login:ip': 'mfa'}.get(name)
    if kind:
        log.info('edge private action=%s continued=%d allowed=%d',
                 kind, int(count > 1), int(allowed))
