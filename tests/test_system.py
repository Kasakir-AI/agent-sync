"""agent_sync.system: the OS differences, each tested on the system that has it."""
import os
import sys
from pathlib import Path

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


def test_a_program_in_the_current_folder_is_never_found(tmp_path, monkeypatch):
    """Windows looks in the current folder before PATH (shutil.which too, on every Python agent-sync runs on); a
    git.exe left in the folder agent-sync starts in must never run in place of the one on PATH."""
    planted, real = tmp_path / "planted", tmp_path / "real"
    planted.mkdir()
    real.mkdir()
    name = "agent-sync-probe.exe" if sys.platform == "win32" else "agent-sync-probe"
    for folder in (planted, real):
        (folder / name).write_bytes(b"MZ")
        (folder / name).chmod(0o755)
    monkeypatch.chdir(planted)
    assert system.which("agent-sync-probe", path=str(tmp_path / "empty")) is None
    assert os.path.normcase(system.which("agent-sync-probe", path=str(real))) == os.path.normcase(real / name)
    assert system.which(os.path.join(os.curdir, name)) is not None     # asked for by its path
    # a `.` in PATH hides nothing found later
    assert system.which("agent-sync-probe", path=os.pathsep.join([os.curdir, str(real)])) is not None


def test_agent_sync_looks_programs_up_only_through_system_which():
    """shutil.which looks in the current folder first on Windows; system.which is the one lookup that doesn't."""
    root = Path(system.__file__).parent
    raw = [p.name for p in sorted(root.glob("*.py")) if p.name != "system.py" and "shutil.which(" in p.read_text()]
    assert raw == []



def test_agent_sync_removes_folders_only_through_system_remove_tree():
    """shutil.rmtree fails on Windows at a read-only file, as in a git clone; system.remove_tree removes it."""
    root = Path(system.__file__).parent
    raw = [p.name for p in sorted(root.glob("*.py")) if p.name != "system.py" and "shutil.rmtree(" in p.read_text()]
    assert raw == []


def test_private_folders_take_their_mode_from_system():
    """mkdir(mode=0o700) on Windows (Python 3.13+) makes a folder an administrator's program created unreadable to the
    account's own programs; system.PRIVATE_MODE is 0o700 everywhere else. The launchd setup is macOS-only."""
    root = Path(system.__file__).parent
    raw = [p.name for p in sorted(root.glob("*.py"))
           if p.name not in ("system.py", "schedule.py") and "mkdir(mode=0o700" in p.read_text()]
    assert raw == []
    assert system.PRIVATE_MODE == (0o777 if system.WINDOWS else 0o700)


def test_a_folder_with_read_only_files_is_removed(tmp_path):
    (tmp_path / "clone/.git/objects").mkdir(parents=True)
    packed = tmp_path / "clone/.git/objects/pack-1.pack"
    packed.write_text("x")
    packed.chmod(0o444)
    system.remove_tree(tmp_path / "clone")
    assert not (tmp_path / "clone").exists()


@pytest.mark.parametrize("windows", [True, False])
def test_removing_a_missing_folder_can_ignore_the_error(tmp_path, monkeypatch, windows):
    monkeypatch.setattr(system, "WINDOWS", windows)
    system.remove_tree(tmp_path / "missing", ignore_errors=True)
    with pytest.raises(FileNotFoundError):
        system.remove_tree(tmp_path / "missing")


@windows
def test_a_folder_link_falls_back_to_a_junction_without_developer_mode(tmp_path, monkeypatch):
    (tmp_path / "target").mkdir()

    def refused(*args, **kwargs):
        raise OSError(None, "A required privilege is not held by the client", None, 1314)

    monkeypatch.setattr(system.os, "symlink", refused)
    system.make_link(str(tmp_path / "target"), tmp_path / "link")
    assert system.is_junction(tmp_path / "link")
    assert system.readlink(tmp_path / "link") == str(tmp_path / "target")


@windows
def test_a_junction_is_backed_up_as_a_link(tmp_path):
    """npx skills links a skill folder with a junction on Windows; the backup keeps the link, and never copies
    what it leads to or fails on it."""
    home = tmp_path / "home"
    skills = home / ".claude/skills"
    skills.mkdir(parents=True)
    target = home / ".agents/skills/demo"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("demo")
    junction(skills / "demo", target)
    folder = tmp_path / "backup"
    backups.copy(skills / "demo", home, folder)
    saved = folder / ".claude/skills/demo"
    assert system.is_link(saved) and system.readlink(saved) == str(target)


@pytest.mark.parametrize("name", ["a/b", "..", "-flag", "a b"])
def test_an_id_that_is_not_one_name_is_refused(name):
    from agent_sync import tools
    assert not tools.safe_id(name)


@windows
@pytest.mark.parametrize("name", ["a\\b", "C:outside", "..\\up"])
def test_an_id_with_a_windows_separator_or_drive_is_refused(name):
    from agent_sync import tools
    assert not tools.safe_id(name)


@windows
def test_a_junction_in_a_backup_is_never_walked_through_when_unchanged_copies_are_dropped(tmp_path):
    """A run drops backup copies equal to the live files. A junction saved in a backup leads to the live skill
    folder; walking through it would compare each live file with itself and delete it."""
    home = tmp_path / "home"
    target = home / ".agents/skills/demo"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text("demo")
    junction_path = home / ".claude/skills/demo"
    junction_path.parent.mkdir(parents=True)
    junction(junction_path, target)
    with backups.during(home, tmp_path / "state"):
        backups.save(junction_path)
    assert (target / "SKILL.md").read_text() == "demo"
    assert system.is_link(junction_path)


@windows
def test_replace_puts_a_junction_over_a_junction(tmp_path):
    for name in ("old", "new"):
        (tmp_path / name).mkdir()
    junction(tmp_path / "link", tmp_path / "old")
    junction(tmp_path / "staged", tmp_path / "new")
    system.replace(tmp_path / "staged", tmp_path / "link")
    assert system.readlink(tmp_path / "link") == str(tmp_path / "new")
    assert not (tmp_path / ".link.agent-sync-aside").exists() and (tmp_path / "old").is_dir()
