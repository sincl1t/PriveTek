from pathlib import Path
from html.parser import HTMLParser
from test_accounts import client


class Page(HTMLParser):
    def __init__(self):
        super().__init__();self.nodes=[]
    def handle_starttag(self,tag,attrs):
        self.nodes.append((tag,dict(attrs)))


def test_overview_navigation_and_public_presentation_assets():
    c=client()
    for name,mime in [('account-home.js','application/javascript'),('landing-presentation.js','application/javascript'),('landing.css','text/css'),('workspace.css','text/css')]:
        response=c.get('/account/assets/'+name)
        assert response.status_code==200 and mime in response.headers['Content-Type']
        assert response.headers['Cache-Control']=='no-store'
    parser=Page();parser.feed((Path(__file__).parents[1]/'account_ui/index.html').read_text())
    ids=[attrs['id'] for _,attrs in parser.nodes if 'id' in attrs]
    assert len(ids)==len(set(ids))
    tabs=[attrs for _,attrs in parser.nodes if attrs.get('role')=='tab']
    assert tabs[0]['data-account-tab']=='home'
    assert [attrs['data-account-tab'] for attrs in tabs if attrs['aria-selected']=='true']==['home']
    for tab in tabs:
        assert any(attrs.get('id')==tab['aria-controls'] and attrs.get('role')=='tabpanel' for _,attrs in parser.nodes)
