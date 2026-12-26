"""One bounded mirror-only operator run. No HTTP controls or private transition."""
import asyncio
import logging
import os
import re
import threading
import time
from starlette.concurrency import run_in_threadpool
import edge_cutover
import job_store

LOG = logging.getLogger('privetek')
FORMAT = ('edge mirror tick=%d seconds=%d verified=%d prior=%d pairs=%d continued=%d '
          'first=%d drafts=%d visits=%d events=%d account=%d limited=%d errors=%d')
_lock = threading.Lock()
_run = None


class Evidence:
    def __init__(self, key_id):
        self.key_id = key_id
        self.counts = [0] * 11

    def snapshot(self):
        with _lock:
            return tuple(self.counts)


def verified(pair):
    with _lock:
        if _run is not None:
            ok = pair is not None and pair.legacy is not None and pair.key_id == _run.key_id
            _run.counts[0 if ok else -1] += 1


def failed():
    with _lock:
        if _run is not None:
            _run.counts[-1] += 1


def committed(name, mirrored, count, allowed):
    with _lock:
        if _run is None:
            return
        c = _run.counts
        if not mirrored:
            c[1] += 1
            return
        c[2] += 1
        c[3 if count > 1 else 4] += 1
        c[{'draft:ip':5, 'analytics-visit:ip':6, 'analytics-event:ip':7}.get(name,8)] += 1
        c[9] += int(not allowed)


def step(key_id, action):
    with job_store.connect() as db:
        if action in ('mirror', 'start', 'invalidate'):
            edge_cutover.change(db, action, key_id)
        row = db.execute("""SELECT phase,
              floor(extract(epoch FROM clock_timestamp()-covered_since))::int AS seconds
              FROM privetek_edge_transition WHERE singleton AND key_id=%s""",
              (edge_cutover.generation(key_id),)).fetchone()
        if not row or row['phase'] != 'mirror':
            raise edge_cutover.CutoverBlocked('incompatible state')
        return row['seconds']


def configuration():
    value = os.getenv('EDGE_MIRROR_RUN', '')
    if not value:
        return None
    if not (os.getenv('RENDER_SERVICE_ID') == 'srv-darsranavr4c7382au6g' and
            re.fullmatch('[a-f0-9]{64}',os.getenv('EDGE_QUOTA_VERIFY','')) and
            re.fullmatch('[a-f0-9]{64}:[0-9]{10}',value)):
        return None
    key_id,deadline = value.split(':')
    if not 0 < int(deadline)-time.time() <= 3600:
        return None
    return key_id, int(deadline)


async def observe(key_id, deadline):
    global _run
    ev = Evidence(key_id)
    _run = ev
    started = False
    try:
        # Wait for the old workers to drain. Validate both the gateway and a real
        # counter write before the operator's mirror-only command can take effect.
        await asyncio.sleep(150)
        while time.time() < deadline:
            signed,prior,*_,errors = ev.snapshot()
            if errors:
                raise RuntimeError
            if signed >= 2 and prior:
                break
            await asyncio.sleep(10)
        else:
            raise RuntimeError
        await run_in_threadpool(step,key_id,'mirror')
        LOG.info('edge mirror ready')
        # Only count coverage after a committed, equal pair in the new phase.
        while time.time() < deadline:
            c = ev.snapshot()
            if c[-1]:
                raise RuntimeError
            if c[2]:
                break
            await asyncio.sleep(5)
        else:
            raise RuntimeError
        prior = c[1]
        await run_in_threadpool(step,key_id,'start')
        started = True
        origin = time.monotonic()
        for tick in range(67):
            if tick:
                await asyncio.sleep(max(0,origin+tick*60-time.monotonic()))
            seconds = await run_in_threadpool(step,key_id,'status')
            c = ev.snapshot()
            if (seconds is None or abs(seconds-tick*60)>10 or c[-1] or c[1]!=prior
                    or c[2]!=sum(c[5:9]) or c[2]!=c[3]+c[4]):
                raise RuntimeError
            LOG.info(FORMAT,tick,seconds,*c)
        if seconds <= 3900:
            raise RuntimeError
        started = False
        LOG.info('edge mirror complete')
    except (Exception,asyncio.CancelledError):
        LOG.error('edge mirror interrupted')
        if started:
            try:
                await run_in_threadpool(step,key_id,'invalidate')
            except Exception:
                LOG.error('edge mirror review required')
    finally:
        _run = None
