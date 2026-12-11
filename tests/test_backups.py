import json
from datetime import datetime
from pathlib import Path

from agent_sync import agents, backups, cli, mcp, memory, schedule, skills, system
from agent_sync.config import Config
from tests.test_agents import HELPER
from tests.test_inventory import write
from tests.test_memory import setup as memory_setup
from tests.test_skills import make_skill


def test_save_keeps_first_bytes_links_and_outside_paths(tmp_path):
    home, outside = tmp_path / "home", tmp_path / "outside"
    nested = write(home, "tree/file", "first")
    neighbor = write(home, "tree/neighbor", "original")
    outside.write_text("outside original")
    link = home / "tree/link"
    link.symlink_to(outside)
    root = tmp_path / "state/backups"

    with backups.during(home, root, now=datetime(2026, 10, 1, 12)):
        created = home / "tree/new"
        backups.save(created)
        created.write_text("new")
        assert not root.exists()
        backups.save(nested)
        nested.write_text("second")
        backups.save(nested)
        nested.write_text("third")
        backups.save(home / "tree")
        neighbor.unlink()
        backups.save(outside)
        outside.write_text("changed")
    saved, = root.iterdir()
    assert saved.name == "run-20261001-120000"
    assert (saved / "tree/file").read_text() == "first"
    assert (saved / "tree/neighbor").read_text() == "original"
    assert not (saved / "tree/link").is_symlink()
    assert not (saved / "tree/new").exists()
    assert (saved / "_outside" / Path(*system.outside_parts(outside))).read_text() == "outside original"


def test_a_new_program_backup_replaces_older_copies_of_that_file(tmp_path):
    home = tmp_path / "home"
    binary = home / ".local/bin/tool"
    notes = home / "notes.txt"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"\x7fELF" + b"first")
    notes.write_text("first")
    root = tmp_path / "backups"
    with backups.during(home, root, now=datetime(2026, 12, 1, 1)):
        backups.save(binary)
        backups.save(notes)
        binary.write_bytes(b"\xfe\xed\xfa\xcf" + b"second")
        notes.write_text("second")
    with backups.during(home, root, now=datetime(2026, 12, 2, 1)):
        backups.save(binary)
        backups.save(notes)
        binary.write_bytes(b"MZ" + b"\x90\x00" + b"third")
        notes.write_text("third")
    older, newer = sorted(root.iterdir())
    assert not (older / ".local/bin/tool").exists()
    assert (newer / ".local/bin/tool").read_bytes().startswith(b"\xfe\xed\xfa\xcf")
    assert (older / "notes.txt").read_text() == "first"
    assert (newer / "notes.txt").read_text() == "second"
    assert not (older / ".local").exists()


def test_a_symlinked_parent_in_an_older_backup_does_not_delete_the_live_file(tmp_path):
    home, root = tmp_path / "home", tmp_path / "backups"
    outside = tmp_path / "outside"
    outside.mkdir()
    live = outside / "tool"
    live.write_bytes(b"\x7fELF" + b"live")
    older = root / "run-20261201-000000"
    (older / ".local").mkdir(parents=True)
    (older / ".local/bin").symlink_to(outside, target_is_directory=True)
    replaced = older / "bin/kept"
    replaced.parent.mkdir(parents=True)
    replaced.write_bytes(b"\x7fELF" + b"old")

    current = home / ".local/bin/tool"
    current.parent.mkdir(parents=True)
    current.write_bytes(b"\x7fELF" + b"current")
    kept = home / "bin/kept"
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"\x7fELF" + b"current")
    with backups.during(home, root, now=datetime(2026, 12, 2, 1)):
        backups.save(current)
        backups.save(kept)
        current.write_bytes(b"\xfe\xed\xfa\xcf" + b"replaced")
        kept.write_bytes(b"\xfe\xed\xfa\xcf" + b"replaced")

    assert live.read_bytes() == b"\x7fELF" + b"live"
    assert (older / ".local/bin").is_symlink()
    assert not replaced.exists()


def test_retention_uses_only_valid_backup_directories(tmp_path):
    root = tmp_path / "backups"
    expired = {"run-20250801-000000", "review-20250201-100000", "repair-20250201-100000",
               "dedupe-20250201-100000", "pins-20250201-100000"}
    names = expired | {"run-20250901-000000", "run-20250201-100000-extra", "run-20250230-100000"}
    for name in names:
        (root / name).mkdir(parents=True)
    (root / "run-20250201-000000").write_text("file")
    (root / "run-20250202-000000").symlink_to(tmp_path, target_is_directory=True)
    messages = []
    backups.prune(root, 30, 500, None, False, lambda *args: messages.append(args), now=datetime(2025, 10, 1))
    assert {path.name for path in root.iterdir()} == ((names - expired)
                                                    | {"run-20250201-000000", "run-20250202-000000"})
    assert ("WARN", f"skipped symlink {root / 'run-20250202-000000'}") in messages


