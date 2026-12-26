"""Only diagnostic events with explicitly permitted fields reach the log handlers."""
import logging

_FILTERED = object()
_STAGES = {'start', 'search', 'pdf', 'archive', 'mail'}
_CATEGORIES = {'accounts', 'history', 'monitoring', 'analytics'}
_COUNTERS = {
    'reports', 'sessions', 'email_codes', 'phone_codes', 'mfa_setup', 'mfa_challenges',
    'rate_limits', 'sms_budget', 'chat_results', 'chat_leases', 'finished_jobs', 'busy',
}
_SOURCES = {
    'GitHub', 'GitLab', 'Codeberg', 'Hugging Face', 'DEV', 'Hacker News', 'Keybase',
    'Lichess', 'Chess.com', 'Wikipedia', 'Discourse Meta', 'Roblox', 'Scratch',
    'Codewars', 'Bluesky', 'OpenStreetMap', 'RubyGems',
}
_ERRORS = {
    'TimeoutError', 'ConnectTimeout', 'ReadTimeout', 'WriteTimeout', 'PoolTimeout',
    'ConnectError', 'ReadError', 'HTTPError', 'HTTPStatusError', 'RemoteProtocolError',
    'OperationalError', 'InterfaceError', 'DatabaseError', 'IntegrityError', 'QueryCanceled',
    'LockNotAvailable', 'ForeignKeyViolation', 'DeadlockDetected', 'UniqueViolation',
    'RuntimeError', 'ValueError', 'TypeError', 'KeyError', 'AttributeError', 'OSError',
    'InvalidToken', 'JSONDecodeError', 'DeliveryError', 'StoreNotConfigured',
}
_FAILURES = {
    'discovery_probe_failed=%s', 'monitor_notice_unconfirmed=%s',
    'monitor_scan_failed=%s', 'account_cleanup_failed=%s',
}
_FIXED = {
    'edge private committed', 'edge transition not applied',
    'edge mirror ready', 'edge mirror complete', 'edge mirror interrupted', 'edge mirror review required',
    'quota observation preflight verified',
    'report accepted', 'report submitted_to_mail_provider', 'report status_store_failed',
    'analytics_write_unavailable', 'Application startup complete.',
    'Waiting for application startup.', 'Shutting down', 'Application shutdown complete.',
    'Waiting for application shutdown.', 'Exception in ASGI application',
}


def _choice(value, choices, fallback='other'):
    return value if type(value) is str and value in choices else fallback


def _number(value, low=0, high=9999999):
    return value if type(value) is int and low <= value <= high else 0


def _diagnostic(record):
    # Never format arbitrary messages or interpolate user input, even for an exception.
    fmt, args = record.msg, record.args
    if type(fmt) is not str:
        return 'diagnostic redacted'
    if fmt in _FIXED and not args:
        return fmt
    if record.name == 'uvicorn.error' and fmt.startswith('Uvicorn running on '):
        return 'server ready'
    if record.name not in ('privetek', 'privetek.profile_search'):
        return 'diagnostic redacted'
    if fmt == 'retention category=%s counts=%s' and isinstance(args, tuple) and len(args) == 2:
        category, counts = args
        if type(counts) is dict:
            safe = {k: _number(counts[k]) for k in sorted(_COUNTERS) if k in counts}
            return fmt % (_choice(category, _CATEGORIES), safe)
    if not isinstance(args, tuple):
        return 'diagnostic redacted'
    if fmt in _FAILURES and len(args) == 1:
        return fmt % _choice(args[0], _ERRORS)
    if (fmt == 'edge private action=%s continued=%d allowed=%d' and len(args) == 3
            and type(args[0]) is str and args[0] in ('draft', 'login', 'mfa')
            and all(type(n) is int and n in (0, 1) for n in args[1:])):
        return fmt % args
    if (fmt == ('edge mirror tick=%d seconds=%d verified=%d prior=%d pairs=%d continued=%d '
                'first=%d drafts=%d visits=%d events=%d account=%d limited=%d errors=%d')
            and len(args)==13 and all(type(n) is int and 0 <= n <= 9999999 for n in args)):
        return fmt % args
    if (fmt == 'quota observation minute=%d ok=%d invalid=%d account=%d draft=%d visit=%d event=%d missing=%d conflict=%d errors=%d login=%d mfa=%d send=%d login_ok=%d mfa_ok=%d me_ok=%d'
            and len(args) == 16 and all(type(n) is int and 0 <= n <= 9999999 for n in args)):
        return fmt % args
    if len(args) == 2:
        first, second = args
        if fmt == 'report stage=%s failed=%s':
            return fmt % (_choice(first, _STAGES), _choice(second, _ERRORS))
        if fmt == 'account_cleanup_failed=%s category=%s':
            return fmt % (_choice(first, _ERRORS), _choice(second, _CATEGORIES))
        if fmt == 'discovery_probe verified=%d total=%d':
            return fmt % (_number(first), _number(second))
        if fmt == 'profile_source_unavailable source=%s http=%s':
            return fmt % (_choice(first, _SOURCES), _number(second, 100, 599))
        if fmt == 'profile_source_unavailable source=%s reason=%s':
            return fmt % (_choice(first, _SOURCES), _choice(second, _ERRORS))
    return 'diagnostic redacted'


class PrivacyFilter(logging.Filter):
    def filter(self, record):
        if getattr(record, '_privetek_filtered', None) is _FILTERED:
            return True
        error = record.exc_info[0] if record.exc_info else None
        record.exc_info = record.exc_text = record.stack_info = None
        record.__dict__.pop('color_message', None)
        record.__dict__.pop('message', None)
        if record.name == 'uvicorn.access':
            # AccessFormatter requires a five-tuple. Never retain client or target.
            if not isinstance(record.args, tuple) or len(record.args) != 5:
                return False
            _, method, _, version, status = record.args
            record.msg = '%s - "%s %s HTTP/%s" %d'
            record.args = ('[client]', _choice(method, {'GET','HEAD','POST','PUT','PATCH','DELETE','OPTIONS'}),
                           '[path]', _choice(version, {'1.0','1.1','2','2.0','3'}), _number(status, 100, 599))
            record._privetek_filtered = _FILTERED
            return True
        record.msg, record.args = _diagnostic(record), ()
        if error:
            record.msg += ' exception=' + _choice(error.__name__, _ERRORS)
        record._privetek_filtered = _FILTERED
        return True


def configure_logging():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    for name in ('', 'privetek', 'privetek.profile_search', 'uvicorn', 'uvicorn.error',
                 'uvicorn.access', 'httpx', 'httpcore'):
        logger = logging.getLogger(name)
        for handler in logger.handlers:
            if not any(isinstance(item, PrivacyFilter) for item in handler.filters):
                handler.addFilter(PrivacyFilter())
    for name in ('httpx', 'httpcore'):
        logging.getLogger(name).setLevel(logging.WARNING)
