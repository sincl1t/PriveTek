"""One source-check result belongs to exactly one summary category everywhere."""
from copy import deepcopy

import pytest
from pypdf import PdfReader

from identity_resolution import build, coverage
from pdf_gen import create_report
from report_insights import insights
from report_overview import LABELS, STATUSES, from_checks, summarize


def rows():
    return [dict(source='Spotify', kind='email', status=status, reason=status)
            for status in ['found', 'possible', 'not_found', 'unavailable', 'unknown', 'skipped', 'disabled']]


def test_possible_and_unknown_are_mutually_exclusive_after_exact_dedup():
    checks = rows()
    checks += [dict(checks[1]), dict(checks[4])]
    before = deepcopy(checks)
    expected = dict.fromkeys(STATUSES, 1) | dict(total=7, omitted=0)
    assert from_checks(checks) == expected
    assert sum(expected[key] for key in STATUSES) == expected['total']
    assert checks == before
    assert summarize({'coverage': coverage(checks)}) == expected


@pytest.mark.parametrize('value', [None, {}, 'checks', [None]])
def test_missing_or_invalid_checks_do_not_become_zero_results(value):
    assert from_checks(value) is None


def test_complete_counts_are_saved_before_detail_limit_and_legacy_counts_remain():
    checks = [dict(source='Spotify', kind='email', status=STATUSES[index % 7], reason=str(index))
              for index in range(107)]
    stored = coverage(checks)
    assert len(stored['entries']) == 100 and stored['omitted'] == 7
    assert set(stored['counts']) == {'completed', 'inconclusive', 'unavailable', 'skipped', 'disabled'}
    assert stored['check_summary'] == from_checks(checks)
    assert summarize({'coverage': stored}) == from_checks(checks)
    assert stored['check_summary']['total'] == 107
    assert stored['check_summary']['omitted'] == 0


def test_legacy_truncated_snapshot_remains_partial_without_guessed_categories():
    stored = coverage([dict(source='Spotify', kind='email', status='possible', reason=str(i)) for i in range(104)])
    stored.pop('check_summary')
    result = summarize({'coverage': stored})
    assert result['possible'] == 100
    assert result['uncertain'] == result['not_found'] == 0
    assert result['total'] == 104 and result['omitted'] == 4
    assert sum(result[key] for key in STATUSES) == 100


@pytest.mark.parametrize('change', [
    {'total': True}, {'found': '1'}, {'possible': -1}, {'total': 999999},
    {'total': 8}, {'omitted': 1}, {'found': 2, 'possible': 0},
])
def test_invalid_or_incompatible_full_counts_fall_back_to_recorded_entries(change):
    stored = coverage(rows())
    expected = from_checks(rows())
    stored['check_summary'].update(change)
    assert summarize({'coverage': stored}) == expected


def test_future_status_is_uncertain_never_not_found():
    checks = [dict(status='future_status'), dict(status=['invalid'])]
    result = from_checks(checks)
    assert result['uncertain'] == result['total'] == 2
    assert result['not_found'] == result['possible'] == 0
    assert summarize({'coverage': coverage(checks)}) == result


def test_new_pdf_and_text_insights_use_same_seven_labels_and_numbers(tmp_path):
    data = dict(checks=rows(), demo=True)
    first_page = PdfReader(create_report(data, tmp_path)).pages[0].extract_text()
    summary = ' '.join(insights(data)[0])
    for label in LABELS.values():
        assert f'{label}: 1.' in first_page
        assert f'{label}: 1.' in summary
    assert 'Неопределённые ответы: 2.' not in first_page
    assert 'Без точного ответа:' not in first_page
    assert 'Подробности и источники' in first_page


def test_identity_pdf_shares_counts_from_saved_snapshot_including_legacy_partial(tmp_path):
    snapshot = build(dict(checks=rows()), email='test@example.invalid')
    data = dict(identity_only=True, identity_resolution=snapshot)
    summary = ' '.join(insights(data)[0])
    first_page = PdfReader(create_report(data, tmp_path)).pages[0].extract_text()
    for label in LABELS.values():
        assert f'{label}: 1.' in first_page
        assert f'{label}: 1.' in summary
    assert 'Проверок в отчёте: 0' not in first_page
    snapshot['coverage'].pop('check_summary')
    snapshot['coverage']['omitted'] = 3
    first_page = PdfReader(create_report(data, tmp_path)).pages[0].extract_text()
    assert 'Сводка по 7 сохранённым проверкам из 10.' in first_page


def test_pdf_recommendations_do_not_infer_a_password_from_provider_global_classes(tmp_path):
    data = dict(checks=[dict(source='LeakCheck', kind='breach', status='found')],
                email_breach=[dict(source='LeakCheck', name='Synthetic breach', date='2024-01-01',
                                   data_classes=['Passwords'], classes_scope='provider_global')])
    text = ' '.join(' '.join(page.extract_text() for page in PdfReader(create_report(data, tmp_path)).pages).split())
    assert 'Уточните состав совпадений' in text
    assert 'Утечка пароля по этой карточке не утверждается.' in text
    assert not any('замените' in line.lower() for line in insights(data)[1])
    assert 'замените' not in text.lower()


def test_password_action_requires_record_specific_category_and_stays_conditional(tmp_path):
    data = dict(checks=[dict(source='HIBP', kind='breach', status='found')],
                email_breach=[dict(source='HIBP', name='Synthetic breach', date='2024-01-01',
                                   data_classes=['Passwords'])])
    actions = ' '.join(insights(data)[1])
    assert 'Если это ваш аккаунт и пароль не менялся после утечки, замените его' in actions
    text = ' '.join(' '.join(page.extract_text() for page in PdfReader(create_report(data, tmp_path)).pages).split())
    assert 'Значение и актуальность действующего пароля не проверялись.' in text


def test_identity_pdf_shows_ownership_advice_and_respects_not_mine(tmp_path):
    data = dict(checks=[dict(source='GitHub', kind='username', status='found',
                            profile_url='https://github.com/example')])
    snapshot = build(data, username='example')
    text = ' '.join(page.extract_text() for page in PdfReader(create_report(
        dict(identity_only=True, identity_resolution=snapshot), tmp_path)).pages)
    assert 'Сверьте профиль со своим' in text
    assert 'Отметьте «Моё», «Не моё»' in text
    snapshot['findings'][0]['decision'] = 'not_mine'
    text = ' '.join(page.extract_text() for page in PdfReader(create_report(
        dict(identity_only=True, identity_resolution=snapshot), tmp_path)).pages)
    assert 'Исключено по вашей отметке' in text
    assert 'Персональные действия по ней не предлагаются.' in text
    assert 'Откройте публичный профиль' not in text