def test_upkeep_writers_share_one_pre_run_backup(tmp_path, monkeypatch, capsys):
    cfg = Config(home=tmp_path, skill_packages=["example/pack"], mirror_instructions=True, mirror_memory=True,
                 launcher=True, update_plugins=False, update_mcp_programs=False, update_clis=False,
                 update_self=False)
    monkeypatch.setattr(Config, "macos", property(lambda _: True))
    monkeypatch.setattr(schedule, "LAUNCHER", True)          # a system with a Desktop launcher, on any test machine
    monkeypatch.setattr(cli, "load", lambda: cfg)
    monkeypatch.setattr(cli, "online", lambda: True)
    monkeypatch.setattr(cli.tools, "skills", lambda *args: (0, "fake"))
    monkeypatch.setattr(cli.tools, "PATH", "")
    monkeypatch.setattr(cli.tools, "sh", lambda *args: (0, ""))

    def checkout(package, folder):
        assert package == "example/pack"
        write(folder, "agents/helper.md", HELPER)
        return 0, ""

    monkeypatch.setattr(cli.tools, "checkout", checkout)
    monkeypatch.setattr(mcp, "npm_latest", lambda _: "1.1.0")
    monkeypatch.setattr(mcp, "npm_released", lambda _: {"1.1.0": "2020-01-01T00:00:00Z"})
    source, files, memory_dir = memory_setup(tmp_path)
    workspace = write(source, "workspace.md", "old memory\n")
    gone = write(source, "gone.md", "removed memory\n")
    memory.mirror(tmp_path, False, enabled=cfg.agents)
    workspace.write_text("Prefer local worktrees.\n")
    gone.unlink()
    files["claude"].write_text("Include the date.\n")
    initial = tmp_path / "initial-package"
    write(initial, "agents/helper.md", HELPER.replace("report back.", "send a note."))
    write(initial, "agents/dropped.md", HELPER.replace("name: helper", "name: dropped"))
    agents.mirror(initial, "example/pack", tmp_path, cfg.agent_models, enabled=cfg.agents)
    old = [
        write(tmp_path, files["codex"].relative_to(tmp_path), "Codex note.\n"),
        write(tmp_path, ".agents/pstack-models.md", "feature: old\n"),
        tmp_path / ".claude/agents/helper.md",
        tmp_path / ".cursor/plugins/local/pack-agents/agents/dropped.md",
        memory_dir / "workspace.md",
        memory_dir / "gone.md",
        write(tmp_path, schedule.launcher_path(tmp_path).relative_to(tmp_path), schedule.LAUNCHER_MARK + "\n"),
        write(tmp_path, ".cursor/mcp.json", {"mcpServers": {"pin": {"command": "npx", "args": ["pack@1.0.0"]}}}),
        write(tmp_path, ".codex/config.toml", '[mcp_servers.pin]\ncommand = "npx"\nargs = ["pack@1.0.0"]\n'),
    ]
    write(tmp_path, ".claude/rules/pstack-models.md", "feature: current\n")
    write(tmp_path, ".claude.json", {"mcpServers": {"mirror": {"url": "https://example.invalid/mcp"}}})
    make_skill(tmp_path / ".claude/skills", "edited", "Old skill")
    skills.mirror(tmp_path, "claude")
    write(tmp_path, ".claude/skills/edited/SKILL.md", "---\nname: edited\ndescription: New skill\n---\nNew skill\n")
    old.append(tmp_path / ".agents/skills/edited/.agent-sync")
    old.append(tmp_path / ".agents/skills/edited/SKILL.md")
    before = {file: file.read_bytes() for file in old}
    root = cfg.state_dir / "backups"

    assert cli.run(force=True, echo=True, dry=True) == 0
    assert all(path.read_bytes() == content for path, content in before.items())
    assert not root.exists() and not (cfg.state_dir / "pending-removals.json").exists()
    capsys.readouterr()

    assert cli.run(force=True, echo=True) == 0
    saved, = root.iterdir()
    awaiting_approval = {
        tmp_path / ".cursor/plugins/local/pack-agents/agents/dropped.md", memory_dir / "gone.md",
    }
    for path, content in before.items():
        if path in awaiting_approval:
            assert path.read_bytes() == content and not (saved / path.relative_to(tmp_path)).exists()
            continue
        assert (saved / path.relative_to(tmp_path)).read_bytes() == content, path
        assert not path.exists() or path.read_bytes() != content, path
    assert f"backups: {saved}" in capsys.readouterr().out
    assert "Include the date." in files["codex"].read_text()
    assert "<!-- agent-sync: memory -->" in files["codex"].read_text()
    cursor = json.loads((tmp_path / ".cursor/mcp.json").read_text())["mcpServers"]
    assert cursor == {"pin": {"command": "npx", "args": ["pack@1.1.0"]},
                      "mirror": {"url": "https://example.invalid/mcp"}}
    assert cli.main(["pending", "--approve", "agent:.cursor/plugins/local/pack-agents/agents:dropped",
                     "memory:gone.md"]) == 0
    assert cli.run(force=True, echo=True) == 0
    removal_backup, = set(root.iterdir()) - {saved}
    for path in awaiting_approval:
        assert not path.exists()
        assert (removal_backup / path.relative_to(tmp_path)).read_bytes() == before[path]


