import json
import os
import sys
import tomllib
from pathlib import Path

import pytest

from agent_sync import DISTRIBUTION, pending, tools
from agent_sync.config import Config


def test_command_output_reads_as_utf8_and_replaces_bytes_that_are_not():
    args = [sys.executable, "-c", "import sys; sys.stdout.buffer.write('café ✓ '.encode() + bytes([0xFF, 0x81]))"]
    assert tools.raw(args) == "café ✓ \ufffd\ufffd"
    assert tools.sh(args) == (0, "café ✓ \ufffd\ufffd")


def test_a_program_on_the_path_runs_by_its_bare_name(tmp_path, monkeypatch):
    windows = os.name == "nt"
    program = tmp_path / ("greet.cmd" if windows else "greet")
    program.write_text("@echo hello %1\n" if windows else '#!/bin/sh\necho "hello $1"\n')
    program.chmod(0o755)
    monkeypatch.setattr(tools, "PATH", str(tmp_path))
    assert tools.sh(["greet", "world"]) == (0, "hello world")
    assert tools.raw(["greet", "world"]) == "hello world\n"
    code, out = tools.sh(["greet", "x&echo INJECTED"])
    if windows:     # cmd.exe would read the & and run `echo INJECTED`, so the batch file doesn't start
        assert code == 1 and "INJECTED" not in out
    else:
        assert (code, out) == (0, "hello x&echo INJECTED")


def fake_cask(tmp_path, cmd, cask):
    """<prefix>/Caskroom/<cask>/1.0/<cmd>, linked from <prefix>/bin like Homebrew does."""
    prefix = tmp_path / "brew"
    real = prefix / "Caskroom" / cask / "1.0" / cmd
    real.parent.mkdir(parents=True)
    real.write_text("#!/bin/sh\necho \"$0 $*\" >> \"$HOME/calls.log\"\necho 1.0\n")
    real.chmod(0o755)
    (prefix / "bin").mkdir()
    (prefix / "bin" / cmd).symlink_to(real)
    return prefix


def run_update(tmp_path, monkeypatch, dry):
    lines = []
    monkeypatch.setattr(tools, "PATH", str(tmp_path / "brew/bin"))
    monkeypatch.setenv("HOME", str(tmp_path))
    tools.update_clis(lambda kind, msg: lines.append((kind, msg)), Config(home=tmp_path, update_clis=["cursor"]), dry)
    return lines


@pytest.mark.posix("Homebrew")
def test_homebrew_copy_is_recognised(tmp_path, monkeypatch):
    prefix = fake_cask(tmp_path, "cursor-agent", "cursor-cli")
    monkeypatch.setattr(tools, "PATH", str(prefix / "bin"))
    assert tools.homebrew_prefix("cursor-agent", "cursor-cli") == prefix
    assert tools.homebrew_prefix("cursor-agent", "claude-code") is None


@pytest.mark.posix("Homebrew")
def test_homebrew_of_another_account_is_left_alone(tmp_path, monkeypatch):
    prefix = fake_cask(tmp_path, "cursor-agent", "cursor-cli")
    (tmp_path / ".cursor").mkdir()
    (tmp_path / ".cursor/cli-config.json").write_text("{}")
    os.chmod(prefix / "Caskroom", 0o555)
    try:
        lines = run_update(tmp_path, monkeypatch, dry=False)
    finally:
        os.chmod(prefix / "Caskroom", 0o755)
    assert lines[-1][0] == "skip" and "another account owns" in lines[-1][1]
    assert "update" not in (tmp_path / "calls.log").read_text()     # its own updater never runs


@pytest.mark.posix("Homebrew")
def test_dry_run_does_not_start_a_cli_that_never_ran(tmp_path, monkeypatch):
    fake_cask(tmp_path, "cursor-agent", "cursor-cli")
    lines = run_update(tmp_path, monkeypatch, dry=True)
    assert lines == [("dry", "cursor-agent has never been started in this account; a real run would update it")]
    assert not (tmp_path / "calls.log").exists()
    assert tools.version("cursor-agent", tmp_path) == "installed, never started in this account"


@pytest.mark.posix("Homebrew")
def test_how_agent_sync_was_installed(tmp_path):
    cellar = tmp_path / "opt/homebrew/Cellar/agent-sync/0.3.0/libexec"
    cellar.mkdir(parents=True)
    assert tools.how_installed(str(cellar)) == ("homebrew", os.path.realpath(tmp_path / "opt/homebrew"))


