import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# A test of what only some systems do carries the mark of those systems, with the reason:
#   @pytest.mark.posix("POSIX permission bits")      @pytest.mark.macos("the Desktop launcher")
# Every other test runs everywhere. A mark without a reason stops the run.
SYSTEMS = {
    "windows": ("win32",),
    "macos": ("darwin",),
    "linux": ("linux",),
    "posix": ("darwin", "linux"),           # macOS and Linux
}
THIS_SYSTEM = "linux" if sys.platform.startswith("linux") else sys.platform


def pytest_configure(config):
    # Tests write their files without naming an encoding, which on Windows means cp1252 and the files agent-sync
    # reads as UTF-8 would hold other bytes. UTF-8 mode makes the default UTF-8, as it is elsewhere (and from Python
    # 3.15 on Windows too). agent-sync itself names the encoding everywhere: tests/test_text_encoding.py checks.
    if sys.platform == "win32" and not sys.flags.utf8_mode:
        raise pytest.UsageError("Run the tests in UTF-8 mode on Windows: set PYTHONUTF8=1, or use python -X utf8 -m "
                                "pytest.")
    for mark, systems in SYSTEMS.items():
        config.addinivalue_line("markers", f"{mark}(reason): runs only on {' and '.join(systems)}; says why")


def pytest_collection_modifyitems(config, items):
    for item in items:
        for mark in item.iter_markers():
            if mark.name in SYSTEMS and not (mark.args and isinstance(mark.args[0], str) and mark.args[0].strip()):
                raise pytest.UsageError(f"{item.nodeid}: @pytest.mark.{mark.name} needs its reason, "
                                        f'as in @pytest.mark.{mark.name}("POSIX permission bits")')


def pytest_runtest_setup(item):
    for mark in item.iter_markers():
        if mark.name in SYSTEMS and THIS_SYSTEM not in SYSTEMS[mark.name]:
            pytest.skip(f"{mark.name} only: {mark.args[0]}")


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
def lf_test_files(monkeypatch):
    """Tests write their files with Path.write_text and expect \\n back, which Windows writes as \\r\\n. agent-sync
    names the line ending of every file it writes (tests/test_text_encoding.py), so this changes only the tests'."""
    if sys.platform != "win32":
        return
    write_text = Path.write_text

    def lf_write_text(self, data, encoding=None, errors=None, newline=None):
        return write_text(self, data, encoding, errors, "\n" if newline is None else newline)

    monkeypatch.setattr(Path, "write_text", lf_write_text)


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
            if executable(candidate) in {"osascript", "zenity", "powershell", "schtasks", "plannotator"}:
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


SKILLS_RELEASE = "1.0.0"


@pytest.fixture(autouse=True)
def settled_skills_cli(monkeypatch):
    """A run asks npm when each release of the `skills` CLI was published, to run the newest settled one. Tests get
    one old release, SKILLS_RELEASE; every other package's lookup goes on to the test's own fakes."""
    from agent_sync import mcp

    real = mcp.npm_released
    monkeypatch.setattr(mcp, "npm_released", lambda package: {SKILLS_RELEASE: "2020-01-01T00:00:00Z"}
                        if package == "skills" else real(package))
