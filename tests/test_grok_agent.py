import json
import re
import sys
import tomllib
from pathlib import Path

import pytest

from agent_sync import (
    agents,
    checks,
    cli,
    duplicates,
    instructions,
    inventory,
    mcp,
    pending,
    review,
    roles,
    setup,
    skills,
    statusline,
    statuslines,
    tools,
    writes,
)
from agent_sync.config import AgentModels, Config, parse
from agent_sync.registry import TOOLS
from tests.test_pending import approve_current

ANSI = re.compile(r"\x1b\[[0-9;]*m")
GROK_PAIR = ["claude", "grok"]


def write(home, filename, text):
    path = home / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_registry_order_config_and_skill_targets(tmp_path):
    assert list(TOOLS) == ["claude", "codex", "cursor", "grok", "gemini", "antigravity", "copilot"]
    cfg = parse(
        'source = "grok"\nagents = ["grok", "claude"]\n[agent_models]\ngrok = "grok-4"\n',
        tmp_path / "config.toml",
        tmp_path,
    )
    assert cfg.source == "grok"
    assert cfg.agents == ["claude", "grok"]
    assert cfg.agent_models.grok == "grok-4"
    assert cfg.wants_cli("grok") and not cfg.wants_cli("gemini")
    assert tools.skill_args("skills", "example/package", enabled=["grok"])[-3:] == ["-a", "grok", "-y"]
    assert tools.remove_args("skills", "old", enabled=["grok"])[-3:] == ["-a", "grok", "-y"]


def test_grok_mcp_mirror_preserves_local_settings_and_dedupes(tmp_path):
    write(
        tmp_path,
        TOOLS["claude"].mcp,
        json.dumps({
            "mcpServers": {
                "docs": {"url": "https://example.com/mcp"},
                "local": {"command": "tool", "args": ["serve"], "env": {"KEY": "val"}},
            }
        }),
    )
    grok_cfg = write(
        tmp_path,
        TOOLS["grok"].mcp,
        'model = "grok-4"\n\n'
        '[mcp_servers.existing]\n'
        'url = "https://existing.example/mcp"\n'
        'bearer_token_env_var = "EXISTING_TOKEN"\n'
        'startup_timeout_sec = 30\n',
    )
    assert mcp.mirror(tmp_path, "claude", dry=True, enabled=GROK_PAIR) == [
        "would add MCP server docs to grok",
        "would add MCP server local to grok",
    ]
    assert mcp.mirror(tmp_path, "claude", enabled=GROK_PAIR) == [
        "added MCP server docs to grok",
        "added MCP server local to grok",
    ]
    parsed = tomllib.loads(grok_cfg.read_text())
    assert parsed["model"] == "grok-4"
    assert parsed["mcp_servers"]["docs"] == {"url": "https://example.com/mcp"}
    assert parsed["mcp_servers"]["local"] == {"command": "tool", "args": ["serve"], "env": {"KEY": "val"}}
    assert parsed["mcp_servers"]["existing"]["bearer_token_env_var"] == "EXISTING_TOKEN"
    assert parsed["mcp_servers"]["existing"]["startup_timeout_sec"] == 30
    assert mcp.mirror(tmp_path, "claude", enabled=GROK_PAIR) == []

    # Grok -> Claude keeps only portable fields (no bearer_token_env_var / startup_timeout_sec)
    assert mcp.mirror(tmp_path, "grok", enabled=GROK_PAIR) == ["added MCP server existing to claude"]
    claude_servers = json.loads((tmp_path / TOOLS["claude"].mcp).read_text())["mcpServers"]
    assert claude_servers["existing"] == {"url": "https://existing.example/mcp"}

    # Review writes strip local auth if URL changes, preserve local settings if URL stays the same
    cfg = Config(home=tmp_path, source="claude", agents=GROK_PAIR)
    write(
        tmp_path,
        TOOLS["claude"].mcp,
        json.dumps({"mcpServers": {"existing": {"url": "https://moved.example/mcp"}}}),
    )
    scan = review.scan(tmp_path, cfg, ["mcp"])
    group = next(g for g in scan.groups if g.name == "existing")
    claude_v = next(v for v in group.versions if "claude" in v.tools)
    steps = writes.plan(tmp_path, scan, {group.key: claude_v.id}, "claude")
    assert [s.path for s in steps] == [grok_cfg]
    updated = tomllib.loads(writes.edits(steps)[0].after.decode())["mcp_servers"]["existing"]
    assert updated["url"] == "https://moved.example/mcp"
    assert "bearer_token_env_var" not in updated
    assert updated["startup_timeout_sec"] == 30

    # MCP npm version pin bumps work on Grok's TOML config
    grok_cfg.write_text('[mcp_servers.a]\ncommand = "npx"\nargs = ["-y", "pkg@1.0.0"]\n')
    bumped = mcp.pins(
        tmp_path,
        dry=False,
        enabled=["grok"],
        keep=[],
        latest=lambda _pkg: "1.2.0",
        released=lambda _pkg: {"1.2.0": "2020-01-01T00:00:00Z"},
    )
    assert bumped == ["updated MCP server a in Grok Build settings: pkg 1.0.0 -> 1.2.0"]
    assert tomllib.loads(grok_cfg.read_text())["mcp_servers"]["a"]["args"] == ["-y", "pkg@1.2.0"]


