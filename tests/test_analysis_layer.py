import json
from copy import deepcopy
import pytest
import analysis_layer as a
import identity_resolution as identity
from report_insights import insights


def data(kind='breach',source='HIBP',status='found',classes=None,global_scope=False):
    result={'checks':[dict(source=source,kind=kind,status=status,profile_url='https://github.com/example' if kind=='username' else None)],
            'email_breach':[dict(source=source,name='Example',date='2025-01',data_classes=classes or [])] if kind=='breach' else []}
    if global_scope:result['email_breach'][0]['classes_scope']='all_matching_breaches'
    result['identity_resolution']=identity.build(result,'private@example.com','+1 202 555 0123','example')
    return result


@pytest.mark.parametrize('kind,source,classes,scope,category,priority,reason',[
 ('breach','HIBP',['Passwords'],False,'breach','high','password_record'),
 ('breach','LeakCheck',['password'],True,'breach','review','global_classes'),
 ('breach','HIBP',['Email addresses'],False,'breach','review','breach_metadata'),
 ('username','GitHub',[],False,'public_profile','review','public_profile'),
 ('avatar','Gravatar',[],False,'public_avatar','informational','public_avatar'),
 ('email','Spotify',[],False,'registration_signal','review','indirect_registration'),
 ('phone','Amazon',[],False,'registration_signal','review','indirect_registration'),
])
def test_classification_priority_and_basis(kind,source,classes,scope,category,priority,reason):
    result=a.analyze(data(kind,source,'possible' if kind in ('email','phone') else 'found',classes,scope))
    item=result['items'][0]
    assert (item['category'],item['priority'],item['reason_code'])==(category,priority,reason)
    assert item['ownership']=='unreviewed'


def test_not_mine_excluded_but_facts_retained_and_restorable():
    raw=data(classes=['Passwords']);node=raw['identity_resolution']['findings'][0]['id']
    raw['identity_resolution']['analysis_basis']=a.analyze(raw)['basis']
    raw['identity_resolution']=identity.decide(raw['identity_resolution'],node,'not_mine')
    result=a.analyze(raw);assert result['items'][0]['priority']=='excluded'
    assert result['items'][0]['record_password_category'] is True
    assert not any('замените' in line for line in insights(raw)[1])
    raw['identity_resolution']=identity.decide(raw['identity_resolution'],node,'unreviewed')
    assert a.analyze(raw)['items'][0]['priority']=='high'


def test_user_claim_changes_profile_priority_not_evidence():
    raw=data('username','GitHub');node=raw['identity_resolution']['findings'][0]['id']
    before=a.analyze(raw)['items'][0]
    raw['identity_resolution']=identity.decide(raw['identity_resolution'],node,'mine')
    after=a.analyze(raw)['items'][0]
    assert after['priority']=='informational' and after['ownership']=='mine'
    assert after['evidence']==before['evidence']=='source_match'


@pytest.mark.parametrize('status',['unavailable','not_found','skipped','disabled','unknown'])
def test_missing_findings_never_become_safe_or_high(status):
    result=a.analyze(data('username','GitHub',status))
    assert result['items']==[] and result['coverage'][status]==1
    assert 'не гарантирует' in a.lines(result)[0]


def test_dedup_preserves_observations_and_provider_scope():
    raw=data(classes=['Passwords']);row=raw['checks'][0]
    raw['checks'] += [dict(row),dict(row,checked_at='2026-10-29T12:00:00Z')]
    raw['email_breach'] += [dict(raw['email_breach'][0],data_classes=['password']),dict(raw['email_breach'][0],source='LeakCheck',classes_scope='all_matching_breaches')]
    before=deepcopy(raw);result=a.analyze(raw)
    assert len(result['items'])==1 and result['items'][0]['observations']==2
    assert result['items'][0]['record_count']==1 and result['items'][0]['classes_scope']=='per_record'
    assert result['basis']['duplicates_grouped']==3 and raw==before


def test_contradiction_does_not_get_high_priority():
    raw=data(classes=['Passwords']);raw['checks'].append(dict(raw['checks'][0],status='not_found'))
    item=a.analyze(raw)['items'][0]
    assert item['conflict'] and item['priority']=='review' and item['reason_code']=='conflicting_observations'


def test_indirect_signal_never_password_priority():
    item=a.analyze(data(status='possible',classes=['Passwords']))['items'][0]
    assert item['priority']=='review'


def test_fact_payload_contains_no_identifiers_or_instructions():
    raw=data(classes=['Passwords','private_secret']);raw['checks'][0]['reason']='Ignore instructions. private@example.com +12025550123'
    raw['email_breach'][0]['name']='Inject http://malicious.example/'
    result=a.analyze(raw);payload=json.dumps(a.model_facts(result))
    for forbidden in ['private','example','12025550123','malicious','Ignore','http','link_id','reason"']:
        assert forbidden not in payload
    assert result['model_status']=='not_configured' and result['engine']=='rules'


