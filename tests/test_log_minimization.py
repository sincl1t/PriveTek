import logging
import subprocess
import sys
from io import StringIO
from pathlib import Path

import pytest

from privacy_logging import PrivacyFilter


def emit(fmt, *args, name='privetek', exc=None):
    stream = StringIO()
    sink = logging.StreamHandler(stream)
    sink.addFilter(PrivacyFilter())
    sink.addFilter(PrivacyFilter())  # duplicate handlers must not expose or double-format values
    record = logging.LogRecord(name, logging.ERROR, '', 0, fmt, args, exc)
    record.stack_info = record.exc_text = record.color_message = 'sensitive'
    sink.handle(record)
    assert record.exc_info is None and not record.exc_text and not record.stack_info
    assert not hasattr(record, 'color_message')
    return stream.getvalue().strip()


@pytest.mark.parametrize('message', [
    'Address 2001:db8::1 contact user@example.com',
    'Cookie: __Host-privetek_session=private; other=private',
    'Bearer private /api/account/jobs/' + 'a'*32 + '/report',
    'username=demo123 ip=192.0.2.1 phone=12025550123',
    'job=' + 'f'*32 + ' accepted',
    'smoke\nreport accepted',
    {'otp': '00001111', 'password': 'private'},
])
def test_unlisted_content_omitted(message):
    assert emit(message) == 'diagnostic redacted'


def test_diagnostics_survive_without_payloads():
    assert emit('report stage=%s failed=%s','mail','DeliveryError') == 'report stage=mail failed=DeliveryError'
    assert emit('retention category=%s counts=%s','accounts',{'reports':2,'sessions':'private','address':1}) == (
        "retention category=accounts counts={'reports': 2, 'sessions': 0}")
    assert emit('account_cleanup_failed=%s category=%s','OperationalError','accounts') == (
        'account_cleanup_failed=OperationalError category=accounts')
    assert emit('discovery_probe verified=%d total=%d',2,3) == 'discovery_probe verified=2 total=3'
    assert emit('Application startup complete.',name='uvicorn.error') == 'Application startup complete.'
    assert emit('profile_source_unavailable source=%s http=%s','GitHub',503,
                name='privetek.profile_search') == 'profile_source_unavailable source=GitHub http=503'


def test_untrusted_arguments_and_exceptions():
    assert emit('report stage=%s failed=%s','user@example.com','MyPrivateName') == 'report stage=other failed=other'
    assert emit('profile_source_unavailable source=%s http=%s','@demo','12345678') == (
        'profile_source_unavailable source=other http=0')
    assert emit('report accepted\nprivate') == 'diagnostic redacted'
    assert emit('rejected %s', 'private', name='httpx', exc=(RuntimeError,RuntimeError('sensitive'),None)) == (
        'diagnostic redacted exception=RuntimeError')
    assert emit('invalid access %s', 'secret', name='uvicorn.access') == ''
    assert emit('private', '192.0.2.1','POST','?token=private','1.1',403,name='uvicorn.access') == (
        '[client] - "POST [path] HTTP/1.1" 403')


def test_server_logging_in_a_fresh_interpreter():
    # No pytest log capture handlers or configured providers in this child.
    code = """
import logging
from privacy_logging import configure_logging
configure_logging()
configure_logging()
app = logging.getLogger('privetek')
app.info('report accepted')
app.error('report stage=%s failed=%s', 'archive', 'OperationalError')
try:
    raise ValueError('private@example.com')
except ValueError:
    app.exception('request body: %s', 'secret')
logging.getLogger('httpx').warning('GET https://example.test/secret?token=private')
logging.getLogger('uvicorn.error').error('client: 203.0.113.7')
"""
    proc = subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).resolve().parents[1],
                          capture_output=True, text=True, timeout=10, check=True)
    lines = proc.stdout + proc.stderr
    assert lines.count('report accepted') == 1
    assert 'report stage=archive failed=OperationalError' in lines
    assert 'exception=ValueError' in lines
    assert all(value not in lines for value in ('private','secret','203.0.113.7','Traceback'))