def test_agent_sync_updates_itself_by_the_name_it_is_published_under():
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["name"] == DISTRIBUTION == "kasakir-agent-sync"
    assert set(project["scripts"]) == {"agent-sync", "agent-sync-statusline"}      # the commands keep their names


def test_a_pipx_install_is_known_by_its_folder_named_after_the_package(tmp_path):
    """pipx names the folder after the package, kasakir-agent-sync, whether it came from PyPI or from git."""
    pipx = tmp_path / ".local/pipx/venvs/kasakir-agent-sync"
    pipx.mkdir(parents=True)
    assert tools.how_installed(str(pipx)) == ("pipx", "")


def run_update_self(monkeypatch, kind, where, outdated=""):
    calls, lines = [], []
    monkeypatch.setattr(tools, "how_installed", lambda: (kind, where))
    monkeypatch.setattr(tools, "brew_writable", lambda prefix: True)

    def sh(args, timeout=900, cwd=None):
        calls.append(args)
        if args[-1] == "--version":
            return 0, "agent-sync 9.9.9"
        return 0, ""

    previous_raw = tools.raw

    def raw(args, timeout=120, **kwargs):
        if args[:2] == ["brew", "outdated"]:
            calls.append(args)
            return outdated
        return previous_raw(args, timeout=timeout, **kwargs)

    monkeypatch.setattr(tools, "sh", sh)
    monkeypatch.setattr(tools, "raw", raw)
    upgraded = tools.update_self(lambda kind, text: lines.append(f"{kind} {text}"))
    return upgraded, calls, lines


def test_update_self_homebrew(monkeypatch):
    upgraded, calls, lines = run_update_self(monkeypatch, "homebrew", "/opt/homebrew")
    assert not upgraded and ["brew", "upgrade", "--formula", "agent-sync"] not in calls
    assert lines[-1] == f"ok agent-sync {tools.__version__} is current (Homebrew)"
    upgraded, calls, lines = run_update_self(monkeypatch, "homebrew", "/opt/homebrew", outdated="agent-sync")
    assert upgraded and ["brew", "upgrade", "--formula", "agent-sync"] in calls
    assert lines[-1] == f"info agent-sync: {tools.__version__} -> 9.9.9"


def test_update_self_other_installs(monkeypatch):
    _, calls, _ = run_update_self(monkeypatch, "pipx", "")
    assert ["pipx", "upgrade", "kasakir-agent-sync"] in calls       # from PyPI, by its name there
    tags = "a\trefs/tags/v0.9.0\nb\trefs/tags/v99.0.0\nc\trefs/tags/v99.0.0-rc1\n"
    monkeypatch.setattr(tools, "raw", lambda args, timeout=120: tags)
    _, calls, _ = run_update_self(monkeypatch, "git", "https://github.com/o/agent-sync.git")
    assert calls[0][-1] == "git+https://github.com/o/agent-sync.git@v99.0.0"      # the newest release, not main
    _, calls, _ = run_update_self(monkeypatch, "pipx", "https://github.com/o/agent-sync.git")
    assert calls[0] == ["pipx", "install", "--force", "git+https://github.com/o/agent-sync.git@v99.0.0"]
    monkeypatch.setattr(tools, "raw", lambda args, timeout=120: "")
    upgraded, calls, lines = run_update_self(monkeypatch, "git", "https://github.com/o/agent-sync.git")
    assert not upgraded and calls == [] and "it only updates to a release" in lines[0]
    upgraded, calls, lines = run_update_self(monkeypatch, "other", "it runs from a source checkout")
    assert not upgraded and calls == []
    assert lines == ["skip agent-sync can't update itself: it runs from a source checkout"]


