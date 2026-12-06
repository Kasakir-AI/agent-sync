import os
import sys
from types import SimpleNamespace

import pytest

from agent_sync import setup, tools
from agent_sync.config import Config


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """A Mac whose PATH holds only what a test puts in tmp_path/bin."""
    (tmp_path / "bin").mkdir()
    monkeypatch.setattr(tools, "PATH", str(tmp_path / "bin"))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(setup.system, "MACOS", True)
    monkeypatch.setattr(setup.system, "WINDOWS", False)
    monkeypatch.setattr(setup, "has_git", lambda: True)
    monkeypatch.setattr(setup, "is_admin", lambda: True)
    return tmp_path


@pytest.fixture
def windows(tmp_path, monkeypatch):
    """Windows without Homebrew, whose PATH holds only what a test puts in tmp_path/bin; winget is there."""
    (tmp_path / "bin").mkdir()
    monkeypatch.setattr(tools, "PATH", str(tmp_path / "bin"))
    monkeypatch.setattr(setup.system, "WINDOWS", True)
    monkeypatch.setattr(setup.system, "MACOS", False)
    monkeypatch.setattr(setup, "brew_prefix", lambda: None)
    monkeypatch.setattr(setup, "has_git", lambda: False)
    monkeypatch.setattr(setup.system, "which", lambda cmd, path=None: r"C:\winget.exe" if cmd == "winget" else None)
    return tmp_path


ALL_AGENTS = ["claude", "codex", "cursor", "grok", "gemini", "antigravity", "copilot"]


def test_windows_gets_the_vendors_powershell_installers_and_winget(windows):
    steps = {s.item: s.command for s in setup.plan(Config(home=windows, agents=ALL_AGENTS))}
    assert list(steps) == ["git", "node", *ALL_AGENTS]
    winget = ["winget", "install", "--id"]
    assert steps["git"][:4] == [*winget, "Git.Git"] and steps["node"][:4] == [*winget, "OpenJS.NodeJS.LTS"]
    ps = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command"]
    assert steps["claude"] == [*ps, "irm https://claude.ai/install.ps1 | iex"]
    assert steps["codex"] == [*ps, "irm https://chatgpt.com/codex/install.ps1 | iex"]
    assert steps["cursor"] == [*ps, "irm 'https://cursor.com/install?win32=true' | iex"]
    assert steps["grok"] == [*ps, "irm https://x.ai/cli/install.ps1 | iex"]
    assert steps["antigravity"] == [*ps, "irm https://antigravity.google/cli/install.ps1 | iex"]
    assert steps["gemini"] == ["npm", "install", "-g", "@google/gemini-cli"]     # Gemini CLI has npm only
    assert steps["copilot"] == [*winget, "GitHub.Copilot", "--exact", "--source", "winget",
                                "--accept-package-agreements", "--accept-source-agreements"]


def test_windows_without_winget_says_where_git_and_node_come_from(windows, monkeypatch):
    monkeypatch.setattr(setup.system, "which", lambda cmd, path=None: None)
    steps = {s.item: s for s in setup.plan(Config(home=windows, agents=["claude"]))}
    assert steps["git"].command is None
    assert steps["git"].advice == "install Git for Windows from https://git-scm.com/install/windows"
    assert steps["node"].command is None
    assert steps["node"].advice == "install Node from https://nodejs.org or your system's package manager"


def test_windows_setup_starts_each_installer_by_its_full_name(windows, monkeypatch, capsys):
    started = []
    monkeypatch.setattr(setup.system, "command", lambda args, path: [f"{args[0]}.exe", *args[1:]])
    monkeypatch.setattr(setup.subprocess, "run", lambda args, **kwargs: started.append(args) or
                        SimpleNamespace(returncode=0))
    cfg = Config(home=windows, source="claude", agents=["claude"], install_commands={"node": ["npm", "--version"]})
    setup.run(cfg, yes=True)
    assert started[0][0] == "winget.exe" and started[1] == ["npm.exe", "--version"]
    assert started[2][:2] == ["powershell.exe", "-NoProfile"]
    assert "open a new terminal" in capsys.readouterr().out


