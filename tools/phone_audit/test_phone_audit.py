"""Exercise the phone audit artifacts without making external requests."""

import httpx
import pytest
from pypdf import PdfReader

from phone_audit import run_audit


@pytest.mark.parametrize(('scenario', 'reply', 'status', 'caption', 'outcome'), [
    ('linked', httpx.Response(200, text='<form name="signIn" method="post" action="/ap/signin">'
                                        '<input id="ap_email" name="email" type="hidden"></form>'
                                        '<form name="signIn" method="post" action="/ap/signin">'
                                        '<input id="ap_email" name="email" type="hidden">'
                                        '<label for="ap_password">Password</label>'
                                        '<input id="ap_password" name="password" type="password" '
                                        'autocomplete="current-password">'
                                        '<span class="a-spacing-top-medium">'
                                        '<input id="signInSubmit" type="submit"></span></form>'),
     'possible', 'Возможная регистрация', 'Совпало с ожиданием'),
    ('linked', httpx.Response(302, headers={'Location': '/ax/aaut/verify/ap/challenge?token=private'}),
     'unavailable', 'Проверка недоступна', 'Проверка недоступна'),
    ('unlinked', httpx.Response(200, text="<h1>Looks like you're new to Amazon</h1>"
                                         '<button>Proceed to create an account</button>'),
     'not_found', 'Находок в источнике нет', 'Совпало с ожиданием'),
    ('unspecified', httpx.Response(200, text="<h1>Looks like you're new to Amazon</h1>"
                                              '<button>Proceed to create an account</button>'),
     'not_found', 'Находок в источнике нет', 'Ожидание не задано'),
])
def test_phone_audit_artifacts(tmp_path, capsys, scenario, reply, status, caption, outcome):
    phone = '+12025550123'
    revision = None if scenario == 'unspecified' else 'a' * 40
    requests = []

    def respond(request):
        assert request.url.host == 'www.amazon.com'
        requests.append(request.method)
        if request.method == 'GET':
            return httpx.Response(200, text='<form method="post" action="/ax/claim"><input name="email"></form>')
        assert b'%2B12025550123' in request.content
        return reply

    summary_path, consistent, results = run_audit(phone, scenario, tmp_path, revision,
                                                   transport=httpx.MockTransport(respond))
    assert requests == ['GET', 'POST']
    assert consistent
    summary = summary_path.read_text(encoding='utf-8')
    log = (summary_path.parent / 'audit.log').read_text(encoding='utf-8')
    assert ('Коммит: не указан' if revision is None else f'`{revision}`') in summary
    assert f'`{scenario}`' in summary
    assert 'подставные ответы' in summary
    assert '| Instagram | — | disabled |' in summary
    assert f'| {status} |' in summary and f'| {caption} | {outcome} |' in summary
    pdf_path, = summary_path.parent.glob('report_*.pdf')
    pdf_text = '\n'.join(page.extract_text() for page in PdfReader(pdf_path).pages)
    assert 'GET https://www.amazon.com/ap/signin' in log
    assert 'POST https://www.amazon.com/ax/claim' in log
    assert 'Сверка с PDF' in log
    assert capsys.readouterr().out == log
    assert f'Amazon: {caption} ({status})' in results
    assert phone[1:] not in log + summary + pdf_text
    assert 'token=private' not in log + summary