def test_a_pipx_copy_from_git_updates_on_the_python_pipx_recorded_for_it(tmp_path, monkeypatch):
    """`pipx install --force` without --python rebuilds the venv on pipx's own Python, and pipx 1.19.3 and later
    refuse to update a venv whose Python another account can change: a copy moved to another Python stays there."""
    python = tmp_path / "python3"
    python.touch()
    venv = tmp_path / "pipx/venvs/kasakir-agent-sync"
    venv.mkdir(parents=True)
    (venv / "pipx_metadata.json").write_text(json.dumps({
        "main_package": {"package": "kasakir-agent-sync", "package_or_url": "git+https://github.com/o/agent-sync"},
        "source_interpreter": {"__Path__": str(python), "__type__": "Path"}}))
    monkeypatch.setattr(sys, "prefix", str(venv))
    monkeypatch.setattr(tools, "raw", lambda args, timeout=120: "a\trefs/tags/v99.0.0\n")
    _, calls, _ = run_update_self(monkeypatch, "pipx", "https://github.com/o/agent-sync")
    assert calls[0] == ["pipx", "install", "--force", f"--python={python}", "git+https://github.com/o/agent-sync@v99.0.0"]
    python.unlink()         # gone, as Homebrew's Python is after an upgrade: pipx picks one
    _, calls, _ = run_update_self(monkeypatch, "pipx", "https://github.com/o/agent-sync")
    assert calls[0] == ["pipx", "install", "--force", "git+https://github.com/o/agent-sync@v99.0.0"]


def test_pipx_refusing_a_python_another_account_can_change_says_how_to_reinstall():
    """pipx 1.19.3 and later stop there, and their advice, `pipx reinstall`, rebuilds the venv on the same Python."""
    lines = []
    refusal = ("repo@v99.0.2'... kasakir-agent-sync: cannot trust the Python interpreter at "
               "/Library/Frameworks/Python.framework/Versions. Run `pipx reinstall kasakir-agent-sync` with a trusted "
               "Python interpreter.")
    ok = tools.act(lambda kind, text: lines.append(f"{kind} {text}"), False, "agent-sync upgrade",
                   ["pipx", "upgrade", "kasakir-agent-sync"], run=lambda args: (1, refusal))
    assert not ok and lines == [
        "FAIL agent-sync upgrade: pipx won't change kasakir-agent-sync: another account can change "
        "/Library/Frameworks/Python.framework/Versions, on the way to its Python. Reinstall it with a Python no other "
        "account can change: pipx reinstall --python <that Python> kasakir-agent-sync"]


@pytest.mark.parametrize(("running", "installs", "line"), [
    ("0.9.0", True, None),
    ("1.2", False, "ok agent-sync 1.2 is the latest release"),                  # v1.2.0, spelled shorter
    ("1.3.0", False, "ok agent-sync 1.3.0 is newer than the newest release, v1.2.0; it stays"),
    ("1.3.0.dev1", True, None),                                                 # not a release number: update
])
def test_a_copy_from_git_never_updates_down_to_an_older_release(monkeypatch, running, installs, line):
    """A copy installed from main after a release raised the version, but before its tag was pushed, is newer than
    every tag, and installing the newest tag would take it back."""
    monkeypatch.setattr(tools, "__version__", running)
    monkeypatch.setattr(tools, "raw", lambda args, timeout=120: "a\trefs/tags/v1.1.0\nb\trefs/tags/v1.2.0\n")
    upgraded, calls, lines = run_update_self(monkeypatch, "uv", "https://github.com/o/agent-sync.git")
    assert any(call[-1] == "git+https://github.com/o/agent-sync.git@v1.2.0" for call in calls) == installs
    if line:
        assert lines == [line] and not upgraded


def test_a_uv_tool_install_is_known_by_the_receipt_uv_keeps_in_it(tmp_path):
    """uv's tools folder is %APPDATA%\\uv\\tools on Windows, ~/.local/share/uv/tools elsewhere, or what UV_TOOL_DIR
    names; every tool's folder holds uv's receipt."""
    for folder in ("AppData/Roaming/uv/tools/kasakir-agent-sync", ".local/share/uv/tools/kasakir-agent-sync",
                   "uv-dir/kasakir-agent-sync", "uv-dir/agent-sync"):    # by its receipt, whatever the tool is called
        (tmp_path / folder).mkdir(parents=True)
        assert tools.how_installed(str(tmp_path / folder))[0] == "other"
        (tmp_path / folder / "uv-receipt.toml").write_text('[tool]\nrequirements = [{ name = "kasakir-agent-sync" }]\n')
        assert tools.how_installed(str(tmp_path / folder)) == ("uv", "")


@pytest.mark.windows("Windows can't rename a file a program holds open")
def test_asking_how_it_was_installed_leaves_the_uv_launcher_free_to_set_aside(tmp_path, monkeypatch):
    """A uv launcher, agent-sync.exe, runs agent-sync with itself on sys.path as a zip. update_self renames it aside
    after how_installed, so how_installed must not leave it open."""
    import zipfile

    launcher = tmp_path / "agent-sync.exe"
    with zipfile.ZipFile(launcher, "w") as archive:
        archive.writestr("__main__.py", "")
    monkeypatch.syspath_prepend(str(launcher))
    tools.how_installed()
    launcher.rename(tmp_path / "agent-sync.exe.old.1")


