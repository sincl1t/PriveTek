"""Build candidates from the audited PR 80 baseline. Writes to a NEW directory only."""

from pathlib import Path
import argparse
import hashlib

BASELINE = (
    '000bbcd7b052e3e92705825bb6c4192b92aaf22227ff0d136dec2645207a96b3',
    '03acd95aaccd5313e3dbd5bf90e8068f611cf44ef8475efaff4a5644960329f3',
)
ROOT = Path(__file__).parent


def prepare(site, upstream, output):
    if tuple(hashlib.sha256(f.read_bytes()).hexdigest() for f in (site, upstream)) != BASELINE:
        raise ValueError('Configuration changed. Review the current live files first.')
    host, proxy = site.read_text(), upstream.read_text()
    old = 'proxy_set_header X-Forwarded-For $remote_addr;'
    include = 'include /etc/nginx/snippets/privetek-lk-upstream-v76.inc;'
    if (
        proxy.count(old) != 1
        or host.count(include) != 3
        or 'include /etc/privetek-ingress/timeweb.inc;' not in proxy
    ):
        raise ValueError('Unexpected upstream')
    signal = (ROOT / 'signal.inc').read_text()
    headers = (ROOT / 'headers.inc').read_text()
    output.mkdir(mode=0o700, exist_ok=False)
    (output / 'upstream.inc').write_text(proxy.replace(old, headers))
    for phase in ('mirror', 'private'):
        subreq = signal if phase == 'mirror' else signal.replace('X-Mode M;', 'X-Mode P;')
        # Separate files. No symlink, nginx reload, key generation or deployment.
        (output / (phase + '.site')).write_text(
            host.replace('    location / {\n', subreq + '    location / {\n', 1)
        )


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for arg in ('site', 'upstream', 'output'):
        parser.add_argument(arg, type=Path)
    prepare(**vars(parser.parse_args()))
