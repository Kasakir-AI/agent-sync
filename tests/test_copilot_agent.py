import json
import sys

from agent_sync import (
    agents,
    checks,
    cli,
    duplicates,
    instructions,
    mcp,
    pending,
    review,
    roles,
    setup,
    skills,
    statuslines,
    tools,
    writes,
)
from agent_sync.config import AgentModels, Config, parse
from agent_sync.registry import TOOLS
from tests.test_membership import home  # noqa: F401  (the fixture)

PAIR = ["claude", "copilot"]


def write(root, filename, text):
    path = root / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def servers(path):
    return json.loads(path.read_text())["mcpServers"]


def test_config_and_skill_targets(tmp_path):
    cfg = parse('source = "copilot"\nagents = ["copilot", "claude"]\n[agent_models]\ncopilot = "gpt-5"\n',
                tmp_path / "config.toml", tmp_path)
    assert (cfg.source, cfg.agents, cfg.agent_models.copilot) == ("copilot", ["claude", "copilot"], "gpt-5")
    assert cfg.wants_cli("copilot")
    assert tools.skill_args("skills", "example/package", enabled=["copilot"])[-3:] == ["-a", "github-copilot", "-y"]
    assert tools.remove_args("skills", "old", enabled=["copilot"])[-3:] == ["-a", "github-copilot", "-y"]


def test_mcp_servers_reach_copilot_in_its_own_format(tmp_path):
    write(tmp_path, TOOLS["claude"].mcp, json.dumps({"mcpServers": {
        "docs": {"url": "https://example.com/mcp"},
        "local": {"command": "tool", "args": ["serve"], "env": {"KEY": "val"}},
    }}))
    config = write(tmp_path, TOOLS["copilot"].mcp, json.dumps({"mcpServers": {
        "mine": {"type": "local", "command": "mine", "args": [], "tools": ["read"]},
    }}))
    assert mcp.mirror(tmp_path, "claude", dry=True, enabled=PAIR) == [
        "would add MCP server docs to copilot", "would add MCP server local to copilot"]
    assert mcp.mirror(tmp_path, "claude", enabled=PAIR) == [
        "added MCP server docs to copilot", "added MCP server local to copilot"]
    assert servers(config) == {
        "mine": {"type": "local", "command": "mine", "args": [], "tools": ["read"]},
        "docs": {"type": "http", "url": "https://example.com/mcp", "tools": ["*"]},
        "local": {"type": "local", "command": "tool", "args": ["serve"], "env": {"KEY": "val"}, "tools": ["*"]},
    }
    assert mcp.mirror(tmp_path, "claude", enabled=PAIR) == []

    # Copilot as the source gives Claude Code only what every agent understands
    assert mcp.mirror(tmp_path, "copilot", enabled=PAIR) == ["added MCP server mine to claude"]
    assert servers(tmp_path / TOOLS["claude"].mcp)["mine"] == {"command": "mine", "args": []}

    # A review choice rewrites the address and keeps the tool list Copilot CLI has for the server
    write(tmp_path, TOOLS["claude"].mcp, json.dumps({"mcpServers": {"mine": {"url": "https://moved.example/mcp"}}}))
    cfg = Config(home=tmp_path, source="claude", agents=PAIR)
    scan = review.scan(tmp_path, cfg, ["mcp"])
    group = next(g for g in scan.groups if g.name == "mine")
    chosen = next(v for v in group.versions if "claude" in v.tools)
    steps = writes.plan(tmp_path, scan, {group.key: chosen.id}, "claude")
    assert [s.path for s in steps] == [config]
    after = json.loads(writes.edits(steps)[0].after)["mcpServers"]["mine"]
    assert after == {"type": "http", "url": "https://moved.example/mcp", "tools": ["read"]}

    # Pinned npm packages move up in Copilot CLI's file too
    config.write_text(json.dumps({"mcpServers": {"a": {"type": "local", "command": "npx", "args": ["-y", "pkg@1.0.0"],
                                                        "tools": ["*"]}}}))
    assert mcp.pins(tmp_path, dry=False, enabled=["copilot"], keep=[], latest=lambda _: "1.2.0",
                    released=lambda _: {"1.2.0": "2020-01-01T00:00:00Z"}) == [
        "updated MCP server a in GitHub Copilot CLI settings: pkg 1.0.0 -> 1.2.0"]
    assert servers(config)["a"]["args"] == ["-y", "pkg@1.2.0"]


