"""Transactional PostgreSQL account store. All tenant reads require a verified owner."""
import secrets
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4
from cryptography.fernet import InvalidToken
import job_store
import quota_observation
import edge_cutover
import mirror_run
import edge_private
from account_crypto import digest, email_key, password_matches, report_cipher


def now():
    return datetime.now(timezone.utc)


def quota(items):
    """Independent committed counters: failures also consume quota across workers."""
    try:
        return _charge(items)
    except Exception:
        mirror_run.failed()
        raise


def _charge(items):
    evidence = None
    private_proof = False
    allowed = True
    observation = None
    with job_store.connect() as db:
        for name, value, limit in sorted(items):
            shadow = sibling = None
            if name.endswith(':ip'):
                key, shadow, sibling = edge_cutover.keys(db, name, value)
            else:
                key = digest('quota:' + name, value)
            row = db.execute('''INSERT INTO privetek_account_limits (key) VALUES (%s)
                ON CONFLICT (key) DO UPDATE SET
                requests = CASE WHEN privetek_account_limits.window_start < CURRENT_TIMESTAMP - INTERVAL '1 hour'
                    THEN 1 ELSE privetek_account_limits.requests + 1 END,
                window_start = CASE WHEN privetek_account_limits.window_start < CURRENT_TIMESTAMP - INTERVAL '1 hour'
                    THEN CURRENT_TIMESTAMP ELSE privetek_account_limits.window_start END
                RETURNING requests,window_start''', (key,)).fetchone()
            if shadow is not None:
                edge_cutover.mirror(db, shadow, row)
            elif name.endswith(':ip') and isinstance(value, str):
                observation = quota_observation.copy_window(db, name, value, row)
            if name.endswith(':ip') and isinstance(value, edge_cutover.VerifiedPair):
                private_proof = value.legacy is None and shadow is None
                evidence = (name, shadow is not None, row['requests'])
            total = row['requests'] + edge_cutover.remaining(db, sibling)
            allowed = allowed and total <= limit
    if evidence:
        mirror_run.committed(*evidence,allowed)
        if private_proof:
            edge_private.observed(evidence[0], evidence[2], allowed)
    quota_observation.committed(observation)
    return allowed


def put_code(challenge, email, purpose, code_hash, pending_hash):
    key = email_key(email)
    with job_store.connect() as db:
        # Serialize issuance with registration/reset and avoid multiple active challenges.
        db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (key,))
        if purpose == 'register':
            existing = db.execute('SELECT id FROM privetek_users WHERE email_key = %s', (key,)).fetchone()
            if existing:
                return False
        elif not db.execute('SELECT id FROM privetek_users WHERE email_key = %s', (key,)).fetchone():
            return False
        db.execute('DELETE FROM privetek_account_codes WHERE email_key = %s AND purpose = %s', (key, purpose))
        db.execute('''INSERT INTO privetek_account_codes
            (id,email,email_key,purpose,code_hash,pending_password_hash,expires_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s)''',
            (challenge, email if purpose == 'register' else '', key, purpose, code_hash, pending_hash, now() + timedelta(minutes=10)))
    return True


def cancel_code(challenge):
    with job_store.connect() as db:
        db.execute('DELETE FROM privetek_account_codes WHERE id = %s', (challenge,))


def redeem(challenge, supplied_hash, purpose, new_hash=None):
    with job_store.connect() as db:
        row = db.execute('SELECT * FROM privetek_account_codes WHERE id = %s FOR UPDATE', (challenge,)).fetchone()
        if not row or row['purpose'] != purpose or row['used_at'] or row['attempts'] >= 5 or row['expires_at'] <= now():
            return False
        if not secrets.compare_digest(row['code_hash'], supplied_hash):
            if row['attempts'] >= 4:
                db.execute('DELETE FROM privetek_account_codes WHERE id = %s', (challenge,))
            else:
                db.execute('UPDATE privetek_account_codes SET attempts = attempts + 1 WHERE id = %s', (challenge,))
            return False
        if purpose == 'register':
            created = db.execute('''INSERT INTO privetek_users (id,email,email_key,password_hash)
                VALUES (%s,%s,%s,%s) ON CONFLICT (email_key) DO NOTHING RETURNING id''',
                (uuid4().hex, row['email'], row['email_key'], row['pending_password_hash'])).fetchone()
            if created:
                import acquisition
                acquisition.transaction_event(db, acquisition.registered, challenge, created['id'])
        else:
            user = db.execute('SELECT id FROM privetek_users WHERE email_key = %s FOR UPDATE', (row['email_key'],)).fetchone()
            if not user or not new_hash:
                return False
            db.execute('UPDATE privetek_users SET password_hash = %s WHERE id = %s', (new_hash, user['id']))
            db.execute('DELETE FROM privetek_sessions WHERE user_id = %s', (user['id'],))
            db.execute('DELETE FROM privetek_mfa_challenges WHERE user_id = %s', (user['id'],))
            db.execute('DELETE FROM privetek_mfa_setup WHERE user_id = %s', (user['id'],))
        # registered() has copied the attribution before the challenge FK cascades.
        db.execute('DELETE FROM privetek_account_codes WHERE id = %s', (challenge,))
    return True


