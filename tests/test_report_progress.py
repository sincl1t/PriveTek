"""Progress renderer is available before either chat or history uses it."""
from pathlib import Path
from bs4 import BeautifulSoup
from test_accounts import settings,client  # noqa: F401


def test_shared_progress_script_is_loaded_before_consumers_and_served(settings):
    root=Path(__file__).resolve().parents[1]
    html=BeautifulSoup((root/'account_ui/index.html').read_text(),'html.parser')
    scripts=[script.get('src') for script in html.find_all('script',src=True)]
    helper='/account/assets/report-ui.js'
    assert helper in scripts
    assert scripts.index(helper)<scripts.index('/account/assets/account.js')
    assert scripts.index(helper)<scripts.index('/account/assets/report-chat.js')
    response=client().get(helper)
    assert response.status_code==200
    assert response.headers['content-type'].startswith('application/javascript')
    assert 'buildReportProgress' in response.text