def test_instructions_roles_and_subagents(tmp_path):
    write(tmp_path, TOOLS["claude"].instructions, "Be direct.\n")
    write(tmp_path, TOOLS["claude"].roles, "bug-fix: opus\n")
    copilot_md = tmp_path / ".copilot/copilot-instructions.md"
    assert instructions.mirror(tmp_path, "claude", enabled=PAIR) == [f"updated {copilot_md}"]
    assert copilot_md.read_text() == "Be direct.\n"
    shared_roles = tmp_path / ".agents/pstack-models.md"
    assert roles.mirror(tmp_path, "claude", enabled=PAIR) == [f"updated {shared_roles}"]
    assert shared_roles.read_text() == "bug-fix: opus\n"

    package = tmp_path / "package"
    write(package, "agents/reviewer.md",
          "---\nname: reviewer\ndescription: 'Review: PRs'\ntools: Read, Grep\nmodel: opus\n---\nCheck diffs.\n")
    agents.mirror(package, "example/package", tmp_path, AgentModels(), enabled=["copilot"])
    dest = tmp_path / ".copilot/agents/reviewer.agent.md"
    assert dest.read_text().endswith("name: reviewer\ndescription: 'Review: PRs'\n---\nCheck diffs.\n")
    agents.mirror(package, "example/package", tmp_path, AgentModels(copilot="gpt-5"), enabled=["copilot"])
    assert dest.read_text().endswith("description: 'Review: PRs'\nmodel: gpt-5\n---\nCheck diffs.\n")
    settings = write(tmp_path, ".copilot/settings.json", '{"model": "gpt-5"}')
    assert {settings, dest} <= set(checks.model_files(tmp_path, enabled=["copilot"]))


def test_skills_in_both_folders_load_once_and_copilot_can_be_the_source(tmp_path):
    write(tmp_path, ".agents/skills/shared/SKILL.md", "---\nname: shared\n---\nShared.\n")
    write(tmp_path, ".copilot/skills/shared/SKILL.md", "---\nname: shared\n---\nOwn copy.\n")
    assert duplicates.report(tmp_path, enabled=["copilot"]) == []
    assert [s.where for s in duplicates.views(tmp_path, enabled=["copilot"])["copilot"]] == ["~/.agents/skills"]

    write(tmp_path, ".copilot/skills/native/SKILL.md", "---\nname: native\n---\nNative Copilot skill.\n")
    assert f"copied skill native to {tmp_path / '.claude/skills'}" in skills.mirror(tmp_path, "copilot", enabled=PAIR)
    assert (tmp_path / ".claude/skills/native/SKILL.md").read_text().endswith("Native Copilot skill.\n")


def test_no_status_line_is_set(tmp_path):
    cfg = Config(home=tmp_path, source="copilot", agents=["copilot"], status_line=True)
    with pending.during(tmp_path / "state", [], lambda *_: None, dry=False) as run:
        assert statuslines.apply(tmp_path, dry=False, cfg=cfg, run=run) == [
            "info  GitHub Copilot CLI's status line is an experimental feature; skipped"]
    assert not (tmp_path / ".copilot").exists()


def test_vs_code_launcher_is_not_the_cli(tmp_path):
    launcher = write(tmp_path, "code/bin/copilot-shim/copilot",
                     "#!/usr/bin/env sh\n#\n# vscode-copilot-launcher: the copilot command for POSIX shells\n")
    real = write(tmp_path, "local/bin/copilot", "#!/bin/sh\nexec copilot-cli \"$@\"\n")
    assert tools.copilot_launcher(str(launcher.parent))
    assert not tools.copilot_launcher(str(real.parent))
    assert not tools.copilot_launcher(str(tmp_path / "missing"))


def test_setup_installs_and_upkeep_updates_the_cli(tmp_path, monkeypatch):
    found = {"npx": str(tmp_path / "npx")}
    monkeypatch.setattr(setup.system, "which", lambda cmd, path=None: found.get(cmd))
    monkeypatch.setattr(setup, "has_git", lambda: True)
    cfg = Config(home=tmp_path, source="copilot", agents=["copilot"])

    monkeypatch.setattr(setup.system, "MACOS", True)
    monkeypatch.setattr(setup, "brew_prefix", lambda: tmp_path)
    assert [step.command[1:] for step in setup.plan(cfg)] == [["install", "--cask", "copilot-cli"]]
    monkeypatch.setattr(setup.system, "MACOS", False)
    monkeypatch.setattr(setup.system, "WINDOWS", False)
    monkeypatch.setattr(setup, "brew_prefix", lambda: None)
    assert [step.command for step in setup.plan(cfg)] == [
        ["/bin/bash", "-c", "curl -fsSL https://gh.io/copilot-install | bash"]]

    found["copilot"] = str(tmp_path / "local/bin/copilot")
    assert setup.plan(cfg) == []
    calls = []
    monkeypatch.setattr(tools, "homebrew_prefix", lambda *_: None)
    monkeypatch.setattr(tools, "sh", lambda args, *a, **kw: calls.append(args) or (0, "1.0"))
    write(tmp_path, ".copilot/config.json", "{}")
    tools.update_clis(lambda *_: None, cfg)
    assert ["copilot", "update"] in calls


def test_agents_lists_copilot_once_it_has_run(home, capsys):  # noqa: F811
    write(home, ".copilot/config.json", "{}")
    write(home, "bin/copilot.cmd" if sys.platform == "win32" else "bin/copilot", "#!/bin/sh\n").chmod(0o755)
    assert cli.main(["agents"]) == 0
    assert "GitHub Copilot CLI (copilot)  installed, outside sync" in capsys.readouterr().out