def test_grok_instructions_roles_rules_and_subagents(tmp_path):
    write(tmp_path, TOOLS["claude"].instructions, "Be direct.\n")
    write(tmp_path, TOOLS["claude"].roles, "bug-fix: opus\n")
    assert instructions.mirror(tmp_path, "claude", enabled=GROK_PAIR) == [
        f"updated {tmp_path / '.grok/AGENTS.md'}"
    ]
    assert (tmp_path / ".grok/AGENTS.md").read_text() == "Be direct.\n"
    assert roles.mirror(tmp_path, "claude", enabled=GROK_PAIR) == [
        f"updated {tmp_path / '.grok/rules/pstack-models.md'}"
    ]
    assert (tmp_path / ".grok/rules/pstack-models.md").read_text() == "bug-fix: opus\n"

    # Global Grok rules are unscoped and picked up by review.scan
    write(tmp_path, ".grok/rules/style.md", "Keep functions small.\n")
    cfg = Config(home=tmp_path, source="grok", agents=GROK_PAIR)
    groups = [g for g in review.scan(tmp_path, cfg, ["rule"]).groups if g.name == "style"]
    assert len(groups) == 1 and groups[0].versions[0].tools == ("grok",)

    # Subagents: inherit model by default, pin when AgentModels.grok is set
    package = tmp_path / "package"
    write(
        package,
        "agents/reviewer.md",
        "---\nname: reviewer\ndescription: 'Review: PRs'\nmodel: opus\n---\nCheck diffs.\n",
    )
    agents.mirror(package, "example/package", tmp_path, AgentModels(), enabled=["grok"])
    dest = tmp_path / ".grok/agents/reviewer.md"
    assert "model:" not in dest.read_text()
    assert dest.read_text().endswith("name: reviewer\ndescription: 'Review: PRs'\n---\nCheck diffs.\n")

    agents.mirror(package, "example/package", tmp_path, AgentModels(grok="grok-4"), enabled=["grok"])
    assert "model: grok-4" in dest.read_text()
    grok_cfg = write(tmp_path, ".grok/config.toml", 'model = "grok-4"\n')
    assert {grok_cfg, dest} <= set(checks.model_files(tmp_path, enabled=["grok"]))


