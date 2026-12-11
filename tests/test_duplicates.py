import json
import shutil
from pathlib import Path

from agent_sync import backups, cli, duplicates, pending
from tests import test_pending_cli
from tests.test_skills import make_plugin, make_skill


def codex_plugin(home, pid, names, version="1.0.0"):
    name, market = pid.split("@")
    root = home / ".codex/plugins/cache" / market / name / version / "skills"
    for n in names:
        make_skill(root / "group", n, f"{name}'s {n}")   # Codex finds skills in nested folders
    return root / "group"


def codex_config(home, text):
    (home / ".codex").mkdir(parents=True, exist_ok=True)
    (home / ".codex/config.toml").write_text(text)


def package(home, source, names):
    shared = home / ".agents/skills"
    for n in names:
        make_skill(shared, n, f"{source}'s {n}")
    lock = home / ".agents/.skill-lock.json"
    data = json.loads(lock.read_text()) if lock.exists() else {"skills": {}}
    data["skills"] |= {n: {"source": source} for n in names}
    lock.write_text(json.dumps(data))


def test_a_pack_installed_as_a_package_and_a_codex_plugin_is_reported(tmp_path):
    package(tmp_path, "someone/skills", ["grilling", "tdd"])
    codex_plugin(tmp_path, "pack@someone", ["grilling", "tdd"])
    codex_config(tmp_path, '[plugins."pack@someone"]\nenabled = true\n')
    assert duplicates.report(tmp_path) == [
        "Codex loads 2 skills more than once, from Codex plugin pack@someone; "
        "~/.agents/skills (package someone/skills): grilling, tdd"]


def test_switched_off_and_allowed_skills_are_not_reported(tmp_path):
    package(tmp_path, "someone/skills", ["grilling", "tdd"])
    codex_plugin(tmp_path, "pack@someone", ["grilling", "tdd"])
    codex_config(tmp_path, '[plugins."pack@someone"]\nenabled = false\n')
    assert duplicates.report(tmp_path) == []

    tdd = tmp_path / ".codex/plugins/cache/someone/pack/1.0.0/skills/group/tdd/SKILL.md"
    codex_config(tmp_path, '[plugins."pack@someone"]\nenabled = true\n\n[[skills.config]]\n'
                           f'path = {json.dumps(str(tdd))}\n'
                           'enabled = false\n')
    assert duplicates.report(tmp_path) == [
        "Codex loads grilling more than once, from Codex plugin pack@someone; "
        "~/.agents/skills (package someone/skills)"]
    assert duplicates.report(tmp_path, allow=["Grilling"]) == []


def test_a_plugin_skill_is_matched_by_its_name_after_the_colon(tmp_path):
    make_skill(tmp_path / ".codex/skills/.system", "skill-creator")
    make_skill(tmp_path / ".agents/skills", "maker")
    (tmp_path / ".agents/skills/maker/SKILL.md").write_text("---\nname: anthropic:skill-creator\n---\n")
    assert duplicates.report(tmp_path) == [
        "Codex loads skill-creator more than once, from Codex built-in; ~/.agents/skills"]


def test_cursor_reads_one_folder_per_path_and_claude_code_plugins(tmp_path):
    package(tmp_path, "backnotprop/pstack", ["unslop"])
    claude = tmp_path / ".claude/skills"
    claude.mkdir(parents=True)
    (claude / "unslop").symlink_to(tmp_path / ".agents/skills/unslop")   # the skills CLI links Claude Code's copy
    make_skill(claude, "notes", "Claude Code's notes")
    make_skill(tmp_path / ".agents/skills", "notes", "the shared notes")  # same path: Cursor reads Claude's only
    assert duplicates.report(tmp_path) == []

    cursor_pack = tmp_path / ".cursor/plugins/cache/cursor-public/pstack/abc123/skills"
    make_skill(cursor_pack, "unslop")
    make_plugin(tmp_path, "pack@market", ["notes"])
    assert duplicates.report(tmp_path) == [
        "Claude Code loads notes more than once, from Claude Code plugin pack@market; ~/.claude/skills",
        "Cursor loads notes more than once, from Claude Code plugin pack@market; ~/.claude/skills",
        "Cursor loads unslop more than once, from Cursor plugin pstack@cursor-public; "
        "~/.agents/skills (package backnotprop/pstack)"]


