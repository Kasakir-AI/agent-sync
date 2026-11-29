"""The system marks in tests/conftest.py: a test runs on the systems its mark names, and a mark needs its reason."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

from tests.conftest import SYSTEMS, THIS_SYSTEM


def run_pytest(tmp_path: Path, test: str) -> subprocess.CompletedProcess:
    shutil.copy(Path(__file__).with_name("conftest.py"), tmp_path / "conftest.py")
    (tmp_path / "test_sample.py").write_text("import pytest\n\n\n" + test, encoding="utf-8")
    repo = str(Path(__file__).resolve().parents[1])         # the copied conftest imports agent_sync from here
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", str(tmp_path)],
                          cwd=tmp_path, capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONPATH": repo})


def test_a_mark_runs_its_test_only_on_its_systems_and_says_why_elsewhere(tmp_path):
    here = next(mark for mark, systems in SYSTEMS.items() if systems == (THIS_SYSTEM,))
    elsewhere = next(mark for mark, systems in SYSTEMS.items() if THIS_SYSTEM not in systems)
    result = run_pytest(tmp_path, f'@pytest.mark.{here}("this system")\ndef test_here():\n    pass\n\n\n'
                                  f'@pytest.mark.{elsewhere}("another system")\ndef test_elsewhere():\n    pass\n')
    assert result.returncode == 0, result.stdout
    assert "1 passed, 1 skipped" in result.stdout and f"{elsewhere} only: another system" in result.stdout


def test_a_mark_without_its_reason_stops_the_run(tmp_path):
    result = run_pytest(tmp_path, "@pytest.mark.posix\ndef test_unexplained():\n    pass\n")
    assert result.returncode == 4                                   # pytest's usage error
    assert "@pytest.mark.posix needs its reason" in result.stderr + result.stdout
