"""Read-time presentation uses archived evidence without searches or account writes."""
from copy import deepcopy

from account_routes import identity_view
from identity_resolution import build, decide
from report_overview import summarize


def test_legacy_card_gets_same_counts_and_conservative_steps_without_mutation():
    snapshot = build({'checks': [
        dict(source='GitHub', kind='username', status='found', profile_url='https://github.com/control'),
        dict(source='Spotify', kind='email', status='possible'),
        dict(source='Amazon', kind='phone', status='unknown'),
    ]}, 'owner@example.com', '+12025550123', 'control')
    # This is the shape of pre-upgrade archived cards.
    snapshot['coverage'].pop('check_summary', None)
    before = deepcopy(snapshot)
    view = identity_view(snapshot)
    assert snapshot == before
    assert view['check_summary'] == summarize(snapshot)
    assert view['check_summary']['possible'] == 1
    assert view['check_summary']['uncertain'] == 1
    assert all(item['next_steps']['steps'] for item in view['findings'])
    assert all('next_steps' not in item for item in snapshot['findings'])


def test_current_ownership_changes_steps_without_changing_source_counts():
    snapshot = build({'checks': [dict(source='GitHub', kind='username', status='found',
        profile_url='https://github.com/control')]}, 'owner@example.com', username='control')
    before = identity_view(snapshot)
    marked = decide(snapshot, snapshot['findings'][0]['id'], 'not_mine')
    after = identity_view(marked)
    assert after['check_summary'] == before['check_summary']
    assert after['findings'][0]['next_steps']['steps'] == []
    assert after['findings'][0]['decision'] == 'not_mine'
    assert marked['findings'][0]['observations'] == snapshot['findings'][0]['observations']