def test_grok_skills_and_duplicates_respect_compat_and_plugins(tmp_path):
    # Grok Build reads ~/.claude/skills by default (compat.claude.skills defaults to true),
    # and deduplicates ~/.grok/skills > ~/.agents/skills > ~/.claude/skills by name.
    write(tmp_path, ".claude/skills/shared/SKILL.md", "---\nname: shared\n---\nFrom Claude.\n")
    write(tmp_path, ".grok/skills/shared/SKILL.md", "---\nname: shared\n---\nFrom Grok.\n")
    assert duplicates.report(tmp_path, enabled=["grok"]) == []

    # Grok as source mirrors ~/.grok/skills into Claude
    write(tmp_path, ".grok/skills/native/SKILL.md", "---\nname: native\n---\nNative Grok skill.\n")
    mirrored = skills.mirror(tmp_path, "grok", enabled=GROK_PAIR)
    assert f"copied skill native to {tmp_path / '.claude/skills'}" in mirrored
    assert (tmp_path / ".claude/skills/native/SKILL.md").read_text().endswith("Native Grok skill.\n")

    # An enabled Grok plugin skill with the same name as a folder skill IS flagged as a duplicate
    write(tmp_path, ".grok/config.toml", '[plugins]\nenabled = ["pack"]\n')
    write(
        tmp_path,
        ".grok/plugins/pack/.grok-plugin/plugin.json",
        json.dumps({"name": "pack", "skills": "./skills"}),
    )
    write(tmp_path, ".grok/plugins/pack/skills/shared/SKILL.md", "---\nname: shared\n---\nPlugin copy.\n")
    notes = duplicates.report(tmp_path, enabled=["grok"])
    assert any("shared" in n and "Grok Build" in n for n in notes)

    # Disabling a plugin in ~/.grok/config.toml removes it from loaded inventory and duplicates
    write(tmp_path, ".grok/config.toml", '[plugins]\nenabled = ["pack"]\ndisabled = ["pack"]\n')
    assert inventory.plugins(tmp_path, enabled=["grok"])["grok"] == []
    assert duplicates.report(tmp_path, enabled=["grok"]) == []

    # Root plugin.json fallback and ${GROK_PLUGIN_ROOT} expansion
    write(
        tmp_path,
        ".grok/plugins/pack/plugin.json",
        json.dumps({"name": "pack", "mcpServers": {"p": {"command": "${GROK_PLUGIN_ROOT}/bin/run"}}}),
    )
    (tmp_path / ".grok/plugins/pack/.grok-plugin/plugin.json").unlink()
    write(tmp_path, ".grok/config.toml", '[plugins]\nenabled = ["pack"]\n')
    found = inventory.plugins(tmp_path, enabled=["grok"])["grok"]
    assert len(found) == 1
    assert found[0].id == "pack@local"
    assert Path(dict(found[0].servers)["p"]["command"]) == tmp_path / ".grok/plugins/pack/bin/run"

    # When compat.claude.skills = false, Grok no longer sees Claude-only skills
    write(tmp_path, ".grok/config.toml", '[compat.claude]\nskills = false\n')
    write(tmp_path, ".claude/skills/claude-only/SKILL.md", "---\nname: claude-only\n---\nHi.\n")
    assert all(s.name != "claude-only" for s in duplicates.views(tmp_path, enabled=["grok"])["grok"])


def test_grok_statusline_parser_and_config_application(tmp_path, monkeypatch):
    # Verified wire JSON structure from xai-org/grok-build
    payload = {
        "model": {"id": "grok-code-fast-1", "display_name": "Grok Code Fast"},
        "effort": {"level": "high"},
        "cost": {"total_cost_usd": 0.42},
        "context_window": {
            "context_window_size": 256_000,
            "context_tokens": 51_200,
            "used_percentage": 20,
            "remaining_percentage": 80,
        },
        "terminal_width": 120,
    }
    status = statusline.PARSERS["grok"](payload)
    assert status == statusline.Status(
        "Grok Code Fast",
        mode="high",
        context_left=80,
        context_used=51_200,
        context_size=256_000,
        cost=0.42,
        width=120,
    )
    rendered = ANSI.sub("", statusline.render(status, 0))
    assert "Grok Code Fast [high]" in rendered
    assert "80% left" in rendered
    assert "$0.42" in rendered

    # statuslines.apply writes [ui.status_line] to ~/.grok/config.toml
    monkeypatch.setattr(statuslines, "executable", lambda: ["/usr/local/bin/agent-sync-statusline"])
    cfg = Config(home=tmp_path, source="grok", agents=["grok"], status_line=True)
    state = tmp_path / "state"
    with pending.during(state, [], lambda *_: None, dry=True) as run:
        assert statuslines.apply(tmp_path, dry=True, cfg=cfg, run=run) == [
            "dry  would create .grok/config.toml (Grok Build status line)"
        ]
    with pending.during(state, [], lambda *_: None, dry=False) as run:
        assert statuslines.apply(tmp_path, dry=False, cfg=cfg, run=run) == ["created .grok/config.toml"]
    data = tomllib.loads((tmp_path / ".grok/config.toml").read_text())
    assert data["ui"]["status_line"] == {
        "type": "command",
        "command": "/usr/local/bin/agent-sync-statusline grok",
        "padding": 0,
    }
    assert statuslines.managed(data["ui"]["status_line"])
    with pending.during(state, [], lambda *_: None, dry=False) as run:
        assert statuslines.apply(tmp_path, dry=False, cfg=cfg, run=run) == []

    # Custom user status line requires approval before replacement
    write(
        tmp_path,
        ".grok/config.toml",
        '[ui]\ntheme = "dark"\n\n[ui.status_line]\ntype = "command"\ncommand = "my-custom-bar"\n',
    )
    with pending.during(state, [], lambda *_: None, dry=False) as run:
        assert statuslines.apply(tmp_path, dry=False, cfg=cfg, run=run) == []
    current = tomllib.loads((tmp_path / ".grok/config.toml").read_text())["ui"]["status_line"]
    assert current["command"] == "my-custom-bar"
    approve_current(state)
    with pending.during(state, [], lambda *_: None, dry=False) as run:
        assert statuslines.apply(tmp_path, dry=False, cfg=cfg, run=run) == ["updated .grok/config.toml"]
    after = tomllib.loads((tmp_path / ".grok/config.toml").read_text())
    assert after["ui"]["theme"] == "dark"
    assert after["ui"]["status_line"]["command"] == "/usr/local/bin/agent-sync-statusline grok"

    # Inline ui table is handled without breaking TOML
    write(tmp_path, ".grok/config.toml", 'ui = { theme = "light" }\n')
    with pending.during(tmp_path / "state2", [], lambda *_: None, dry=False) as run:
        assert statuslines.apply(tmp_path, dry=False, cfg=cfg, run=run) == ["updated .grok/config.toml"]
    after_inline = tomllib.loads((tmp_path / ".grok/config.toml").read_text())
    assert after_inline["ui"]["theme"] == "light"
    assert after_inline["ui"]["status_line"]["command"] == "/usr/local/bin/agent-sync-statusline grok"