def fake_brew(tmp_path, writable=True):
    prefix = tmp_path / "brew"
    (prefix / "bin").mkdir(parents=True)
    (prefix / "Caskroom").mkdir()
    brew = prefix / "bin/brew"
    brew.write_text(f"#!/bin/sh\n[ \"$1\" = --prefix ] && echo {prefix}\n")
    brew.chmod(0o755)
    (tmp_path / "bin/brew").symlink_to(brew)
    if not writable:
        (prefix / "Caskroom").chmod(0o555)
    return prefix


def labels(steps):
    return [(s.item, s.command[0] if s.command else None) for s in steps]


@pytest.mark.macos("Homebrew and the Command Line Tools")
def test_empty_mac_gets_homebrew_then_everything_from_it(mac):
    steps = setup.plan(Config(home=mac))
    assert [s.item for s in steps] == ["homebrew", "node", "claude", "codex", "cursor"]
    assert steps[0].interactive and "Homebrew/install" in steps[0].command[-1]
    assert steps[2].command[-2:] == ["--cask", "claude-code"] and steps[4].command[-1] == "cursor-cli"


@pytest.mark.macos("Homebrew's casks")
def test_homebrew_of_another_account_means_official_installers(mac):
    prefix = fake_brew(mac, writable=False)
    try:
        steps = setup.plan(Config(home=mac))
    finally:
        (prefix / "Caskroom").chmod(0o755)
    assert steps[0].item == "homebrew" and steps[0].command is None and "another account" in steps[0].advice
    assert steps[1].item == "node" and steps[1].command is None
    assert "claude.ai/install.sh" in steps[2].command[-1] and "chatgpt.com/codex" in steps[3].command[-1]
    assert "cursor.com/install" in steps[4].command[-1]


def test_own_brew_installs_casks_for_enabled_agents(mac):
    prefix = fake_brew(mac)
    steps = setup.plan(Config(home=mac, source="codex", agents=["codex"], update_clis=False))
    assert labels(steps) == [("node", str(prefix / "bin/brew")), ("codex", str(prefix / "bin/brew"))]


def test_your_own_install_command_runs(mac, monkeypatch):
    monkeypatch.setattr(setup, "brew_prefix", lambda: None)
    done = mac / "installed"
    cfg = Config(home=mac, source="codex", agents=["codex"], update_clis=False,
                 install_commands={"homebrew": [sys.executable, "-c", "pass"], "node": ["no-such-installer"],
                                   "codex": [sys.executable, "-c", f"open({str(done)!r}, 'w').close()"]})
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert setup.run(cfg, dry=True) == 0 and not done.exists()      # a dry run only lists
    assert setup.run(cfg) == 1 and not done.exists()                # no terminal and no --yes: asks for one
    assert setup.run(cfg, yes=True) == 1                            # the missing installer is a FAIL, not a crash
    assert done.exists()


def test_nothing_missing(mac, capsys):
    for cmd in ("npx", "claude", "codex", "cursor-agent"):
        (mac / "bin" / cmd).write_text("#!/bin/sh\n")
        (mac / "bin" / cmd).chmod(0o755)
    fake_brew(mac)
    assert setup.plan(Config(home=mac)) == [] and setup.run(Config(home=mac)) == 0
    assert "Everything agent-sync needs is installed." in capsys.readouterr().out


def test_windows_setup_finds_what_winget_just_installed(windows, monkeypatch, capsys):
    """winget saves Node's folder in PATH for new programs; the steps after it and the final check use it now."""
    nodejs = windows / "Program Files/nodejs"
    monkeypatch.setattr(setup.system, "saved_path", lambda: [str(nodejs)])
    monkeypatch.setattr(setup.system, "command", lambda args, path: args)
    monkeypatch.setattr(setup.subprocess, "run", lambda args, **kwargs: SimpleNamespace(returncode=0))
    setup.run(Config(home=windows, source="claude", agents=["claude"]), yes=True)
    assert str(nodejs) in tools.PATH.split(os.pathsep)
