import os
from pathlib import Path
import shutil
import subprocess
import pytest


def test_report_ui_truthful_states_and_summary():
    node=os.getenv('SUBSCRIPTIONS_TEST_NODE') or shutil.which('node')
    if not node:pytest.skip('Node.js is needed for UI checks')
    run=subprocess.run([node,str(Path(__file__).parent/'js/report-ui.test.cjs')],capture_output=True,text=True,timeout=15)
    assert run.returncode==0,run.stdout+run.stderr


def test_search_mode_choice_does_not_start_search_or_lose_inputs():
    node=os.getenv('SUBSCRIPTIONS_TEST_NODE') or shutil.which('node')
    if not node:pytest.skip('Node.js is needed for UI checks')
    run=subprocess.run([node,str(Path(__file__).parent/'js/search-modes.test.cjs')],capture_output=True,text=True,timeout=15)
    assert run.returncode==0,run.stdout+run.stderr