@pytest.mark.parametrize("outcome", ["installs", "fails", "has nothing to do"])
def test_a_uv_install_updates_to_the_newest_release_and_a_failure_keeps_it_working(monkeypatch, tmp_path, outcome):
    """`uv tool install --upgrade` to the newest release. On Windows the running agent-sync.exe is renamed aside
    first, since Windows won't overwrite it; when uv fails or writes no program, the program is where it was."""
    _, calls, _ = run_update_self(monkeypatch, "uv", "")
    assert ["uv", "tool", "upgrade", "kasakir-agent-sync"] in calls        # from PyPI, by its name there
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    program = bin_dir / ("agent-sync.exe" if sys.platform == "win32" else "agent-sync")
    program.write_text("old")
    program.chmod(0o755)
    monkeypatch.setattr(tools, "PATH", str(bin_dir))
    monkeypatch.setattr(tools, "raw", lambda args, timeout=120: "a\trefs/tags/v99.0.0\n")
    monkeypatch.setattr(tools, "how_installed", lambda: ("uv", "https://github.com/o/agent-sync.git"))
    installs = []

    def sh(args, timeout=900, cwd=None):
        if args[:3] == ["uv", "tool", "install"]:
            installs.append(args)
            if outcome == "fails":
                return 1, "error: failed to install"
            if outcome == "installs":
                program.write_text("new")
            return 0, ""
        return 0, f"agent-sync {'99.0.0' if program.read_text() == 'new' else tools.__version__}"   # --version

    monkeypatch.setattr(tools, "sh", sh)
    upgraded = tools.update_self(lambda kind, text: None)
    assert installs == [["uv", "tool", "install", "--upgrade", "git+https://github.com/o/agent-sync.git@v99.0.0"]]
    assert program.read_text() == ("new" if outcome == "installs" else "old")
    assert upgraded is (outcome == "installs")


def prerequisites(monkeypatch, state_dir, formulae, keep=()):
    """Run the git and Node step against a fake `brew outdated --json=v2`; returns (brew upgrades, log, questions)."""
    calls, lines = [], []
    monkeypatch.setattr(tools.system, "which",
                        lambda cmd, path=None: "/opt/homebrew/bin/brew" if cmd == "brew" else None)
    monkeypatch.setattr(tools, "brew_writable", lambda prefix: True)
    monkeypatch.setattr(tools, "sh", lambda args, timeout=900, cwd=None: calls.append(args) or (0, ""))
    report = json.dumps({"formulae": [{"name": name, "installed_versions": [old], "current_version": new,
                                       "pinned": False} for name, old, new in formulae], "casks": []})
    monkeypatch.setattr(tools, "raw", lambda args, timeout=120: report if args[:2] == ["brew", "outdated"] else "")
    log = lambda kind, text: lines.append(f"{kind} {text}")     # noqa: E731
    with pending.during(state_dir, list(keep), log, False) as run:
        tools.update_prerequisites(log, dry=False)
        questions = run.questions()
    return [args for args in calls if args[:2] == ["brew", "upgrade"]], lines, questions


def test_git_and_node_upgrade_within_their_major_version(monkeypatch, tmp_path):
    upgraded, lines, questions = prerequisites(
        monkeypatch, tmp_path, [("node", "25.1.0", "25.2.0"), ("wget", "1.24", "1.25"), ("git", "2.50.0", "2.51.0")])
    assert upgraded == [["brew", "upgrade", "--formula", "git"], ["brew", "upgrade", "--formula", "node"]]
    assert lines == ["ran git 2.50.0 -> 2.51.0 (Homebrew)", "ran node 25.1.0 -> 25.2.0 (Homebrew)"]
    assert questions == {}


def test_a_new_node_major_version_waits_for_approval(monkeypatch, tmp_path):
    upgraded, _, questions = prerequisites(monkeypatch, tmp_path / "a", [("node", "25.4.0", "26.0.0")])
    assert upgraded == []
    assert questions == {"upgrade:homebrew:node@26": "upgrade node 25.4.0 -> 26.0.0 "
                                                     "(a new major version, which can include breaking changes)"}
    kept = prerequisites(monkeypatch, tmp_path / "b", [("node", "25.4.0", "26.0.0")], keep=["upgrade:homebrew:node"])
    assert kept[0] == [] and kept[2] == {}