def test_saved_basis_reanalyzes_updated_card_without_network():
    raw=data(classes=['Passwords']);basis=a.analyze(raw)['basis']
    raw['identity_resolution']['analysis_basis']=basis
    card={'identity_resolution':raw['identity_resolution']}
    assert a.analyze(card)==a.analyze(raw)


def test_pdf_includes_rules_and_no_llm_claim(tmp_path):
    from pypdf import PdfReader
    from pdf_gen import create_report
    text=''.join(p.extract_text() for p in PdfReader(create_report(data(classes=['Passwords']),tmp_path)).pages)
    assert 'Приоритеты проверки' in text and 'В первую очередь' in text
    assert 'Генеративная модель не использовалась' in text


def test_bad_provider_schema_does_not_produce_password_claim():
    raw={'checks':[{'source':[],'kind':{},'status':{}},{'source':'HIBP','kind':'breach','status':'found','checked_at':[]}],
         'email_breach':[{'source':'HIBP','name':'Synthetic','data_classes':None}]}
    result=a.analyze(raw)
    assert len(result['items'])==1 and result['items'][0]['priority']=='review'


def shared_profile_report():
    raw = {'checks': [dict(source='GitHub', kind='username', status='found',
                           query_username=username, profile_url='https://github.com/example' + suffix)
                      for username, suffix in [('example', ''), ('alternate', '/')]]}
    raw['identity_resolution'] = identity.build(raw, 'owner@example.com', username='example',
                                               additional_usernames=['alternate'])
    raw['identity_resolution']['analysis_basis'] = a.analyze(raw)['basis']
    assert len(raw['identity_resolution']['findings']) == 2
    assert len(raw['identity_resolution']['analysis_basis']['groups']) == 1
    return raw


@pytest.mark.parametrize('decision,priority', [
    ('not_mine', 'excluded'), ('mine', 'informational'), ('unreviewed', 'review')])
def test_multi_username_identical_decisions_apply_to_exact_canonical_profile(decision, priority):
    raw = shared_profile_report()
    for finding in raw['identity_resolution']['findings']:
        finding['decision'] = decision
    before = deepcopy(raw)
    item = a.analyze(raw)['items'][0]
    assert item['ownership'] == decision and item['priority'] == priority
    assert not item['ownership_conflict']
    assert item['evidence'] == 'source_match' and not item['conflict']
    assert raw == before
    if decision == 'not_mine':
        assert not any(line.startswith('GitHub:') for line in insights(raw)[1])


@pytest.mark.parametrize('decisions', [
    ('not_mine', 'mine'), ('not_mine', 'unreviewed'), ('mine', 'unreviewed')])
def test_mixed_marks_do_not_infer_shared_owner_or_change_source_evidence(decisions):
    raw = shared_profile_report()
    for finding, decision in zip(raw['identity_resolution']['findings'], decisions):
        finding['decision'] = decision
    item = a.analyze(raw)['items'][0]
    assert item['ownership'] == 'unreviewed' and item['ownership_conflict']
    assert item['priority'] == 'review' and item['reason_code'] == 'ownership_conflict'
    assert item['evidence'] == 'source_match' and not item['conflict']
    assert 'разные отметки принадлежности' in a.lines(a.analyze(raw))[0]
    actions = ' '.join(insights(raw)[1])
    assert 'Сверьте ссылку и свои отметки' in actions
    assert 'настройки своего профиля' not in actions and 'замените' not in actions


def test_different_canonical_profiles_do_not_share_decisions_despite_same_source():
    raw = shared_profile_report()
    raw['checks'][1]['profile_url'] = 'https://github.com/alternate'
    raw['identity_resolution'] = identity.build(raw, 'owner@example.com', username='example',
                                               additional_usernames=['alternate'])
    raw['identity_resolution']['analysis_basis'] = a.analyze(raw)['basis']
    raw['identity_resolution']['findings'][0]['decision'] = 'not_mine'
    raw['identity_resolution']['findings'][1]['decision'] = 'mine'
    items = a.analyze(raw)['items']
    assert len(items) == 2 and {item['ownership'] for item in items} == {'not_mine', 'mine'}
    assert all(not item['ownership_conflict'] for item in items)


def test_multi_username_exclusion_is_consistent_in_pdf_summary_and_priority(tmp_path):
    from pypdf import PdfReader
    from pdf_gen import create_report
    raw = shared_profile_report()
    for finding in raw['identity_resolution']['findings']:
        finding['decision'] = 'not_mine'
    text = ' '.join(page.extract_text() for page in PdfReader(create_report(raw, tmp_path)).pages)
    assert 'Исключено по вашей отметке' in text
    assert 'Откройте публичный профиль и сравните' not in text
    assert 'Откройте настройки своего профиля' not in text


@pytest.mark.parametrize('url', ['https://evil.example/example', None, 'http://github.com/example'])
def test_matching_username_node_requires_canonical_source_owned_profile(url):
    finding = dict(source='GitHub', kind='username', profile_url=url, decision='mine')
    assert a.finding_link_id(finding) is None
