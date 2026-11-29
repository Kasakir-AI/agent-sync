import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def pytest_configure(config):
    config.addinivalue_line("markers", "posix_only: can't pass on Windows yet. Each Windows port pull request removes "
                            "the marks for what it ported (docs/windows-port.md).")


def pytest_runtest_setup(item):
    if sys.platform == "win32" and item.get_closest_marker("posix_only"):
        pytest.skip("not ported to Windows yet")


@pytest.fixture(autouse=True)
def home_from_home_variable(monkeypatch):
    """Tests choose the home folder by setting HOME, which Windows ignores: it finds the home folder with USERPROFILE.
    On Windows `~` follows HOME too, so those tests stay out of the real home folder."""
    if sys.platform != "win32":
        return
    expand = os.path.expanduser
    monkeypatch.setenv("HOME", expand("~"))

    def expanduser(path):
        text, home = os.fspath(path), os.environ.get("HOME")
        if home and text[:1] == "~" and text[1:2] in ("", "/", "\\"):
            return home + text[1:]
        return expand(path)

    monkeypatch.setattr(os.path, "expanduser", expanduser)


@pytest.fixture(autouse=True)
def disable_live_notifications(monkeypatch):
    from agent_sync import notify

    monkeypatch.setattr(notify, "find_command", lambda _name: None)


@pytest.fixture(autouse=True)
def offline_package_managers(monkeypatch):
    """No test reaches npm, npx, pipx, uv, Homebrew or PyPI; a test that needs their answers fakes them itself."""
    import subprocess
    import urllib.request

    blocked = {"npm", "npx", "brew", "pipx", "uv"}
    run = subprocess.run
    popen = subprocess.Popen

    def executable(args):
        if isinstance(args, list | tuple):
            args = args[0] if args else ""
        name, suffix = os.path.splitext(Path(str(args)).name)
        return name.lower() if suffix.lower() in (".bat", ".cmd", ".exe") else name + suffix

    def no_live_dialogs(args, *rest, **kwargs):
        for candidate in (args, kwargs.get("executable")):
            if executable(candidate) in {"osascript", "zenity", "plannotator"}:
                pytest.fail(f"test tried to launch {executable(candidate)}")
        return popen(args, *rest, **kwargs)

    def offline_run(args, *rest, **kwargs):
        if executable(args) in blocked:
            return subprocess.CompletedProcess(args, 1, "", "offline in tests")
        return run(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", no_live_dialogs)
    monkeypatch.setattr(subprocess, "run", offline_run)

    def offline_url(url, *rest, **kwargs):
        raise OSError(f"offline in tests: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", offline_url)
