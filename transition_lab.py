"""Disposable QA only. No external DB, provider, or production entry point."""
import contextlib
import hmac
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import time

import uvicorn
from cryptography.fernet import Fernet
from fastapi import Request
from starlette.responses import Response
import account_crypto as crypto
import account_store
import email_sender
import job_store
from edge_overlap import TransitionOrigin
from privacy_logging import configure_logging

ORIGIN = 'https://test-lk.privetek.ru'


@contextlib.contextmanager
def temporary_pg(binaries):
    if any(os.getenv(k) for k in ('DATABASE_URL','ACCOUNT_SECRET','ACCOUNT_REPORT_KEY','BREVO_API_KEY','PGHOST')):
        raise RuntimeError('Isolated QA environment required')
    with tempfile.TemporaryDirectory(prefix='pvtqa-') as folder:
        root=Path(folder)
        def run(tool, *args):
            subprocess.run([str(binaries/tool), '-D', str(root/'pg'), *args],
                           check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        run('initdb','-U','lab','--no-sync','--auth-local=trust','--auth-host=reject','--locale=C','-E','UTF8')
        run('pg_ctl','-o',f"-h '' -k {root} -p 55468 -c shared_buffers=8MB -c max_connections=12",
            '-l',str(root/'postgres.log'),'-w','start')
        try:
            os.environ.update(DATABASE_URL=f'postgresql:///postgres?host={root}&user=lab&port=55468',
                ACCOUNT_SECRET=secrets.token_hex(32), ACCOUNT_REPORT_KEY=Fernet.generate_key().decode(),
                ACCOUNT_ORIGIN=ORIGIN, ACCOUNTS_ENABLED='true', MONITOR_ENABLED='false',
                SMS_AUTH_ENABLED='false', SMS_LIVE_SEND_ENABLED='false', AI_SUMMARY_ENABLED='false',
                HIBP_ENABLED='false', PROFILE_SEARCH_ENABLED='false', REPORT_QUEUE_ENABLED='false')
            with job_store.connect() as db:
                if not db.execute('SELECT inet_server_addr() IS NULL AS ok').fetchone()['ok']:
                    raise RuntimeError('socket required')
            yield
        finally:
            run('pg_ctl','-m','fast','-w','stop')


def prepare(key,fixture):
    if not os.environ.get('DATABASE_URL','').startswith('postgresql:///postgres?host=/tmp/pvtqa-') and os.getenv('RENDER'):
        raise RuntimeError('temporary socket required')
    job_store.initialize()
    with job_store.connect() as db:
        db.execute(Path('deploy/edge-pilot/transition.sql').read_text(),prepare=False)
    if Path('.env').exists():
        raise RuntimeError('No .env on QA')
    from contextlib import asynccontextmanager
    import server

    @asynccontextmanager
    async def isolated(app):
        yield

    app=server.app
    app.router.lifespan_context=isolated
    os.environ['STATUS_API_KEY']=hmac.digest(fixture,b'summary','sha256').hex()
    inbox={}
    def capture(to_email,code,purpose):
        if not re.fullmatch(r'qa-[a-z0-9]{1,16}@example[.]com',to_email) or purpose!='register':
            raise ValueError('unsupported fixture')
        inbox['mail']=(time.monotonic(),code)
    email_sender.validate_settings=lambda:None
    email_sender.send_account_code=capture
    def synthetic_task(submission,job_id):
        try:
            job_store.record(job_id,'searching')
            job_store.record(job_id,'generating_report')
            account_store.save_report(job_id,Path('demo-report.pdf'))
            job_store.record(job_id,'provider_accepted')
        finally:
            server.guard.finish(job_id)
            server.slots.release()
    server.background_task=synthetic_task

    @app.post('/lab/mail')
    async def mail(request: Request):
        if not hmac.compare_digest(request.headers.get('authorization',''),
                                   hmac.digest(fixture,b'qa-mailbox','sha256').hex()):
            return Response(status_code=403)
        stamp,code=inbox.pop('mail',(0,None))
        if not code or time.monotonic()-stamp>300:
            return Response(status_code=404)
        return Response(Fernet(fixture).encrypt(code.encode()),headers={'Cache-Control':'no-store'})

    @app.get('/lab/counts')
    def counts(request: Request):
        from edge_cutover import source,_mapped
        pair=source(request)
        values={}
        with job_store.connect() as db:
            for name in ('draft:ip','analytics-visit:ip','analytics-event:ip','code:ip','verify:ip','login:ip','avatar-upload:ip'):
                keys=[crypto.digest('quota:'+name,s) for s in (
                    pair.legacy,pair.tag+(':mapped' if _mapped(pair.legacy) else ''))]
                rows=db.execute('SELECT window_start,requests FROM privetek_account_limits WHERE key=ANY(%s)',
                                (keys,)).fetchall()
                values[name]=rows[0]['requests'] if len(rows)==2 and rows[0]==rows[1] else (-1 if rows else 0)
            values['sessions']=db.execute('SELECT count(*) AS n FROM privetek_sessions').fetchone()['n']
            values['mirror']=db.execute('SELECT phase FROM privetek_edge_transition').fetchone()['phase']=='mirror'
        return values

    paths={
      'GET':r'/(?:lab/counts|go|account(?:/login|/register|/start|/assets/[a-zA-Z0-9_.-]+|/manifest[.]webmanifest)?|api/internal/analytics/summary|api/account/(?:auth/capabilities|me|draft|profile(?:/avatar)?|monitor|phone|security|subscriptions|profile-search|jobs(?:/[0-9a-f]{32}/(?:report|identity|status))?))',
      'POST':r'/(?:lab/mail|account/start|api/account/(?:auth/(?:login|logout|register|verify)|analytics/event|jobs))',
      'PUT':r'/api/account/profile/avatar',
      'DELETE':r'/api/account/(?:draft|profile/avatar)',
    }
    async def limited(scope,receive,send):
        if scope['type']=='http' and scope['path']!='/':
            pair=scope.get('privetek.verified_pair')
            if not pair or pair.legacy not in ('192.0.2.7','2001:db8::7') or not re.fullmatch(paths.get(scope['method'],'(?!)'),scope['path']):
                return await Response(status_code=403)(scope,receive,send)
        await app(scope,receive,send)
    return TransitionOrigin(limited,key)


if __name__=='__main__':
    if os.getenv('RENDER_SERVICE_NAME')!='privetek-transition-qa-1220':
        raise RuntimeError('wrong target')
    from pgserver._commands import POSTGRES_BIN_PATH
    configure_logging()
    key=os.environ.pop('LAB_TRANSPORT_KEY').encode()
    fixture=os.environ.pop('LAB_FIXTURE_KEY').encode()
    with temporary_pg(Path(POSTGRES_BIN_PATH)):
        target=prepare(key,fixture)
        uvicorn.run(target,host=os.getenv('HOST','127.0.0.1'),port=int(os.getenv('PORT','8000')),
                    access_log=False,log_config=None)
