"""Loopback-only test of the prepared Nginx snippets with synthetic data."""

import argparse
import contextlib
import http.server
from pathlib import Path
import secrets
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import os

import httpx
from cryptography.fernet import Fernet
from deploy.timeweb.signer import Signer
from edge_proof import verify

ROOT = Path(__file__).parent


def check(nginx):
    secret = secrets.token_hex(32)
    source = Fernet.generate_key()
    signing = secrets.token_bytes(32)
    verifier = bytes.fromhex(Signer(source, signing).metadata()[0])
    seen = []

    class Target(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            h = self.headers
            content = self.rfile.read(int(h['Content-Length']))
            old = h.get('X-Forwarded-For')
            peer = old or '192.0.2.100'
            pair = verify(
                {'client': (peer, 0)}, [h['X-PriveTek-Quota'].encode()], verifier, int(time.time())
            )
            assert h.get_all('X-PriveTek-Ingress') == [secret]
            assert h['Cookie'] == 'session=demo' and h['X-CSRF-Token'] == 'demo'
            assert h['Origin'] == 'https://lk.privetek.ru' and h['Sec-Fetch-Site'] == 'same-origin'
            assert h['Content-Type'] == 'application/octet-stream' and h['DNT'] == '1'
            assert '198.51.100.40' not in str(h)
            assert old == pair.legacy
            if old is None:
                assert '127.0.0.1' not in str(h)
            seen.append((pair, len(content)))
            self.send_response(200)
            self.send_header('X-PriveTek-Ingress', secret)
            self.send_header('X-PriveTek-Quota', 'private')
            self.send_header('Set-Cookie', 'session=demo; Secure')
            self.end_headers()

    with tempfile.TemporaryDirectory(
        dir='/tmp', prefix='ptq.'
    ) as temp, contextlib.ExitStack() as stack:
        root = Path(temp)
        (root / "logs").mkdir()
        for file, key in [('source', source), ('sign', signing)]:
            (root / file).write_bytes(key)
        proc = subprocess.Popen(
            [sys.executable, '-IB', str(ROOT / 'signer.py')],
            env={**os.environ, 'CREDENTIALS_DIRECTORY': temp, 'RUNTIME_DIRECTORY': temp},
        )

        def stop(p):
            if p.poll() is None:
                p.terminate()
                p.wait(timeout=5)

        stack.callback(stop, proc)
        for _ in range(100):
            if (root / 'signal.sock').exists():
                break
            time.sleep(0.025)
        assert (root / 'signal.sock').exists()
        srv = stack.enter_context(socketserver.UnixStreamServer(str(root / 'app'), Target))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        stack.callback(srv.shutdown)
        tags = set()
        for phase in ('M', 'P'):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            signal = (
                (ROOT / 'signal.inc')
                .read_text()
                .replace('/run/privetek-quota', temp)
                .replace('X-Mode M;', f'X-Mode {phase};')
            )
            headers = (ROOT / 'headers.inc').read_text()
            conf = f"""daemon off; worker_processes 1; error_log {temp}/error.log error;
pid {temp}/nginx.pid;
events {{ worker_connections 128; }}
http {{ access_log off; client_body_temp_path {temp}/body; proxy_temp_path {temp}/proxy;
server {{ listen 127.0.0.1:{port}; client_max_body_size 64k; {signal}"""
            for path, extra in [
                ('/', ''),
                ('= /account/start', 'add_header Referrer-Policy same-origin always;'),
                (
                    '= /api/account/profile/avatar',
                    'client_max_body_size 5m; proxy_request_buffering off;',
                ),
            ]:
                conf += f"""location {path} {{ {extra}
proxy_pass http://unix:{temp}/app:;
proxy_http_version 1.1; proxy_set_header Host privetek.onrender.com;
proxy_set_header Connection ""; proxy_set_header X-PriveTek-Ingress "{secret}";
proxy_hide_header X-PriveTek-Ingress;
{headers}
}}"""
            (root / 'test.conf').write_text(conf + '}}')
            server = subprocess.Popen([nginx, '-p', temp + '/', '-c', str(root / 'test.conf')])
            stack.callback(stop, server)
            with httpx.Client(
                base_url=f'http://127.0.0.1:{port}', trust_env=False, timeout=10
            ) as c:
                for _ in range(60):
                    if server.poll() is not None:
                        raise RuntimeError('nginx failed')
                    try:
                        if c.get('/_pt_quota_internal').status_code == 404:
                            break
                    except httpx.ConnectError:
                        pass
                    time.sleep(0.05)
                else:
                    raise RuntimeError('internal endpoint exposed or unavailable')
                headers = {
                    'Cookie': 'session=demo',
                    'X-CSRF-Token': 'demo',
                    'Origin': 'https://lk.privetek.ru',
                    'Sec-Fetch-Site': 'same-origin',
                    'Content-Type': 'application/octet-stream',
                    'DNT': '1',
                }
                headers.update(
                    {
                        n: '198.51.100.40'
                        for n in (
                            'X-Forwarded-For',
                            'X-Real-IP',
                            'Forwarded',
                            'True-Client-IP',
                            'X-Peer',
                            'X-Mode',
                            'X-PriveTek-Ingress',
                            'X-PriveTek-Quota',
                            'User-Agent',
                        )
                    }
                )
                for path, n in [
                    ('/api/account/auth/login', 3),
                    ('/account/start', 33),
                    ('/api/account/profile/avatar', 5242880),
                ]:
                    result = c.post(path, content=b'a' * n, headers=headers)
                    if result.status_code != 200:
                        print((root / 'error.log').read_text()[-500:].replace(secret, '[redacted]'))
                    assert result.status_code == 200, result.status_code
                    assert (
                        'x-privetek-ingress' not in result.headers
                        and 'x-privetek-quota' not in result.headers
                    )
                    assert 'set-cookie' in result.headers
                    if path == '/account/start':
                        assert result.headers['referrer-policy'] == 'same-origin'
                    pair, size = seen[-1]
                    assert size == n and pair.legacy == ('127.0.0.1' if phase == 'M' else None)
                    tags.add(pair.tag)
                    print(phase, path, n, 'ok')
                assert c.post('/account/start', content=b'a' * 65537).status_code == 413
                if phase == 'P':
                    stop(proc)
                    assert c.post('/api/account/auth/login', content=b'a').status_code >= 500
                    print('signer unavailable: rejected before upstream')
            stop(server)
        assert len(tags) == 1 and len(seen) == 6
        print('same tag across phases, no untrusted address headers, 6/6')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('nginx')
    check(parser.parse_args().nginx)
