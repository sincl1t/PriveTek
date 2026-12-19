"""Synthetic disposable PostgreSQL only. No provider requests."""
import json
import logging
import os

import pytest

import account_store
import acquisition
import job_store
import retention
from test_accounts import db, settings, register, login, client  # noqa: F401


def add_job(conn, name, status='provider_accepted', days=91):
    conn.execute("""INSERT INTO privetek_jobs(id,status,created_at,updated_at)
                    VALUES (%s,%s,now()-%s*interval '1 day',now()-%s*interval '1 day')""",
                 (name, status, days, days))
    conn.execute("""INSERT INTO privetek_job_owners(job_id,email_key,created_at)
                    SELECT id,'synthetic-owner',created_at FROM privetek_jobs WHERE id=%s""", (name,))
    conn.execute("""INSERT INTO privetek_job_events(job_id,status,created_at)
                    SELECT id,status,created_at FROM privetek_jobs WHERE id=%s""", (name,))


def test_history_preview_read_only_and_scheduler_default(db, monkeypatch, caplog):
    monkeypatch.delenv('JOB_HISTORY_CLEANUP_ENABLED', raising=False)
    with job_store.connect() as conn:
        add_job(conn, 'synthetic-old-job')
        add_job(conn, 'current')
        conn.execute("""INSERT INTO privetek_account_reports(job_id,ciphertext,identity_ciphertext,expires_at)
                        VALUES ('current','private','private',now()+interval '1 day'),
                               ('synthetic-old-job','expired','expired',now()-interval '1 second')""")
    before = retention.preview()
    assert before['candidates']['reports'] == before['candidates']['finished_jobs'] == 1
    assert before['history_enabled'] is False
    assert 'synthetic' not in json.dumps(before)
    assert retention.preview() == before
    caplog.set_level(logging.INFO, logger='privetek')
    retention.scheduled_cleanup()
    assert retention.preview()['candidates']['reports'] == 0
    assert job_store.get('synthetic-old-job')
    monkeypatch.setenv('JOB_HISTORY_CLEANUP_ENABLED', 'true')
    assert retention.preview()['candidates']['finished_jobs'] == 1
    assert job_store.get('synthetic-old-job')
    retention.scheduled_cleanup()
    assert job_store.get('synthetic-old-job') is None
    assert job_store.get('current')
    with job_store.connect() as conn:
        assert conn.execute('SELECT job_id FROM privetek_job_owners').fetchall() == [{'job_id':'current'}]
        assert conn.execute('SELECT job_id FROM privetek_job_events').fetchall() == [{'job_id':'current'}]
        assert conn.execute('SELECT job_id FROM privetek_account_reports').fetchall() == [{'job_id':'current'}]
    assert retention.expire_history() == {'finished_jobs':0}
    assert 'synthetic' not in caplog.text and 'private' not in caplog.text


def test_history_age_status_activity_and_batch(db, monkeypatch):
    monkeypatch.setenv('JOB_HISTORY_CLEANUP_ENABLED', 'true')
    monkeypatch.setattr(retention, 'BATCH_SIZE', 2)
    protected = ['accepted','searching','generating_report','sending','future_state']
    with job_store.connect() as conn:
        for state in protected:
            add_job(conn, state, state)
        for key in ['live','edited','recent_event','recent_owner','recent_stats']:
            add_job(conn, key)
        add_job(conn, 'recent', days=89)
        conn.execute("UPDATE privetek_jobs SET updated_at=now() WHERE id='edited'")
        conn.execute("UPDATE privetek_job_events SET created_at=now() WHERE job_id='recent_event'")
        conn.execute("UPDATE privetek_job_owners SET created_at=now() WHERE job_id='recent_owner'")
        conn.execute("""INSERT INTO privetek_analytics_events(dedup_key,kind,job_id)
                        VALUES ('stats','report_ready','recent_stats')""")
        conn.execute("""INSERT INTO privetek_account_reports(job_id,ciphertext,expires_at)
                        VALUES ('live','private',now()+interval '1 day')""")
        for state in ['failed','provider_accepted','delivery_unknown']:
            add_job(conn, state, state)
        conn.execute("""INSERT INTO privetek_analytics_events(dedup_key,kind,job_id,created_at)
                        VALUES ('stale','report_failed','failed',now()-interval '91 days')""")
    assert retention.preview()['candidates']['finished_jobs'] == 3
    assert retention.expire_history() == {'finished_jobs':2}
    assert retention.expire_history() == {'finished_jobs':1}
    with job_store.connect() as conn:
        assert {r['id'] for r in conn.execute('SELECT id FROM privetek_jobs')} == set(
            protected + ['live','edited','recent_event','recent_owner','recent_stats','recent'])
        assert conn.execute('SELECT dedup_key FROM privetek_analytics_events').fetchall() == [{'dedup_key':'stats'}]


