"""Next steps stay conditional, offline, and separate from source evidence."""
from copy import deepcopy
import json

import pytest

import analysis_layer
import finding_advice
import identity_resolution


def report(kind='breach', source='HIBP', status='found', classes=None, global_scope=False):
    data = {'checks': [dict(source=source, kind=kind, status=status,
                           profile_url='https://github.com/example' if kind == 'username' else None)],
            'email_breach': [dict(source=source, name='Synthetic', date='2025-01-01',
                                  data_classes=classes or [])] if kind == 'breach' else []}
    if global_scope:
        data['email_breach'][0]['classes_scope'] = 'all_matching_breaches'
    data['identity_resolution'] = identity_resolution.build(
        data, 'owner@example.com', '+12025550123', 'example')
    data['identity_resolution']['analysis_basis'] = analysis_layer.analyze(data)['basis']
    return data


def text(advice):
    return ' '.join([advice['title'], advice['text'], *advice['steps']])


@pytest.mark.parametrize('kind,source,status,code', [
    ('username', 'GitHub', 'found', 'profile_ownership'),
    ('avatar', 'Gravatar', 'found', 'avatar_visibility'),
    ('email', 'Spotify', 'possible', 'registration_review'),
    ('phone', 'Amazon', 'possible', 'registration_review'),
    ('breach', 'HIBP', 'found', 'breach_review'),
])
def test_next_steps_are_attached_to_findings_without_mutating_evidence(kind, source, status, code):
    snapshot = report(kind, source, status)['identity_resolution']
    before = deepcopy(snapshot)
    decorated = finding_advice.decorate(snapshot)
    assert snapshot == before
    assert decorated['identifiers'] == before['identifiers']
    assert decorated['analysis_basis'] == before['analysis_basis']
    for finding, original in zip(decorated['findings'], before['findings']):
        assert finding['next_steps']['code'] == code
        assert {k: v for k, v in finding.items() if k != 'next_steps'} == original
        assert finding['next_steps']['steps']


def test_current_mine_and_not_mine_decisions_control_advice_without_upgrading_evidence():
    raw = report('username', 'GitHub')['identity_resolution']
    node = raw['findings'][0]['id']
    mine = identity_resolution.decide(raw, node, 'mine')
    own_advice = finding_advice.decorate(mine)['findings'][0]['next_steps']
    assert own_advice['code'] == 'profile_visibility'
    assert 'Вы отметили' in own_advice['text']
    excluded = identity_resolution.decide(mine, node, 'not_mine')
    card = finding_advice.decorate(excluded)['findings'][0]
    assert card['next_steps']['code'] == 'excluded' and card['next_steps']['steps'] == []
    assert card['evidence'] == raw['findings'][0]['evidence']
    restored = identity_resolution.decide(excluded, node, 'unreviewed')
    assert finding_advice.decorate(restored)['findings'][0]['next_steps']['code'] == 'profile_ownership'


def test_record_specific_password_category_gets_conditional_password_step():
    raw = report(classes=['Passwords'])
    item = analysis_layer.analyze(raw)['items'][0]
    advice = finding_advice.for_analysis_item(item)
    assert advice['code'] == 'breach_password'
    assert 'Если это ваш аккаунт и пароль не менялся' in text(advice)
    assert 'действующего пароля не проверялись' in advice['text']
    decorated = finding_advice.decorate(raw['identity_resolution'])['findings'][0]['next_steps']
    assert {key: value for key, value in decorated.items() if key != 'actions'} == advice
    assert [action['label'] for action in decorated['actions']] == advice['steps']


@pytest.mark.parametrize('changes', [
    {'evidence': 'indirect_signal'}, {'record_password_category': False},
    {'classes_scope': 'provider_global'}, {'classes_scope': 'mixed'},
    {'classes_scope': 'unknown'}, {'classes': []}, {'record_count': 0},
    {'record_count': True},
])
def test_insufficient_password_evidence_never_recommends_replacement(changes):
    item = analysis_layer.analyze(report(classes=['Passwords']))['items'][0]
    item.update(changes)
    advice = finding_advice.for_analysis_item(item)
    assert advice['code'] != 'breach_password'
    assert 'замените' not in text(advice).lower()


def test_provider_global_password_category_is_not_assigned_to_a_specific_breach():
    raw = report('breach', 'LeakCheck', classes=['password'], global_scope=True)
    advice = finding_advice.decorate(raw['identity_resolution'])['findings'][0]['next_steps']
    assert advice['code'] == 'breach_global'
    assert 'нельзя приписать каждой утечке' in advice['text']
    assert 'замените' not in text(advice).lower()


@pytest.mark.parametrize('ownership', ['unreviewed', 'mine'])
def test_conflicting_observations_override_password_recommendation(ownership):
    raw = report(classes=['Passwords'])
    raw['checks'].append(dict(raw['checks'][0], status='not_found'))
    raw['identity_resolution']['analysis_basis'] = analysis_layer.analyze(
        {k: v for k, v in raw.items() if k != 'identity_resolution'})['basis']
    raw['identity_resolution']['findings'][0]['decision'] = ownership
    advice = finding_advice.decorate(raw['identity_resolution'])['findings'][0]['next_steps']
    assert advice['code'] == 'conflict' and 'замените' not in text(advice).lower()


def test_not_mine_excludes_password_actions_even_when_record_category_is_known():
    raw = report(classes=['Passwords'])['identity_resolution']
    raw['findings'][0]['decision'] = 'not_mine'
    advice = finding_advice.decorate(raw)['findings'][0]['next_steps']
    assert advice['code'] == 'excluded' and advice['steps'] == []
    assert 'замените' not in text(advice).lower()


