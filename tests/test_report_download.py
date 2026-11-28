"""The browser download safety checks must execute in the regular pytest/CI run."""
import os
from pathlib import Path
import shutil
import subprocess
import pytest


def test_report_download_safety():
    node = os.getenv('SUBSCRIPTIONS_TEST_NODE') or shutil.which('node')
    if not node:
        pytest.skip('Node.js needed for PDF download safety checks')
    result = subprocess.run(
        [node, '--test', str(Path(__file__).parent / 'js' / 'report-download.test.cjs')],
        capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
