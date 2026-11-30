"""Create a DAL file for an explicitly supplied Android signing certificate."""
import argparse
import json
import re
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--package', required=True)
p.add_argument('--fingerprint', required=True)
p.add_argument('--output', type=Path, required=True)
a = p.parse_args()
if not re.fullmatch(r'[a-zA-Z][\w]*(?:\.[a-zA-Z][\w]*)+', a.package):
    p.error('invalid application ID')
if not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){31}[0-9A-Fa-f]{2}', a.fingerprint):
    p.error('expected SHA-256 certificate fingerprint (32 colon-separated bytes)')
a.output.write_text(json.dumps([{
    'relation': ['delegate_permission/common.handle_all_urls'],
    'target': {'namespace': 'android_app', 'package_name': a.package,
               'sha256_cert_fingerprints': [a.fingerprint.upper()]}
}], indent=2) + '\n')