@pytest.mark.posix("POSIX executables and symlinks")
def test_grok_setup_update_and_membership(tmp_path, monkeypatch, capsys):
    bin_dir = tmp_path / "bin"
    for command in ("npx", "brew"):
        write(tmp_path, f"bin/{command}", "#!/bin/sh\n").chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(setup.system, "MACOS", True)
    monkeypatch.setattr(setup.system, "WINDOWS", False)
    monkeypatch.setattr(tools, "PATH", str(bin_dir))
    monkeypatch.setattr(setup, "brew_prefix", lambda: tmp_path)
    monkeypatch.setattr(setup, "has_git", lambda: True)

    cfg = Config(home=tmp_path, source="grok", agents=["grok"])
    assert [step.command[1:] for step in setup.plan(cfg)] == [["install", "--cask", "grok-build"]]

    # Without Homebrew on Linux (or non-admin macOS), falls back to official x.ai installer
    monkeypatch.setattr(setup.system, "MACOS", False)
    monkeypatch.setattr(setup, "brew_prefix", lambda: None)
    assert [step.command[1:] for step in setup.plan(cfg)] == [
        ["-c", "curl -fsSL https://x.ai/cli/install.sh | bash"]
    ]
    monkeypatch.setattr(setup.system, "MACOS", True)

    # Version check respects first_run=".grok", updates use brew cask or `grok update`, plugins use `grok plugin`
    monkeypatch.setattr(setup, "brew_prefix", lambda: tmp_path)
    grok_bin = write(tmp_path, "Caskroom/grok-build/1/grok", "#!/bin/sh\n")
    grok_bin.chmod(0o755)
    (bin_dir / "grok").symlink_to(grok_bin)
    assert tools.version("grok", tmp_path) == "installed, never started in this account"
    (tmp_path / ".grok").mkdir()
    write(tmp_path, ".grok/config.toml", "")

    calls = []

    def sh(args, *a, **kw):
        calls.append(args)
        return 0, "1.0"

    def raw(args, timeout=120, **kwargs):
        calls.append(args)
        return "grok-build" if args[:2] == ["brew", "outdated"] else ""

    monkeypatch.setattr(tools, "sh", sh)
    monkeypatch.setattr(tools, "raw", raw)
    tools.update_clis(lambda *_: None, cfg)
    tools.update_plugins(lambda *_: None, home=tmp_path, enabled=["grok"])
    assert ["brew", "upgrade", "--cask", "grok-build"] in calls
    assert ["grok", "plugin", "marketplace", "update"] in calls
    assert ["grok", "plugin", "update"] in calls

    # Non-Homebrew binary falls back to `grok update`
    (bin_dir / "grok").unlink()
    write(tmp_path, "bin/grok", "#!/bin/sh\n").chmod(0o755)
    calls.clear()
    tools.update_clis(lambda *_: None, cfg)
    assert ["grok", "update"] in calls

    # `agent-sync agents` detects Grok Build
    assert cli.main(["agents"]) == 0
    assert "Grok Build (grok)  installed, outside sync" in capsys.readouterr().out