def test_a_codex_plugin_from_its_online_catalog_counts(tmp_path):
    package(tmp_path, "obra/superpowers", ["brainstorming"])
    codex_plugin(tmp_path, "superpowers@openai-curated-remote", ["brainstorming"])
    (tmp_path / ".codex/plugins/cache/openai-curated-remote/superpowers/.codex-remote-plugin-install.json").write_text(
        '{"schema_version": 1}')
    assert duplicates.report(tmp_path) == [
        "Codex loads brainstorming more than once, from Codex plugin superpowers@openai-curated-remote; "
        "~/.agents/skills (package obra/superpowers)"]


def test_antigravity_and_gemini_plugin_skills_count_in_duplicate_checks(tmp_path):
    from tests.test_inventory import write

    native = tmp_path / ".gemini/config/skills"
    shared = tmp_path / ".agents/skills"
    agy = tmp_path / ".gemini/config/plugins/pack"
    gemini = tmp_path / ".gemini/extensions/pack"
    write(tmp_path, ".gemini/config/config.json", {"plugins": {
        "pack": {"installedFrom": {"marketplace": "agy", "version": "2.0.0"}}}})
    write(agy, "plugin.json", {"version": "2.0.0"})
    write(gemini, "gemini-extension.json", {"version": "2.0.0"})
    for root in (native, shared, agy / "skills", gemini / "skills"):
        make_skill(root, "notes")
    enabled = ("gemini", "antigravity")
    assert duplicates.report(tmp_path, enabled=enabled) == [
        "Gemini CLI loads notes more than once, from Gemini CLI plugin pack@extensions; ~/.agents/skills",
        "Antigravity loads notes more than once, from Antigravity plugin pack@agy; ~/.gemini/config/skills"]
    views = duplicates.views(tmp_path, enabled=enabled)
    assert duplicates.doubled(tmp_path, views, native, "notes", native / "notes", readers=("antigravity",)) == [
        "antigravity"]
    assert duplicates.doubled(tmp_path, views, shared, "notes", shared / "notes", readers=("gemini",)) == ["gemini"]


def test_a_switched_off_codex_copy_requires_coverage(tmp_path):
    claude, shared = tmp_path / ".claude/skills", tmp_path / ".agents/skills"
    native = tmp_path / ".codex/skills"
    make_skill(claude, "notes", "same skill")
    make_skill(shared, "notes", "same skill")
    codex_config(tmp_path, f'[[skills.config]]\npath = "{shared}/notes/SKILL.md"\nenabled = false\n')
    readers = ("codex",)
    assert duplicates.elsewhere(tmp_path, duplicates.views(tmp_path, enabled=readers), shared, "notes",
                                claude / "notes", readers=readers) == []

    make_skill(native, "notes", "same skill")
    assert duplicates.elsewhere(tmp_path, duplicates.views(tmp_path, enabled=readers), shared, "notes",
                                claude / "notes", readers=readers) == ["Codex: ~/.codex/skills"]

    readers = ("codex", "gemini")
    assert duplicates.elsewhere(tmp_path, duplicates.views(tmp_path, enabled=readers), shared, "notes",
                                claude / "notes", readers=readers) == []


def test_skill_pair_for_pending_plugin_replacement_is_reported_once_as_info(tmp_path):
    from agent_sync import pending, plugins
    from tests.test_plugins import NEW, OLD, old_plugin, own_plugin

    old_plugin(tmp_path)
    own_plugin(tmp_path)
    codex_config(tmp_path, f'[plugins."{OLD}"]\nenabled = true\n[plugins."{NEW}"]\nenabled = true\n')
    state = tmp_path / "state"
    warn, = duplicates.report(tmp_path, enabled=("codex",))
    assert "loads netlify-functions more than once" in warn and not warn.startswith("info")
    with pending.during(state, [], lambda *_: None, False) as run:
        plugins.own_versions(tmp_path, False, lambda *_: None, state_dir=state)
        assert f"plugin:codex:{OLD}" in run.questions()
        message, = duplicates.report(tmp_path, enabled=("codex",))
        assert message.startswith("info  ")
        assert "netlify-functions" in message and "waiting for your approval" in message


def upkeep_fix(home, dry=False, source="claude"):
    """What upkeep's duplicate step logs: the removals, then the warnings left."""
    with backups.during(home, home / "backups"), pending.during(home / "state", [], lambda *_: None, dry):
        fixes = duplicates.removable(home, source)
        return duplicates.remove(fixes, dry), duplicates.report(home, without=fixes)