def test_a_folder_backup_keeps_links_and_an_empty_run_folder_goes(tmp_path):
    home, root = tmp_path / "home", tmp_path / "backups"
    plugin = write(home, "plugins/notes/1.0.0/SKILL.md", "notes").parent
    (plugin / "latest").symlink_to("SKILL.md")
    with backups.during(home, root, now=datetime(2026, 11, 1)):
        backups.save(plugin)
        plugin.joinpath("SKILL.md").write_text("other")
        plugin.joinpath("latest").unlink()
        plugin.joinpath("latest").symlink_to("missing")
    saved = root / "run-20261101-000000/plugins/notes/1.0.0"
    assert (saved / "SKILL.md").read_text() == "notes" and Path(system.readlink(saved / "latest")).name == "SKILL.md"

    unchanged = write(home, "unchanged/file", "same")
    with backups.during(home, root, now=datetime(2026, 11, 2)):
        backups.save(unchanged.parent)
    assert [folder.name for folder in root.iterdir()] == ["run-20261101-000000"]


def test_paths_through_symlinks_use_the_real_home_relative_path(tmp_path):
    home, home_link = tmp_path / "home", tmp_path / "home-link"
    original = write(home, "folder/file", "old")
    outside = write(tmp_path, "outside/file", "original")
    home_link.symlink_to(home, target_is_directory=True)
    (home / "alias").symlink_to(home / "folder", target_is_directory=True)
    (home / "external").symlink_to(outside.parent, target_is_directory=True)

    root = tmp_path / "backups"
    with backups.during(home_link, root):
        backups.save(home_link / "alias/file")
        original.write_text("new")
        backups.save(home_link / "external/file")
        outside.unlink()

    saved, = root.iterdir()
    assert (saved / "folder/file").read_text() == "old"
    assert (saved / "_outside" / Path(*system.outside_parts(outside))).read_text() == "original"
    assert sorted(path.name for path in saved.iterdir()) == ["_outside", "folder"]


def test_size_retention_removes_oldest_folders_and_protects_current_run(tmp_path):
    root = tmp_path / "backups"
    oldest = root / "review-20261101-000000"
    newer = root / "pins-20261102-000000"
    current = root / "run-20261103-000000"
    for folder in (oldest, newer, current):
        write(folder, "file", "x" * (backups.MIB // 2))
    log = lambda *_: None  # noqa: E731
    now = datetime(2026, 11, 4)
    backups.prune(root, 30, 1, current, False, log, now=now)
    assert set(root.iterdir()) == {newer, current}
    backups.prune(root, 0, 0, current, False, log, now=now)
    assert set(root.iterdir()) == {current}


def test_size_retention_evicts_large_backups_before_smaller_ones(tmp_path):
    root = tmp_path / "backups"
    small = root / "review-20261101-000000"
    oldest_large = root / "run-20261102-000000"
    newest_large = root / "run-20261103-000000"
    write(small, "file", "review notes")
    for folder in (oldest_large, newest_large):
        write(folder, "file", "x" * (3 * backups.MIB // 4))

    backups.prune(root, 30, 1, None, False, lambda *_: None, now=datetime(2026, 11, 4))
    assert (small / "file").read_text() == "review notes"
    assert not oldest_large.exists() and newest_large.exists()