def test_legacy_snapshot_without_analysis_basis_has_conservative_advice():
    raw = report(classes=['Passwords'])['identity_resolution']
    del raw['analysis_basis']
    raw['findings'][0]['observations'][0]['reason'] = 'Passwords exposed! Replace now <script>'
    advice = finding_advice.decorate(raw)['findings'][0]['next_steps']
    assert advice['code'] == 'breach_review'
    assert 'замените' not in text(advice).lower() and '<script>' not in text(advice)
    assert 'Passwords exposed' not in text(advice)


def test_legacy_conflicting_observations_do_not_infer_a_registration():
    raw = report('email', 'Spotify', 'possible')['identity_resolution']
    del raw['analysis_basis']
    raw['findings'][0]['observations'] += [{'status': 'found'}, {'status': 'not_found'}]
    assert finding_advice.decorate(raw)['findings'][0]['next_steps']['code'] == 'conflict'


def test_multiple_username_node_uses_current_decision_and_matching_saved_basis():
    raw = report('username', 'GitHub')
    raw['identity_resolution'] = identity_resolution.build(
        raw, 'owner@example.com', '+12025550123', 'example', ['alternate'])
    raw['identity_resolution']['analysis_basis'] = analysis_layer.analyze(raw)['basis']
    node = raw['identity_resolution']['findings'][0]
    assert node['id'] != raw['identity_resolution']['analysis_basis']['groups'][0]['link_id']
    node['decision'] = 'not_mine'
    assert finding_advice.decorate(raw['identity_resolution'])['findings'][0]['next_steps']['code'] == 'excluded'


@pytest.mark.parametrize('basis', [{}, {'version': 1}, {'version': 1, 'groups': None},
                                  {'version': 1, 'groups': [{'category': 'breach'}]}])
def test_incomplete_saved_basis_falls_back_without_breaking_card(basis):
    raw = report('email', 'Spotify', 'possible')['identity_resolution']
    raw['analysis_basis'] = basis
    assert finding_advice.decorate(raw)['findings'][0]['next_steps']['code'] == 'registration_review'


def test_copy_has_no_provider_text_search_input_network_or_recovery_action(monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, 'urlopen', lambda *a, **k: pytest.fail('Network forbidden'))
    raw = report('phone', 'Amazon', 'possible')['identity_resolution']
    raw['findings'][0]['title'] = '<img src=x> private@example.com +12025550123'
    raw['findings'][0]['observations'][0]['reason'] = 'Reset this account now'
    advice = finding_advice.decorate(raw)['findings'][0]['next_steps']
    payload = json.dumps(advice, ensure_ascii=False)
    for forbidden in ['<img', 'private@example.com', '+12025550123', 'Reset', 'http']:
        assert forbidden not in payload
    assert 'восстановлен' not in text(advice).lower()
    assert all(isinstance(s, str) for s in advice['steps'])


@pytest.mark.parametrize('value', [None, [], {}, {'findings': None}])
def test_absent_findings_are_left_readable(value):
    assert finding_advice.decorate(value) == value


def test_aggregate_ownership_conflict_has_only_mark_reconciliation_steps():
    item = analysis_layer.analyze(report(classes=['Passwords']))['items'][0]
    item['ownership_conflict'] = True
    advice = finding_advice.for_analysis_item(item)
    assert advice['code'] == 'ownership_conflict'
    assert 'Общий владелец автоматически не выбран' in advice['text']
    assert 'замените' not in text(advice).lower() and 'публичности' not in text(advice).lower()


def test_per_node_clear_choice_is_preserved_when_shared_profile_marks_disagree():
    raw = {'checks': [dict(source='GitHub', kind='username', status='found',
                           query_username=name, profile_url='https://github.com/example')
                      for name in ['example', 'alternate']]}
    snapshot = identity_resolution.build(raw, 'owner@example.com', username='example',
                                          additional_usernames=['alternate'])
    raw['identity_resolution'] = snapshot
    snapshot['analysis_basis'] = analysis_layer.analyze(raw)['basis']
    snapshot['findings'][0]['decision'] = 'not_mine'
    snapshot['findings'][1]['decision'] = 'mine'
    aggregate = analysis_layer.analyze(raw)['items'][0]
    assert aggregate['ownership_conflict']
    decorated = finding_advice.decorate(snapshot)
    assert [item['next_steps']['code'] for item in decorated['findings']] == ['excluded', 'profile_visibility']
    # The aggregate conflict is a computed explanation, not a mutation of facts.
    assert 'ownership_conflict' not in snapshot['findings'][0]


def test_per_node_unreviewed_can_explain_disagreement_without_selecting_owner():
    raw = {'checks': [dict(source='GitHub', kind='username', status='found',
                           query_username=name, profile_url='https://github.com/example')
                      for name in ['example', 'alternate']]}
    snapshot = identity_resolution.build(raw, 'owner@example.com', username='example',
                                          additional_usernames=['alternate'])
    raw['identity_resolution'] = snapshot
    snapshot['analysis_basis'] = analysis_layer.analyze(raw)['basis']
    snapshot['findings'][0]['decision'] = 'not_mine'
    decorated = finding_advice.decorate(snapshot)
    assert [item['next_steps']['code'] for item in decorated['findings']] == ['excluded', 'ownership_conflict']
    assert decorated['findings'][1]['decision'] == 'unreviewed'
