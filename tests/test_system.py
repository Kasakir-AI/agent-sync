"""agent_sync.system: the OS differences, each tested on the system that has it."""
import os
import sys

import pytest

from agent_sync import backups, cleanup, system

windows = pytest.mark.windows("a Windows difference")


def junction(link, target):
    import _winapi
    _winapi.CreateJunction(str(target), str(link))


def test_a_symbolic_link_is_a_link_and_a_folder_is_not(tmp_path):
    (tmp_path / "folder").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "folder", target_is_directory=True)
    assert system.is_link(tmp_path / "link") and not system.is_link(tmp_path / "folder")
    assert not system.is_link(tmp_path / "missing")
    assert system.readlink(tmp_path / "link") == str(tmp_path / "folder")


@windows
def test_a_junction_is_a_link(tmp_path):
    (tmp_path / "target").mkdir()
    junction(tmp_path / "junction", tmp_path / "target")
    assert not (tmp_path / "junction").is_symlink()            # what Path says, and why system.is_link exists
    assert system.is_link(tmp_path / "junction")
    assert system.readlink(tmp_path / "junction") == str(tmp_path / "target")


@windows
def test_junctions_are_never_walked_into_or_pruned(tmp_path):
    """A junction among agent-sync's backups or package checkouts is skipped like a symbolic link: it isn't
    counted, walked into or deleted, and what it leads to stays."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("not agent-sync's")
    root = tmp_path / "backups"
    (root / "run-20200101-000000").mkdir(parents=True)
    junction(root / "run-20200101-000001", outside)
    warned = []
    entries = backups.folder_entries(root, warned.append)
    assert [path.name for path, _, _ in entries] == ["run-20200101-000000"]
    assert warned == [f"skipped symlink {root / 'run-20200101-000001'}"]
    # listed as one link, as a symbolic link is, and nothing behind it
    assert backups.saved_files(root) == [root / "run-20200101-000001"]
    assert sorted(system.tree(root)) == [root / "run-20200101-000000", root / "run-20200101-000001"]

    packages = tmp_path / "packages"
    packages.mkdir()
    checkout = packages / cleanup.checkout_name("someone/skills")
    junction(checkout, outside)
    logged = []
    cleanup.prune_packages(packages, [], dry=False, log=lambda kind, message: logged.append((kind, message)))
    assert logged == [("WARN", f"skipped symlink {checkout}")]
    assert (outside / "keep.txt").read_text() == "not agent-sync's"


@windows
def test_a_copied_skill_leaves_a_junction_out(tmp_path):
    from agent_sync import skills

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "big.bin").write_bytes(b"x")
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: demo\n---\n")
    junction(skill / "data", outside)
    before = skills.tree_digest(skill)
    (outside / "big.bin").write_bytes(b"changed")
    assert skills.tree_digest(skill) == before          # what the junction leads to isn't part of the skill
    skills.copy_entry(skill, tmp_path / "copy")
    assert sorted(path.name for path in (tmp_path / "copy").iterdir()) == ["SKILL.md"]


@windows
def test_readlink_drops_the_prefix_windows_stores(monkeypatch, tmp_path):
    answers = {"a": "\\\\?\\C:\\Users\\me\\x", "b": "\\??\\C:\\Users\\me\\y", "c": "\\\\?\\UNC\\server\\share\\z",
               "d": "relative\\w"}
    monkeypatch.setattr(os, "readlink", lambda path: answers[os.fspath(path)])
    assert [system.readlink(name) for name in "abcd"] == [
        "C:\\Users\\me\\x", "C:\\Users\\me\\y", "\\\\server\\share\\z", "relative\\w"]


@windows
def test_replace_waits_for_a_file_another_program_holds(monkeypatch, tmp_path):
    source, target = tmp_path / "new", tmp_path / "settings.json"
    source.write_text("new")
    target.write_text("old")
    calls, replace = [], os.replace

    def busy_twice(a, b):
        calls.append(a)
        if len(calls) <= 2:
            raise PermissionError(5, "Access is denied")
        replace(a, b)

    monkeypatch.setattr(os, "replace", busy_twice)
    monkeypatch.setattr(system, "REPLACE_WAITS", (0, 0, 0))
    system.replace(source, target)
    assert target.read_text() == "new" and len(calls) == 3


@windows
def test_replace_gives_up_on_a_file_that_stays_held(monkeypatch, tmp_path):
    monkeypatch.setattr(os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError(5, "Access is denied")))
    monkeypatch.setattr(system, "REPLACE_WAITS", (0, 0))
    with pytest.raises(PermissionError):
        system.replace(tmp_path / "a", tmp_path / "b")


@windows
def test_a_status_line_command_reads_the_same_in_git_bash_powershell_and_cmd(tmp_path):
    exe = tmp_path / "Program Files" / "agent-sync-statusline.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    line = system.shell_command([str(exe), "claude"])
    program, tool = line.rsplit(" ", 1)
    assert tool == "claude" and " " not in program and "\\" not in program and '"' not in program
    assert program.lower().endswith("/agent-sync-statusline.exe")
    assert os.path.samefile(program, exe)                       # the short name leads to the same file
    assert system.split_command(line) == [program, "claude"]
    assert system.shell_command(["C:\\gone dir\\x.exe", "a b"]) == '"C:/gone dir/x.exe" "a b"'
    assert system.split_command('"C:/gone dir/x.exe" "a b"') == ["C:/gone dir/x.exe", "a b"]


@pytest.mark.parametrize(("name", "windows_name"), [
    ("node.exe", "node"), ("Node.EXE", "node"), ("npx.CMD", "npx"), ("claude", "claude"), ("server.js", "server.js"),
    ("python3.13", "python3.13")])
def test_program_names(name, windows_name):
    assert system.program_name(name) == (windows_name if sys.platform == "win32" else name)


@pytest.mark.parametrize(("text", "posix", "win"), [
    ("/usr/bin/node", True, False), ("C:\\tools\\node.exe", False, True), ("C:/tools/node.exe", False, True),
    ("relative/path", False, False), ("~/x", False, False)])
def test_absolute_paths(text, posix, win):
    assert system.absolute(text) == (win if sys.platform == "win32" else posix)


@pytest.mark.windows("Windows refuses to overwrite or delete a running program, but lets it be renamed")
def test_a_program_is_set_aside_beside_an_old_copy_that_still_runs(tmp_path):
    program = tmp_path / "agent-sync.exe"
    program.write_text("running")
    (tmp_path / "agent-sync.exe.old").write_text("left by agent-sync 0.10.1")
    running = tmp_path / "agent-sync.exe.old.1"
    running.write_text("still runs a status line")
    with running.open("rb"):                    # an open file can't be deleted, as a running program can't
        moved = system.set_aside([program])
    assert moved == [(program, tmp_path / "agent-sync.exe.old.2")]
    assert sorted(path.name for path in tmp_path.iterdir()) == ["agent-sync.exe.old.1", "agent-sync.exe.old.2"]
    system.put_back(moved)                      # the install failed
    assert program.read_text() == "running"
    assert system.set_aside([program]) == [(program, tmp_path / "agent-sync.exe.old.1")]
    assert sorted(path.name for path in tmp_path.iterdir()) == ["agent-sync.exe.old.1"]
