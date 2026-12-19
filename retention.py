"""Private maintenance. Running this module directly only counts rows, even in production."""
import json
import logging
import os

import job_store

logger = logging.getLogger('privetek')
HISTORY_DAYS = 90
BATCH_SIZE = 200

# Fixed identifiers and expressions only. Keys are also the safe counter names.
EXPIRED = {
    'reports': ('privetek_account_reports', 'expires_at <= now()'),
    'sessions': ('privetek_sessions', 'expires_at <= now()'),
    'email_codes': ('privetek_account_codes', 'expires_at <= now() OR used_at IS NOT NULL OR attempts >= 5'),
    'phone_codes': ('privetek_phone_codes', 'expires_at <= now()'),
    'mfa_setup': ('privetek_mfa_setup', 'expires_at <= now()'),
    'mfa_challenges': ('privetek_mfa_challenges', 'expires_at <= now() OR attempts >= 5'),
    'rate_limits': ('privetek_account_limits', "window_start < now() - interval '2 hours'"),
    'sms_budget': ('privetek_sms_budget', 'day < CURRENT_DATE - 90'),
}
RESULT_EXPIRED = 'result_until <= now()'
LEASE_EXPIRED = 'lease_until <= now()'
# Only final states. Never age out a running job, an unknown future state or a live PDF.
# Preserve recent ownership, job events and observable analytics for the whole window.
HISTORY_FILTER = """
    j.status IN ('provider_accepted','failed','delivery_unknown')
    AND j.updated_at < now() - %s * interval '1 day'
    AND j.created_at < now() - %s * interval '1 day'
    AND NOT EXISTS (SELECT 1 FROM privetek_account_reports r
                    WHERE r.job_id=j.id AND r.expires_at > now())
    AND NOT EXISTS (SELECT 1 FROM privetek_job_owners o
                    WHERE o.job_id=j.id AND o.created_at >= now() - %s * interval '1 day')
    AND NOT EXISTS (SELECT 1 FROM privetek_job_events e
                    WHERE e.job_id=j.id AND e.created_at >= now() - %s * interval '1 day')
    AND NOT EXISTS (SELECT 1 FROM privetek_analytics_events a
                    WHERE a.job_id=j.id AND a.created_at >= now() - %s * interval '1 day')
"""
HISTORY_PARAMS = (HISTORY_DAYS,) * 5


def history_enabled():
    return os.getenv('JOB_HISTORY_CLEANUP_ENABLED', '').lower() == 'true'


def preview():
    """Consistent counts only. No migrations, locks for update, identifiers or report bodies."""
    with job_store.connect() as db:
        db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        rules = {
            **EXPIRED,
            'chat_results': ('privetek_profile_search', RESULT_EXPIRED),
            'chat_leases': ('privetek_profile_search', LEASE_EXPIRED),
            'analytics_events': ('privetek_analytics_events', "created_at < now() - interval '90 days'"),
            'analytics_challenges': ('privetek_analytics_challenges', "created_at < now() - interval '1 day'"),
            'analytics_visitors': ('privetek_analytics_visitors', "created_at < now() - interval '90 days'"),
            'paused_monitors': ('privetek_monitors', "state='paused' AND GREATEST(updated_at, COALESCE(last_checked_at, updated_at)) <= now() - interval '90 days'"),
            'monitor_runs': ('privetek_monitor_runs', "started_at <= now() - interval '90 days'"),
        }
        counts = {name: db.execute(f'SELECT count(*) AS n FROM {table} WHERE {condition}').fetchone()['n']
                  for name, (table, condition) in rules.items()}
        counts['finished_jobs'] = db.execute(
            'SELECT count(*) AS n FROM privetek_jobs j WHERE ' + HISTORY_FILTER,
            HISTORY_PARAMS).fetchone()['n']
        return dict(mode='read_only', history_enabled=history_enabled(), history_days=HISTORY_DAYS,
                    history_batch_limit=BATCH_SIZE, candidates=counts)


def expire_accounts():
    """Existing TTLs apply independently of the optional history policy."""
    with job_store.connect() as db:
        counts = {name: db.execute(f'DELETE FROM {table} WHERE {condition}').rowcount
                  for name, (table, condition) in EXPIRED.items()}
        counts['chat_results'] = db.execute(
            'UPDATE privetek_profile_search SET ciphertext=NULL,result_until=NULL WHERE ' + RESULT_EXPIRED).rowcount
        counts['chat_leases'] = db.execute(
            'UPDATE privetek_profile_search SET lease_token=NULL,lease_until=NULL WHERE ' + LEASE_EXPIRED).rowcount
        return counts


def expire_history():
    """One bounded, atomic batch per scheduled run. Never invoked by an auth request."""
    if not history_enabled():
        return {}
    with job_store.connect() as db:
        if not db.execute('SELECT pg_try_advisory_xact_lock(741920262) AS acquired').fetchone()['acquired']:
            return {'busy': 1}
        selected = db.execute('SELECT j.id FROM privetek_jobs j WHERE ' + HISTORY_FILTER +
                              ' ORDER BY j.updated_at,j.id LIMIT %s FOR UPDATE OF j SKIP LOCKED',
                              (*HISTORY_PARAMS, BATCH_SIZE)).fetchall()
        if not selected:
            return {'finished_jobs': 0}
        # Recheck under the job lock with a fresh snapshot. Only the normal PDF expiry
        # operation may remove reports, never a cascading history deletion.
        ids = [row['id'] for row in db.execute(
            'SELECT j.id FROM privetek_jobs j WHERE j.id = ANY(%s) AND ' + HISTORY_FILTER +
            ' AND NOT EXISTS (SELECT 1 FROM privetek_account_reports r WHERE r.job_id=j.id)',
            ([row['id'] for row in selected], *HISTORY_PARAMS)).fetchall()]
        if not ids:
            return {'finished_jobs': 0}
        db.execute('DELETE FROM privetek_job_events WHERE job_id = ANY(%s)', (ids,))
        # Ownership rows cascade. Analytics has no FK, so remove only expired events.
        db.execute("""DELETE FROM privetek_analytics_events WHERE job_id = ANY(%s)
                      AND created_at < now() - %s * interval '1 day'""", (ids, HISTORY_DAYS))
        deleted = db.execute('DELETE FROM privetek_jobs WHERE id = ANY(%s)', (ids,)).rowcount
        if deleted != len(ids):
            raise RuntimeError('Incomplete history batch')
        return {'finished_jobs': deleted}


def scheduled_cleanup():
    """Run on startup and hourly. Each category commits or fails independently."""
    import acquisition
    import monitor_store
    for category, operation in [('accounts', expire_accounts), ('analytics', acquisition.cleanup),
                                ('monitoring', monitor_store.cleanup), ('history', expire_history)]:
        try:
            counts = operation()
            if counts:
                logger.info('retention category=%s counts=%s', category, counts)
        except Exception as error:
            logger.error('account_cleanup_failed=%s category=%s', type(error).__name__, category)


if __name__ == '__main__':
    try:
        print(json.dumps(preview(), sort_keys=True))
    except Exception as error:
        raise SystemExit('retention_preview_failed=' + type(error).__name__) from None