def login(email, password, token_hash):
    with job_store.connect() as db:
        user = db.execute('SELECT * FROM privetek_users WHERE email_key = %s FOR UPDATE', (email_key(email),)).fetchone()
        valid = password_matches(user['password_hash'] if user else None, password)
        if not user or not valid:
            return False
        if user['mfa_enabled']:
            from account_mfa import login_challenge
            return login_challenge(db, user)
        db.execute('INSERT INTO privetek_sessions (token_hash,user_id,expires_at) VALUES (%s,%s,%s)',
                   (token_hash, user['id'], now() + timedelta(days=7)))
    return True


def session(token_hash):
    with job_store.connect() as db:
        return db.execute('''SELECT u.id,u.email,u.email_key FROM privetek_sessions s
            JOIN privetek_users u ON u.id = s.user_id
            WHERE s.token_hash = %s AND s.expires_at > CURRENT_TIMESTAMP''', (token_hash,)).fetchone()


def logout(token_hash):
    with job_store.connect() as db:
        db.execute('DELETE FROM privetek_sessions WHERE token_hash = %s', (token_hash,))


def list_jobs(owner_key, limit=20, offset=0):
    with job_store.connect() as db:
        rows = db.execute('''SELECT j.id,j.status,j.created_at,j.updated_at,
            (r.job_id IS NOT NULL AND r.expires_at > CURRENT_TIMESTAMP) AS report_available,
            r.expires_at AS report_expires_at,
            (r.identity_ciphertext IS NOT NULL AND r.expires_at > CURRENT_TIMESTAMP) AS identity_available,
            CASE WHEN r.expires_at > CURRENT_TIMESTAMP THEN r.identity_ciphertext END AS history_snapshot
            FROM privetek_jobs j JOIN privetek_job_owners o ON o.job_id = j.id
            LEFT JOIN privetek_account_reports r ON r.job_id = j.id
            WHERE o.email_key = %s ORDER BY j.created_at DESC,j.id DESC LIMIT %s OFFSET %s''',
            (owner_key, limit + 1, offset)).fetchall()
    from report_overview import summarize
    items = rows[:limit]
    for row in items:
        encrypted = row.pop('history_snapshot', None)
        row['summary'] = None
        if encrypted:
            try:
                row['summary'] = summarize(json.loads(report_cipher().decrypt(bytes(encrypted))))
            except (InvalidToken, ValueError, TypeError, UnicodeError, RecursionError):
                # A missing/corrupt legacy summary must not hide the owner's history.
                pass
    return dict(items=items, has_more=len(rows) > limit, offset=offset)


def save_report(job_id, pdf_path, identity=None):
    if isinstance(pdf_path, bytes):
        content = pdf_path
    else:
        path = Path(pdf_path)
        if path.stat().st_size > 5 * 1024 * 1024:
            raise ValueError('Report too large')
        content = path.read_bytes()
    if not content.startswith(b'%PDF-') or len(content) > 5 * 1024 * 1024:
        raise ValueError('Report invalid or too large')
    ciphertext = report_cipher().encrypt(content)
    identity_ciphertext = None
    if identity is not None:
        payload = json.dumps(identity, ensure_ascii=False).encode()
        if len(payload) > 256 * 1024:
            raise ValueError('Identity snapshot too large')
        identity_ciphertext = report_cipher().encrypt(payload)
    with job_store.connect() as db:
        saved = db.execute('''INSERT INTO privetek_account_reports (job_id,ciphertext,expires_at,identity_ciphertext,identity_revision)
            SELECT %s,%s,%s,%s,%s WHERE EXISTS (SELECT 1 FROM privetek_job_owners WHERE job_id = %s)
            ON CONFLICT (job_id) DO NOTHING RETURNING job_id''', (job_id, ciphertext, now() + timedelta(days=30), identity_ciphertext, 1 if identity is not None else 0, job_id)).fetchone()
        if saved:
            import acquisition
            acquisition.transaction_event(db, acquisition.job_event, job_id, 'report_ready')


def report(owner_key, job_id):
    with job_store.connect() as db:
        row = db.execute('''SELECT r.ciphertext FROM privetek_account_reports r
            JOIN privetek_job_owners o ON o.job_id = r.job_id
            WHERE r.job_id = %s AND o.email_key = %s AND r.expires_at > CURRENT_TIMESTAMP''',
            (job_id, owner_key)).fetchone()
    return report_cipher().decrypt(bytes(row['ciphertext'])) if row else None


def delete_report(owner_key, job_id):
    with job_store.connect() as db:
        db.execute('''DELETE FROM privetek_account_reports r USING privetek_job_owners o
            WHERE r.job_id = o.job_id AND r.job_id = %s AND o.email_key = %s''', (job_id, owner_key))


class AccountDeletionBusy(RuntimeError):
    pass