def loose_copy(home, name, folder=".codex/skills"):
    """A plain copy of a package's skill under another folder name, as someone might make by hand."""
    shutil.copytree(home / ".agents/skills" / name, home / folder / f"{name}-copy")


def backed_up(home, folder):
    return [p for p in (home / "backups").glob(f"*/{folder}/SKILL.md")]


def test_a_loose_copy_beside_an_identical_package_install_is_backed_up_and_removed(tmp_path):
    package(tmp_path, "someone/skills", ["grilling"])
    loose_copy(tmp_path, "grilling")
    assert duplicates.report(tmp_path) == [
        "Codex loads grilling more than once, from ~/.agents/skills (package someone/skills); ~/.codex/skills",
        "Cursor loads grilling more than once, from ~/.agents/skills (package someone/skills); ~/.codex/skills"]

    removed, left = upkeep_fix(tmp_path)
    assert removed == ["removed skill grilling-copy from ~/.codex/skills: it has the same files as the copy in "
                       "~/.agents/skills (package someone/skills)"]
    assert left == []
    assert not (tmp_path / ".codex/skills/grilling-copy").exists()
    assert (tmp_path / ".agents/skills/grilling/SKILL.md").is_file()
    assert backed_up(tmp_path, ".codex/skills/grilling-copy")


def test_a_loose_copy_beside_an_identical_plugin_skill_is_removed(tmp_path):
    make_plugin(tmp_path, "pack@market", ["notes"])
    make_skill(tmp_path / ".claude/skills", "notes", "pack's notes")   # Cursor loads the plugin's copy too
    removed, left = upkeep_fix(tmp_path, source="codex")
    assert removed == ["removed skill notes from ~/.claude/skills: it has the same files as the copy in "
                       "Claude Code plugin pack@market"]
    assert left == []
    assert backed_up(tmp_path, ".claude/skills/notes")


def test_copies_that_differ_stay_and_are_warned_about(tmp_path):
    package(tmp_path, "someone/skills", ["grilling"])
    make_skill(tmp_path / ".codex/skills", "grilling", "my own grilling")
    removed, left = upkeep_fix(tmp_path)
    assert removed == []
    assert left == ["Codex loads grilling more than once, from ~/.agents/skills (package someone/skills); "
                    "~/.codex/skills"]
    assert (tmp_path / ".codex/skills/grilling").is_dir()


def test_a_copy_in_the_source_tools_folder_stays(tmp_path):
    make_plugin(tmp_path, "pack@market", ["notes"])
    make_skill(tmp_path / ".claude/skills", "notes", "pack's notes")
    removed, left = upkeep_fix(tmp_path, source="claude")
    assert removed == []
    assert "Claude Code loads notes more than once, from Claude Code plugin pack@market; ~/.claude/skills" in left
    assert (tmp_path / ".claude/skills/notes").is_dir()


def test_a_copy_some_tool_would_lose_stays(tmp_path):
    codex_plugin(tmp_path, "pack@someone", ["grilling"])
    codex_config(tmp_path, '[plugins."pack@someone"]\nenabled = true\n')
    make_skill(tmp_path / ".codex/skills", "grilling", "pack's grilling")  # Cursor reads it and has no plugin copy
    removed, left = upkeep_fix(tmp_path)
    assert removed == []
    assert left == ["Codex loads grilling more than once, from Codex plugin pack@someone; ~/.codex/skills"]
    assert (tmp_path / ".codex/skills/grilling").is_dir()


def test_a_dry_run_removes_nothing(tmp_path):
    package(tmp_path, "someone/skills", ["grilling"])
    loose_copy(tmp_path, "grilling")
    removed, left = upkeep_fix(tmp_path, dry=True)
    assert removed == ["would remove skill grilling-copy from ~/.codex/skills: it has the same files as the copy in "
                       "~/.agents/skills (package someone/skills)"]
    assert left == []
    assert (tmp_path / ".codex/skills/grilling-copy").is_dir()
    assert not (tmp_path / "backups").exists()


def test_allowed_and_kept_names_stay(tmp_path):
    package(tmp_path, "someone/skills", ["grilling"])
    loose_copy(tmp_path, "grilling")
    assert duplicates.removable(tmp_path, "claude", ["grilling"]) == []
    with pending.during(tmp_path / "state", ["skill-duplicate:.codex/skills:grilling-copy"], lambda *_: None, True):
        assert duplicates.removable(tmp_path, "claude") == []


