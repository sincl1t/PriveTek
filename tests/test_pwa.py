import json
from fastapi.testclient import TestClient
import server


def test_pwa_public_resources_have_correct_scope_types_and_no_store():
    client = TestClient(server.app)
    response = client.get('/account/manifest.webmanifest')
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('application/manifest+json')
    manifest = response.json()
    assert manifest['start_url'] == '/account'
    assert manifest['scope'] == '/account'
    assert manifest['display'] == 'standalone'
    for icon in manifest['icons']:
        image = client.get(icon['src'])
        assert image.status_code == 200
        assert image.content.startswith(b'\x89PNG')
    worker = client.get('/account/sw.js')
    assert worker.headers['service-worker-allowed'] == '/account'
    assert worker.headers['cache-control'] == 'no-store'
    offline = client.get('/account/offline')
    assert offline.status_code == 200
    assert 'Нет соединения' in offline.text
    assert '<form' not in offline.text
    assert client.get('/account/assets/pwa.js').status_code == 200
    assert client.get('/account/assets/sw.js').status_code == 404