def delete_account(user_id, owner_key, token_hash, password):
    """Remove account-owned records atomically after checking the current session and password."""
    with job_store.connect() as db:
        db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (owner_key,))
        # Password recovery locks the challenge before the user. Use the same order.
        db.execute('SELECT id FROM privetek_account_codes WHERE email_key=%s FOR UPDATE', (owner_key,)).fetchall()
        user = db.execute('''SELECT u.password_hash FROM privetek_users u
            WHERE u.id=%s AND u.email_key=%s AND EXISTS (
                SELECT 1 FROM privetek_sessions s WHERE s.user_id=u.id AND s.token_hash=%s
                AND s.expires_at>CURRENT_TIMESTAMP) FOR UPDATE''',
            (user_id, owner_key, token_hash)).fetchone()
        if not user or not password_matches(user['password_hash'], password):
            return False
        active_job = db.execute('''SELECT 1 FROM privetek_jobs j
            JOIN privetek_job_owners o ON o.job_id=j.id
            WHERE o.email_key=%s AND j.status IN ('accepted','searching','generating_report','sending')
            LIMIT 1''', (owner_key,)).fetchone()
        profile_search = db.execute('''SELECT lease_until>CURRENT_TIMESTAMP AS busy
            FROM privetek_profile_search WHERE user_id=%s FOR UPDATE''', (user_id,)).fetchone()
        monitor = db.execute('''SELECT lease_until>CURRENT_TIMESTAMP AS busy
            FROM privetek_monitors WHERE user_id=%s FOR UPDATE''', (user_id,)).fetchone()
        sending = db.execute('''SELECT 1 FROM privetek_monitor_runs
            WHERE user_id=%s AND mail_state='sending'
            AND mail_started_at>CURRENT_TIMESTAMP-INTERVAL '15 minutes' LIMIT 1''', (user_id,)).fetchone()
        if active_job or (profile_search and profile_search['busy']) or (monitor and monitor['busy']) or sending:
            raise AccountDeletionBusy()

        db.execute('''DELETE FROM privetek_phone_codes c USING privetek_account_phones p
            WHERE p.user_id=%s AND c.phone_key=p.phone_key''', (user_id,))
        db.execute('''DELETE FROM privetek_analytics_events e USING privetek_job_owners o
            WHERE e.job_id=o.job_id AND o.email_key=%s''', (owner_key,))
        db.execute('''DELETE FROM privetek_job_events e USING privetek_job_owners o
            WHERE e.job_id=o.job_id AND o.email_key=%s''', (owner_key,))
        db.execute('''DELETE FROM privetek_jobs j USING privetek_job_owners o
            WHERE j.id=o.job_id AND o.email_key=%s''', (owner_key,))
        db.execute('DELETE FROM privetek_account_codes WHERE email_key=%s', (owner_key,))
        # Foreign keys cascade to sessions, profile/avatar, MFA, subscriptions and monitoring.
        db.execute('DELETE FROM privetek_users WHERE id=%s', (user_id,))
    return True


def cleanup():
    """Compatibility entry point. Optional history deletion is scheduler-only."""
    import monitor_store
    import retention
    retention.expire_accounts()
    monitor_store.cleanup()


def identity_snapshot(owner_key, job_id):
    with job_store.connect() as db:
        row = db.execute("""SELECT r.identity_ciphertext FROM privetek_account_reports r
            JOIN privetek_job_owners o ON o.job_id=r.job_id
            WHERE r.job_id=%s AND o.email_key=%s AND r.expires_at>CURRENT_TIMESTAMP""", (job_id, owner_key)).fetchone()
    return json.loads(report_cipher().decrypt(bytes(row['identity_ciphertext']))) if row and row['identity_ciphertext'] else None


def identity_decision(owner_key, job_id, revision, item_id, decision):
    from identity_resolution import decide
    return _identity_change(owner_key, job_id, revision, lambda snapshot: decide(snapshot, item_id, decision))


def identity_action(owner_key, job_id, revision, item_id, action_id, completed):
    from finding_advice import mark_action
    return _identity_change(owner_key, job_id, revision, lambda snapshot: mark_action(snapshot, item_id, action_id, completed))


def _identity_change(owner_key, job_id, revision, change):
    with job_store.connect() as db:
        row = db.execute("""SELECT r.identity_ciphertext,r.identity_revision FROM privetek_account_reports r
            JOIN privetek_job_owners o ON o.job_id=r.job_id
            WHERE r.job_id=%s AND o.email_key=%s AND r.expires_at>CURRENT_TIMESTAMP FOR UPDATE OF r""", (job_id, owner_key)).fetchone()
        if not row or not row['identity_ciphertext']:
            return None
        if row['identity_revision'] != revision:
            raise RuntimeError('Identity revision conflict')
        snapshot = json.loads(report_cipher().decrypt(bytes(row['identity_ciphertext'])))
        updated = change(snapshot)
        ciphertext = report_cipher().encrypt(json.dumps(updated, ensure_ascii=False).encode())
        db.execute('UPDATE privetek_account_reports SET identity_ciphertext=%s,identity_revision=%s WHERE job_id=%s',
                   (ciphertext, updated['revision'], job_id))
    return updated
