"""A copy from git that updates to 0.11 lands as the uv tool or pipx venv kasakir-agent-sync, and agent-sync removes
the entry it leaves behind, agent-sync, on its next run."""
import json
import os
from pathlib import Path

import pytest

from agent_sync import tools

OURS = "https://github.com/Kasakir-AI/agent-sync"
WINDOWS = os.name == "nt"


def launcher(bin_dir: Path, name: str, tool: Path) -> Path:
    """A program the way uv leaves it in its bin folder: a copy of a launcher that names its tool's Python."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    program = bin_dir / (f"{name}.exe" if WINDOWS else name)
    program.write_bytes(b"MZ launcher " + str(tool / "Scripts" / "python.exe").encode() + b"PK")
    return program


def uv_tool(tools_dir: Path, name: str, requirement: str, programs: list[Path]) -> Path:
    """A uv tool's folder with the receipt uv writes."""
    folder = tools_dir / name
    (folder / "Scripts").mkdir(parents=True)
    (folder / "Scripts" / "python.exe").write_bytes(b"python")
    entries = "".join(f'    {{ name = "{p.stem}", install-path = "{p.as_posix()}", from = "{name}" }},\n'
                      for p in programs)
    (folder / "uv-receipt.toml").write_text(f"[tool]\nrequirements = [{{ name = \"{name}\", {requirement} }}]\n"
                                            f"entrypoints = [\n{entries}]\n")
    return folder


def crossed_over(tmp_path, old_requirement=f'git = "{OURS}?rev=v0.10.1"',
                 new_requirement=f'git = "{OURS}?rev=v0.11.0"'):
    """The uv tool dir after a git copy's update to 0.11: both tools list the same programs, which the new one
    installed last."""
    tools_dir, bin_dir = tmp_path / "uv/tools", tmp_path / "bin"
    new = tools_dir / "kasakir-agent-sync"
    programs = [launcher(bin_dir, name, new) for name in ("agent-sync", "agent-sync-statusline")]
    uv_tool(tools_dir, "agent-sync", old_requirement, programs)
    uv_tool(tools_dir, "kasakir-agent-sync", new_requirement, programs)
    return new, tools_dir / "agent-sync", programs


def run(prefix: Path, dry=False) -> list[str]:
    lines = []
    tools.remove_old_tool(lambda kind, text: lines.append(f"{kind} {text}"), dry, str(prefix))
    return lines


@pytest.mark.parametrize("old, new", [
    (f'git = "{OURS}?rev=v0.10.1"', f'git = "{OURS}?rev=v0.11.0"'),
    (f'git = "{OURS}.git?rev=v0.10.1"', 'specifier = ">=0.11"'),            # the new one from PyPI
    ('git = "file:///C:/src/agent-sync?rev=v1.0.0"', 'git = "file:///C:/src/agent-sync?rev=v1.1.0"'),  # one fork
])
def test_the_old_uv_tool_from_our_repository_goes_and_the_new_one_keeps_working(tmp_path, old, new):
    new_tool, old_tool, programs = crossed_over(tmp_path, old, new)
    lines = run(new_tool)
    assert not old_tool.exists()
    assert sorted(p.name for p in old_tool.parent.iterdir()) == ["kasakir-agent-sync"]   # uv lists only this one
    assert all(p.is_file() for p in programs) and (new_tool / "uv-receipt.toml").is_file()
    assert [line.split()[0] for line in lines] == ["ok"] and "agent-sync" in lines[0]
    assert run(new_tool) == []                                                   # and next run there is nothing to do


@pytest.mark.parametrize("old", [
    'specifier = ">=1.2"',                                          # agent-sync on PyPI, another project
    'git = "https://github.com/someone/agent-sync?rev=v1.2.0"',     # another repository
    'path = "C:/src/agent-sync"',
])
def test_an_agent_sync_tool_from_anywhere_else_stays(tmp_path, old):
    new_tool, old_tool, _ = crossed_over(tmp_path, old)
    assert run(new_tool) == []
    assert (old_tool / "uv-receipt.toml").is_file()


def test_nothing_happens_unless_this_copy_is_the_tool_kasakir_agent_sync(tmp_path):
    new_tool, old_tool, _ = crossed_over(tmp_path)
    git_install = tmp_path / "venv"                  # a pip install from git: a plain venv, no receipt
    (git_install / "Scripts").mkdir(parents=True)
    for prefix in (git_install, old_tool, tmp_path / "missing"):
        assert run(prefix) == []
    assert (old_tool / "uv-receipt.toml").is_file()


