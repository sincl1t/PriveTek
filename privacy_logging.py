"""Sanitize log output, including third-party HTTP request messages."""
import logging
import re


class PrivacyFilter(logging.Filter):
    def filter(self, record):
        # Uvicorn's AccessFormatter unpacks five arguments. Keep only the method,
        # protocol version and status, never the client address or request target.
        if record.name == 'uvicorn.access' and isinstance(record.args, tuple) and len(record.args) == 5:
            _, method, _, version, status = record.args
            record.args = ('[client]', method, '[path]', version, status)
            record.exc_info = record.exc_text = record.stack_info = None
            return True
        message = record.getMessage()
        message = re.sub(r'https?://[^\s\"\']+', '[URL redacted]', message)
        message = re.sub(r'[\w.+%-]+(?:@|%40)[\w.-]+', '[email redacted]', message,
                         flags=re.IGNORECASE)
        # Keep a short correlation prefix instead of a reusable full job identifier.
        message = re.sub(r'\bjob=([a-f0-9]{12})[a-f0-9]{20}\b', r'job=\1…', message, flags=re.I)
        message = re.sub(r'(?<!\w)(?:\+|%2[Bb])\d(?:[ ()-]{0,3}\d){7,14}(?!\d)',
                         '[phone redacted]', message)
        message = re.sub(r'(?i)\b(authorization|password|api[_-]?key|token|phone|otp)\s*[:=]\s*'
                         r'(?:(?:bearer|basic)\s+)?[^,\n;]+', r'\1=[redacted]', message)
        record.msg, record.args = message, ()
        # Exception text can contain request bodies, credentials or personal data.
        if record.exc_info:
            record.msg += ' exception=' + record.exc_info[0].__name__
            record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        return True


def configure_logging():
    logging.basicConfig(level=logging.INFO,
                        format='%(asctime)s %(levelname)s %(message)s')
    for name in ('', 'uvicorn', 'uvicorn.error', 'uvicorn.access', 'httpx', 'httpcore'):
        logger = logging.getLogger(name)
        for handler in logger.handlers:
            if not any(isinstance(item, PrivacyFilter) for item in handler.filters):
                handler.addFilter(PrivacyFilter())
    for name in ('httpx', 'httpcore'):
        logging.getLogger(name).setLevel(logging.WARNING)