def test_a_package_install_in_an_agents_own_skills_folder_stays(tmp_path):
    package(tmp_path, "someone/skills", ["grilling"])
    shutil.copytree(tmp_path / ".agents/skills/grilling", tmp_path / ".codex/skills/grilling")  # installed as a copy
    removed, _ = upkeep_fix(tmp_path)
    assert removed == []
    assert (tmp_path / ".codex/skills/grilling/SKILL.md").is_file()



def test_a_copy_that_hides_a_different_one_from_cursor_stays(tmp_path):
    make_plugin(tmp_path, "pack@market", ["notes"])
    make_skill(tmp_path / ".cursor/skills", "notes", "pack's notes")
    make_skill(tmp_path / ".claude/skills", "notes", "my own notes")     # Cursor skips it for ~/.cursor/skills/notes
    removed, _ = upkeep_fix(tmp_path, source="codex")
    assert removed == []
    assert (tmp_path / ".cursor/skills/notes").is_dir()



def test_a_copy_in_a_linked_skills_folder_stays(tmp_path):
    package(tmp_path, "someone/skills", ["grilling"])
    dotfiles = tmp_path / "dotfiles/codex-skills"
    dotfiles.mkdir(parents=True)
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex/skills").symlink_to(dotfiles, target_is_directory=True)
    loose_copy(tmp_path, "grilling")
    removed, left = upkeep_fix(tmp_path)
    assert removed == []
    assert ("Codex loads grilling more than once, from ~/.agents/skills (package someone/skills); "
            "~/.codex/skills") in left
    assert (dotfiles / "grilling-copy/SKILL.md").is_file()


def test_a_copy_grok_does_not_read_is_not_its_remaining_copy(tmp_path):
    make_plugin(tmp_path, "pack@market", ["notes"])
    make_skill(tmp_path / ".cursor/skills", "notes", "pack's notes")     # Grok reads it, and no other copy
    make_skill(tmp_path / ".claude/skills", "notes", "pack's notes")     # Grok's Claude compatibility is off
    (tmp_path / ".grok").mkdir()
    (tmp_path / ".grok/config.toml").write_text("[compat.claude]\nskills = false\n")
    with pending.during(tmp_path / "state", [], lambda *_: None, True):
        assert duplicates.removable(tmp_path, "claude", enabled=("claude", "cursor", "grok")) == []


upkeep = test_pending_cli.upkeep


def test_upkeep_removes_an_identical_mcp_repeat_without_mirroring_mcp(upkeep, monkeypatch, capsys):
    from tests.test_inventory import write

    assert not upkeep.mirror_mcp
    web = {"url": "https://example.com/mcp"}
    path = write(upkeep.home, ".cursor/mcp.json", {"mcpServers": {"web": web, "web2": web}})
    monkeypatch.setattr(test_pending_cli.notify, "deliver", lambda *args: (set(), False))
    cli.main(["run", "--force", "--echo"])
    assert "removed MCP server web2 from Cursor settings: the same as web" in capsys.readouterr().out
    assert json.loads(path.read_text())["mcpServers"] == {"web": web}


def test_a_copy_that_could_not_be_removed_is_still_warned_about(upkeep, monkeypatch, capsys):
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)    # the skills lock is in ~/.agents
    package(upkeep.home, "someone/skills", ["grilling"])
    loose_copy(upkeep.home, "grilling")

    def refuse(path, *args, **kwargs):
        raise PermissionError("not allowed")

    monkeypatch.setattr(duplicates.system, "remove_tree", refuse)
    monkeypatch.setattr(test_pending_cli.notify, "deliver", lambda *args: (set(), False))
    cli.main(["run", "--force", "--echo"])
    output = capsys.readouterr().out
    assert "could not remove" in output
    assert "Codex loads grilling more than once" in output
    assert "no tool loads a skill twice" not in output


def test_an_unreadable_file_leaves_the_copy_alone_instead_of_failing(tmp_path, monkeypatch):
    package(tmp_path, "someone/skills", ["grilling"])
    loose_copy(tmp_path, "grilling")
    for folder in (".agents/skills/grilling", ".codex/skills/grilling-copy"):
        (tmp_path / folder / "notes.txt").write_text("same")
    read_bytes = Path.read_bytes

    def unreadable(self):
        if self.name == "notes.txt":
            raise PermissionError(13, "Permission denied", str(self))
        return read_bytes(self)
    monkeypatch.setattr(Path, "read_bytes", unreadable)
    assert duplicates.removable(tmp_path, "claude") == []    # two unreadable copies never count as identical