def test_a_dry_run_only_says_what_it_would_remove(tmp_path):
    new_tool, old_tool, _ = crossed_over(tmp_path)
    lines = run(new_tool, dry=True)
    assert [line.split()[0] for line in lines] == ["dry"] and str(old_tool) in lines[0]
    assert sorted(p.name for p in old_tool.iterdir()) == ["Scripts", "uv-receipt.toml"]


def test_a_tool_in_use_stays_whole_until_the_next_run(tmp_path, monkeypatch):
    new_tool, old_tool, _ = crossed_over(tmp_path)
    real_rename = Path.rename

    def in_use(self, target):
        if self == old_tool:
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        return real_rename(self, target)

    monkeypatch.setattr(Path, "rename", in_use)
    lines = run(new_tool)
    assert len(lines) == 1 and lines[0].startswith("info ") and "next run" in lines[0]
    assert sorted(p.name for p in old_tool.iterdir()) == ["Scripts", "uv-receipt.toml"]
    monkeypatch.setattr(Path, "rename", real_rename)
    assert run(new_tool)[0].startswith("ok ")
    assert not old_tool.exists() and not (new_tool / tools.TRASH).exists()


def test_the_old_tool_stays_while_a_program_still_starts_it(tmp_path):
    """Its programs are the new tool's after the update; if one is still the old tool's, deleting it would break
    the command."""
    new_tool, old_tool, programs = crossed_over(tmp_path)
    launcher(programs[0].parent, "agent-sync", old_tool)
    lines = run(new_tool)
    assert [line.split()[0] for line in lines] == ["skip"]
    assert (old_tool / "uv-receipt.toml").is_file()


@pytest.mark.posix("uv links its programs into the tool's folder")
def test_the_old_tool_stays_while_a_link_points_into_it(tmp_path):
    new_tool, old_tool, programs = crossed_over(tmp_path)
    programs[0].unlink()
    (old_tool / "bin").mkdir()
    (old_tool / "bin" / "agent-sync").write_text("#!/bin/sh\n")
    programs[0].symlink_to(old_tool / "bin" / "agent-sync")
    assert run(new_tool)[0].startswith("skip ")
    assert old_tool.is_dir()


def pipx_venv(venvs: Path, name: str, spec: str) -> Path:
    folder = venvs / name
    folder.mkdir(parents=True)
    (folder / "pipx_metadata.json").write_text(json.dumps({"main_package": {
        "package": name, "package_or_url": spec, "package_version": "0.10.1", "pip_args": [], "suffix": ""}}))
    return folder


def fake_pipx(monkeypatch, code=0) -> list[list[str]]:
    """The commands agent-sync gives pipx."""
    calls = []
    monkeypatch.setattr(tools, "sh", lambda args, timeout=900, cwd=None: (calls.append(args), (code, "busy"))[1])
    return calls


def test_the_old_pipx_venv_from_our_repository_goes_with_pipx_uninstall(tmp_path, monkeypatch):
    calls = fake_pipx(monkeypatch)
    venvs = tmp_path / "pipx/venvs"
    new = pipx_venv(venvs, "kasakir-agent-sync", f"git+{OURS}@v0.11.0")
    pipx_venv(venvs, "agent-sync", f"git+{OURS}.git@v0.10.1")
    assert run(new, dry=True)[0].startswith("dry ") and calls == []
    assert run(new)[0].startswith("ok ")
    assert calls == [["pipx", "uninstall", "agent-sync"]]


def test_a_pipx_uninstall_that_fails_says_so_in_one_line_and_tries_next_run(tmp_path, monkeypatch):
    calls = fake_pipx(monkeypatch, code=1)
    venvs = tmp_path / "pipx/venvs"
    new = pipx_venv(venvs, "kasakir-agent-sync", f"git+{OURS}@v0.11.0")
    pipx_venv(venvs, "agent-sync", f"git+{OURS}@v0.10.1")
    assert [line.split()[0] for line in run(new) + run(new)] == ["info", "info"] and len(calls) == 2


def test_the_pipx_venv_of_agent_sync_from_pypi_stays(tmp_path, monkeypatch):
    calls = fake_pipx(monkeypatch)
    venvs = tmp_path / "pipx/venvs"
    new = pipx_venv(venvs, "kasakir-agent-sync", "kasakir-agent-sync")
    pipx_venv(venvs, "agent-sync", "agent-sync")
    assert run(new) == [] and calls == []