def plannotator_run(tmp_path, monkeypatch, cfg, dry=False, installed=True):
    """Run update_plannotator with a stand-in plannotator on PATH; return the commands and the log."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    if installed:
        program = bin_dir / ("plannotator.cmd" if os.name == "nt" else "plannotator")
        program.write_text("")
        program.chmod(0o755)
    monkeypatch.setattr(tools, "PATH", str(bin_dir))
    calls, lines = [], []

    def sh(args, *a, **kw):
        calls.append(args)
        updated = any(call[1:] != ["--version"] for call in calls)
        return 0, "plannotator 0.29.20" if updated else "plannotator 0.29.7"

    monkeypatch.setattr(tools, "sh", sh)
    tools.update_plannotator(lambda kind, msg: lines.append((kind, msg)), cfg, dry)
    return calls, lines


@pytest.mark.parametrize("setting", [True, ["plannotator"], ["claude", "plannotator"]])
def test_plannotator_updates_itself_when_cli_updates_cover_it(tmp_path, monkeypatch, setting):
    calls, lines = plannotator_run(tmp_path, monkeypatch, Config(home=tmp_path, update_clis=setting))
    assert ["plannotator", "update"] in calls
    assert ("ran", "plannotator update") in lines
    assert lines[-1] == ("info", "plannotator: plannotator 0.29.7 -> plannotator 0.29.20")


@pytest.mark.parametrize("setting", [False, ["claude", "codex"]])
def test_plannotator_is_left_alone_when_cli_updates_leave_it_out(tmp_path, monkeypatch, setting):
    calls, lines = plannotator_run(tmp_path, monkeypatch, Config(home=tmp_path, update_clis=setting))
    assert calls == [] and lines == []


def test_plannotator_is_not_installed_when_absent(tmp_path, monkeypatch):
    calls, lines = plannotator_run(tmp_path, monkeypatch, Config(home=tmp_path), installed=False)
    assert calls == []
    assert lines == [("skip", "plannotator not installed")]


def test_plannotator_dry_run_only_says_what_would_run(tmp_path, monkeypatch):
    calls, lines = plannotator_run(tmp_path, monkeypatch, Config(home=tmp_path), dry=True)
    assert ["plannotator", "update"] not in calls
    assert lines == [("dry", "would run: plannotator update  (plannotator update)")]


def test_homebrew_warnings_on_stderr_do_not_hide_an_outdated_package(monkeypatch):
    warning = "Warning: " + ("x" * 220)

    def command(args, timeout, cwd):
        if args[:2] == ["brew", "outdated"]:
            return 1, warning[-200:], "agent-sync\n"
        return 0, "", ""

    monkeypatch.setattr(tools, "_command", command)
    assert "agent-sync" not in tools.sh(["brew", "outdated", "--formula", "agent-sync"])[1]
    assert "agent-sync" in tools.raw(["brew", "outdated", "--formula", "agent-sync"], ok_codes=(0, 1))
    upgraded, calls, lines = run_update_self(monkeypatch, "homebrew", "/opt/homebrew", outdated="agent-sync\n")
    assert upgraded and ["brew", "upgrade", "--formula", "agent-sync"] in calls


def git_config(folder, url):
    git = folder / ".git"
    git.mkdir(parents=True)
    (git / "config").write_text(f'[remote "origin"]\n\turl = {url}\n')


def test_checkout_refreshes_only_a_matching_package_clone(tmp_path, monkeypatch):
    dest = tmp_path / "team__one"
    dest.mkdir()
    git_config(dest, "https://github.com/team/one.git")
    calls = []
    monkeypatch.setattr(tools, "sh", lambda args, timeout=900, cwd=None: calls.append(args) or (0, ""))
    assert tools.checkout("team/one", dest) == (0, "")
    assert calls[0][:4] == ["git", "-C", str(dest), "fetch"]
    assert calls[1][-2:] == ["--hard", "origin/HEAD"]


def test_checkout_reclones_when_origin_or_git_dir_is_wrong(tmp_path, monkeypatch):
    dest = tmp_path / "team__one"
    dest.mkdir()
    git_config(dest, "https://github.com/other/repo.git")
    (dest / "keep-me").write_text("no")
    calls = []

    def sh(args, timeout=900, cwd=None):
        calls.append(args)
        if args[:2] == ["git", "clone"]:
            Path(args[-1]).mkdir()
        return 0, ""

    monkeypatch.setattr(tools, "sh", sh)
    assert tools.checkout("team/one", dest) == (0, "")
    assert not (dest / "keep-me").exists()
    assert calls[-1][:3] == ["git", "clone", "-q"]

    dest2 = tmp_path / "team__two"
    dest2.mkdir()
    outside = tmp_path / "outside.git"
    outside.mkdir()
    (dest2 / ".git").symlink_to(outside, target_is_directory=True)
    calls.clear()
    assert tools.checkout("team/two", dest2) == (0, "")
    assert not dest2.is_symlink() and not (dest2 / ".git").is_symlink()
    assert calls[-1][:3] == ["git", "clone", "-q"]


def test_plannotator_runs_your_own_command_from_the_config(tmp_path, monkeypatch):
    from agent_sync import config

    cfg = config.parse('[cli_commands]\nplannotator = ["my-plannotator", "upgrade"]\n', tmp_path / "c.toml", tmp_path)
    calls, _ = plannotator_run(tmp_path, monkeypatch, cfg)
    assert ["my-plannotator", "upgrade"] in calls
    assert ["plannotator", "update"] not in calls


def test_the_default_skills_cli_is_the_newest_settled_release(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from agent_sync import mcp

    today = datetime.now(UTC).isoformat()
    times = {"created": "2020-01-01T00:00:00Z", "1.4.0": "2020-01-01T00:00:00Z", "1.10.0": "2020-02-01T00:00:00Z",
             "2.0.0-rc.1": "2020-03-01T00:00:00Z", "2.0.0": today}
    monkeypatch.setattr(mcp, "npm_released", lambda package: times)
    logs = []
    cfg = Config(home=tmp_path)
    assert tools.skills_cli(cfg, lambda *line: logs.append(line), dry=True) == "skills@1.10.0"
    assert not (cfg.state_dir / tools.SKILLS_CLI_RECORD).exists()            # a dry run records nothing
    assert tools.skills_cli(cfg, lambda *line: logs.append(line)) == "skills@1.10.0"
    assert tools.skills_cli(Config(home=tmp_path, skills_cli="skills@2.0.0"), logs.append) == "skills@2.0.0"

    times.clear()                                   # npm can't be asked: the release used last
    assert tools.skills_cli(cfg, lambda *line: logs.append(line)) == "skills@1.10.0"
    assert logs == [("info", "the skills CLI's releases could not be looked up; using skills@1.10.0, the one "
                             "used last")]
    (cfg.state_dir / tools.SKILLS_CLI_RECORD).unlink()
    assert tools.skills_cli(cfg, lambda *line: logs.append(line)) is None
    assert logs[-1][0] == "skip"


def test_recording_the_skills_cli_release_leaves_the_backups_alone(tmp_path, monkeypatch):
    from datetime import datetime

    from agent_sync import backups, mcp

    monkeypatch.setattr(mcp, "npm_released", lambda package: {"1.4.0": "2020-01-01T00:00:00Z"})
    cfg = Config(home=tmp_path)
    record = cfg.state_dir / tools.SKILLS_CLI_RECORD
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("1.3.0\n")
    root = tmp_path / "backups"
    with backups.during(tmp_path, root, now=datetime(2026, 12, 1)):
        assert tools.skills_cli(cfg, lambda *line: None) == "skills@1.4.0"
    assert record.read_text() == "1.4.0\n"
    if os.name == "posix":
        assert record.stat().st_mode & 0o777 == 0o600
    assert not root.exists() or not any(root.rglob(tools.SKILLS_CLI_RECORD))


def test_the_skills_cli_release_is_not_recorded_through_a_link(tmp_path, monkeypatch):
    from agent_sync import mcp

    monkeypatch.setattr(mcp, "npm_released", lambda package: {"1.4.0": "2020-01-01T00:00:00Z"})
    cfg = Config(home=tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text("kept\n")
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    (cfg.state_dir / tools.SKILLS_CLI_RECORD).symlink_to(elsewhere)
    assert tools.skills_cli(cfg, lambda *line: None) == "skills@1.4.0"
    assert elsewhere.read_text() == "kept\n"