@pytest.mark.skipif(os.getenv('ACCOUNTS_NATIVE_POSTGRES_TESTS') != '1', reason='requires concurrent transactions')
def test_competing_cleanup_and_busy_job(db, monkeypatch):
    monkeypatch.setenv('JOB_HISTORY_CLEANUP_ENABLED', 'true')
    with job_store.connect() as conn:
        add_job(conn,'locked')
        add_job(conn,'other')
    with job_store.connect() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(741920262)')
        assert retention.expire_history() == {'busy':1}
    with job_store.connect() as conn:
        conn.execute("SELECT id FROM privetek_jobs WHERE id='locked' FOR UPDATE")
        assert retention.expire_history() == {'finished_jobs':1}
        conn.execute("UPDATE privetek_jobs SET status='sending' WHERE id='locked'")
    assert retention.expire_history() == {'finished_jobs':0}
    assert job_store.get('locked')['history']


def test_rollback_and_isolation(db,monkeypatch,caplog):
    monkeypatch.setenv('JOB_HISTORY_CLEANUP_ENABLED','true')
    with job_store.connect() as conn:
        add_job(conn,'protected')
        conn.execute("CREATE TABLE retention_test_lock (job_id text REFERENCES privetek_jobs(id))")
        conn.execute("INSERT INTO retention_test_lock VALUES ('protected')")
    try:
        def failed():
            raise RuntimeError('sensitive@example.com')
        monkeypatch.setattr(acquisition,'cleanup',failed)
        retention.scheduled_cleanup()
        assert 'category=analytics' in caplog.text and 'category=history' in caplog.text
        assert 'sensitive@example.com' not in caplog.text
        assert job_store.get('protected')['history']
    finally:
        with job_store.connect() as conn:
            conn.execute('DROP TABLE retention_test_lock')


def test_code_minimization_and_profile_state(db,monkeypatch):
    c=client()
    challenge,code=register(c,db)
    login(c)
    assert account_store.put_code('reset','owner@example.com','reset','fake',None)
    with job_store.connect() as conn:
        assert conn.execute('SELECT id,email FROM privetek_account_codes').fetchall() == [{'id':'reset','email':''}]
        conn.execute("""INSERT INTO privetek_profile_search(user_id,free_used,access_until,lease_until,lease_token,ciphertext,result_until)
                        SELECT id,true,now()+interval '1 day',now()-interval '1 minute','token','sample',now() FROM privetek_users""")
    for _ in range(5):
        assert not account_store.redeem('reset','wrong','reset')
    assert not account_store.redeem('reset','fake','reset','unused')
    assert retention.preview()['candidates']['chat_results'] == 1
    retention.scheduled_cleanup()
    with job_store.connect() as conn:
        assert not conn.execute('SELECT 1 FROM privetek_account_codes').fetchone()
        row=conn.execute('SELECT * FROM privetek_profile_search').fetchone()
        assert row['free_used'] and row['access_until']
        assert all(row[field] is None for field in ('ciphertext','result_until','lease_token','lease_until'))
    assert c.get('/api/account/me').status_code==200
