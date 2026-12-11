import json
import os
import shlex
import subprocess
import sys
import time
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import pytest

from agent_sync import cli, notify, pending, schedule
from agent_sync.config import Config, load
from agent_sync.locking import run_lock
from agent_sync.log import ACK_AGE, Log
from tests.test_notify import available, inbox, on_system


@pytest.fixture
def upkeep(tmp_path, monkeypatch):
    cfg = Config(home=tmp_path, skill_packages=[], mirror_skills=False, mirror_roles=False, mirror_mcp=False,
                 update_plugins=False, update_clis=False, update_mcp_programs=False, update_self=False,
                 fix_duplicates=True)
    monkeypatch.setattr(cli, "load", lambda: cfg)
    monkeypatch.setattr(cli, "online", lambda: True)
    monkeypatch.setattr(cli.membership, "available", lambda cfg: {})
    monkeypatch.setattr(cli.tools, "skills", lambda *args: (0, "test"))
    return cfg


def test_pending_command_lists_approves_keeps_and_acknowledges(upkeep, capsys):
    cfg = upkeep
    state = cfg.state_dir / pending.FILENAME
    log = Log(cfg.log_file)
    warning = 'something changed\nCheck the next line, too.'
    log("WARN", warning)
    with pending.during(cfg.state_dir, [], log, False, now=time.time()):
        for key in ("skill:approve", "plugin:codex:keep"):
            assert not pending.due(key, f"example {key}")

    assert cli.main(["pending"]) == 0
    output = capsys.readouterr().out
    assert "skill:approve | example skill:approve | since " in output
    assert "plugin:codex:keep | example plugin:codex:keep | since " in output
    assert output.count("approved no") == 2
    assert warning in output

    assert cli.main(["pending", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [(item["key"], item["what"], item["approved"]) for item in data["removals"]] == [
        ("plugin:codex:keep", "example plugin:codex:keep", False), ("skill:approve", "example skill:approve", False)]
    assert all(abs(datetime.fromisoformat(item["since"]).timestamp() - time.time()) < 60 for item in data["removals"])
    assert data["memory_sharing"] is None and warning in data["warnings"]

    before = state.read_bytes()
    for edit in (["--approve", "skill:approve"], ["--keep", "plugin:codex:keep"], ["--ack"]):
        assert cli.main(["pending", "--json", *edit]) == 2
        captured = capsys.readouterr()
        assert captured.out == "" and "--json" in captured.err
    assert state.read_bytes() == before
    assert not (cfg.state_dir / "acknowledged-warnings.json").exists()

    assert cli.main(["pending", "--approve", "skill:approve", "missing", "--ack"]) == 1
    assert "Unknown pending removal key(s): missing" in capsys.readouterr().err
    assert state.read_bytes() == before
    assert not (cfg.state_dir / "acknowledged-warnings.json").exists()
    assert cli.main(["pending", "--keep", "unknown"]) == 1

    assert cli.main(["pending", "--approve", "skill:approve", "--keep", "plugin:codex:keep", "--ack"]) == 0
    assert load(home=cfg.home).keep_installed == ["plugin:codex:keep"]
    assert cli.main(["pending"]) == 0
    output = capsys.readouterr().out
    assert "skill:approve" in output and "approved yes" in output
    assert "plugin:codex:keep" not in output and warning not in output
    assert json.loads(state.read_text())["skill:approve"]["approved"] is True
    stored = json.loads((cfg.state_dir / "acknowledged-warnings.json").read_text())
    assert sha256(warning.encode()).hexdigest() in stored
    assert all(time.time() - 60 < stamp <= time.time() for stamp in stored.values())


@pytest.fixture
def removable_items(upkeep, monkeypatch):
    paths = {f"skill:{name}": upkeep.home / name for name in ("first", "second")}
    for path in paths.values():
        path.touch()

    def remove(cfg, log, work, dry):
        for key, path in paths.items():
            if path.exists() and pending.due(key, f"example {path.name}") and not dry:
                path.unlink()
                pending.removed(key)

    monkeypatch.setattr(cli, "sync_packages", remove)
    return paths


@pytest.mark.parametrize("channel", ["terminal", "osascript", "zenity"])
def test_run_applies_choice_next_run_and_only_repeats_unacknowledged_warnings(
        channel, upkeep, removable_items, monkeypatch, capsys):
    original = "Settings differ"
    warning = [original]
    monkeypatch.setattr(cli, "log_review", lambda cfg, log: log("WARN", warning[0]))
    monkeypatch.setattr(notify, "in_terminal", lambda: channel == "terminal")
    monkeypatch.setattr(notify, "find_command", lambda name: name if channel == name else None)
    monkeypatch.setenv("DISPLAY", ":0")
    if channel != "terminal":
        on_system(monkeypatch, "darwin" if channel == "osascript" else "linux")

    prompts = []
    dialogs = []
    lock = upkeep.state_dir / "lock"

    def assert_locked():
        stale = time.time() - 7201
        os.utime(lock, (stale, stale))
        with run_lock(lock) as held:
            assert not held
            assert lock.is_dir()

    def while_asking():
        if channel == "terminal":
            assert_locked()
            return
        assert (upkeep.state_dir / "last-run").is_file()
        assert "done  agent-sync finished" in upkeep.log_file.read_text()
        with run_lock(lock) as held:
            assert held

    def answer(prompt):
        while_asking()
        prompts.append(prompt)
        return "y" if "example first" in prompt else ""

    def dialog(args, **_):
        while_asking()
        dialogs.append(args)
        if channel == "osascript":
            reply = "1\n" if "choose from list" in args[2] and any("example first" in a for a in args) else ""
            if "display alert" in args[2]:
                reply = "button returned:OK, gave up:false"
        else:
            reply = '"skill:first"\n' if "--list" in args else ""
        return subprocess.CompletedProcess(args, 0, stdout=reply)

    monkeypatch.setattr("builtins.input", answer)
    monkeypatch.setattr(notify.subprocess, "run", dialog)

    assert cli.main(["run", "--force"]) == 0
    assert all(path.exists() for path in removable_items.values())
    assert {key: item["approved"] for key, item in pending.load(upkeep.state_dir).items()} == {
        "skill:first": True, "skill:second": False,
    }
    first_output = capsys.readouterr().out + str(dialogs)
    assert original in first_output
    assert not lock.exists()
    dialogs.clear()
    prompts.clear()

    assert cli.main(["run", "--force"]) == 0
    assert not removable_items["skill:first"].exists() and removable_items["skill:second"].exists()
    assert list(pending.load(upkeep.state_dir)) == ["skill:second"]
    assert original not in capsys.readouterr().out + str(dialogs)
    assert not any("Press Enter" in prompt for prompt in prompts)
    dialogs.clear()

    warning[0] = "Different settings differ"
    assert cli.main(["run", "--force"]) == 0
    assert warning[0] in capsys.readouterr().out + str(dialogs)
    assert removable_items["skill:second"].exists()


def test_a_scheduled_run_never_waits_for_an_answer_at_its_console(upkeep, removable_items, monkeypatch):
    """The Task Scheduler task's hidden console looks like a terminal, but nobody can answer there."""
    monkeypatch.setattr(cli.schedule, "SCHEDULED", False)
    monkeypatch.setattr(notify.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(notify.sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(cli, "log_review", lambda cfg, log: log("WARN", "Settings differ"))
    prompts = []
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "")
    assert cli.main(["run", "--force"]) == 0
    assert "Remove example first? [y/N] " in prompts                  # started by hand in a terminal, it asks
    prompts.clear()
    assert cli.main(["run", "--force", "--scheduled"]) == 0
    assert prompts == []
    assert all(path.exists() for path in removable_items.values())
    assert not any(item["approved"] for item in pending.load(upkeep.state_dir).values())


def test_dry_run_prints_without_prompting_posting_or_writing(upkeep, removable_items, monkeypatch, capsys):
    def unexpected(*args, **kwargs):
        pytest.fail("dry run tried to notify")

    monkeypatch.setattr(notify, "find_command", unexpected)
    monkeypatch.setattr(notify, "deliver", unexpected)
    monkeypatch.setattr("builtins.input", unexpected)
    monkeypatch.setattr(cli, "log_review", lambda cfg, log: log("WARN", "Settings differ"))
    assert cli.main(["run", "--dry-run"]) == 0
    output = capsys.readouterr().out
    assert "Would ask: Remove example first? [y/N]" in output
    assert "Would ask: Remove example second? [y/N]" in output
    assert "Settings differ" in output and "Would ask: Press Enter" in output
    assert not upkeep.state_dir.exists()
    assert not upkeep.log_file.exists()
    assert all(path.exists() for path in removable_items.values())


def test_inbox_button_approves_one_item_for_the_next_run(upkeep, removable_items, monkeypatch):
    available(monkeypatch, "plannotator")
    processes = inbox(monkeypatch, {"result": {}}, {"result": {}})
    monkeypatch.setattr(notify, "in_terminal", lambda: False)

    assert cli.main(["run", "--force"]) == 0
    first = processes[0].messages[-1]["params"]["arguments"]["body"]
    commands = [shlex.split(line) for line in first.splitlines() if line.startswith("agent-sync pending")]
    approve_first = next(command for command in commands if command[-2:] == ["--approve", "skill:first"])
    assert cli.main(approve_first[1:]) == 0
    assert all(path.exists() for path in removable_items.values())
    assert not (upkeep.state_dir / "acknowledged-warnings.json").exists()

    assert cli.main(["run", "--force"]) == 0
    assert not removable_items["skill:first"].exists() and removable_items["skill:second"].exists()
    assert list(pending.load(upkeep.state_dir)) == ["skill:second"]


def test_expired_warning_acknowledgement_is_removed(upkeep, monkeypatch, capsys):
    state = upkeep.state_dir / "acknowledged-warnings.json"
    state.parent.mkdir(parents=True)
    warning = "Still relevant"
    digest = sha256(warning.encode()).hexdigest()
    state.write_text(json.dumps({digest: time.time() - ACK_AGE - 1}))
    monkeypatch.setattr(cli, "log_review", lambda cfg, log: log("WARN", warning))
    assert cli.main(["run", "--force", "--echo"]) == 0
    assert warning in capsys.readouterr().out
    assert json.loads(state.read_text()) == {}


def test_a_failing_step_is_logged_the_run_goes_on_and_pending_items_stay(upkeep, monkeypatch, capsys):
    cfg = upkeep
    cfg.mirror_roles = True
    cfg.mirror_memory = True
    with pending.during(cfg.state_dir, [], lambda *_: None, False, now=time.time()):
        assert not pending.due("memory:old.md", "memory copy old.md")

    def broken(*args, **kwargs):
        raise json.JSONDecodeError("bad", "{", 0)

    monkeypatch.setattr(cli.roles, "mirror", broken)
    monkeypatch.setattr(cli.memory, "mirror", broken)
    monkeypatch.setattr(cli.notify, "deliver", lambda *args: (set(), False))
    assert cli.main(["run", "--force", "--echo"]) == 1
    output = capsys.readouterr().out
    assert "FAIL  model roles: bad" in output
    assert (cfg.home / ".claude/settings.json").exists()             # the status line step still ran
    assert (cfg.state_dir / "last-run").exists()
    assert "memory:old.md" in pending.load(cfg.state_dir)            # its owner may not have run: kept

    monkeypatch.setattr(cli.roles, "mirror", lambda *args, **kwargs: [])
    monkeypatch.setattr(cli.memory, "mirror", lambda *args, **kwargs: [])
    assert cli.main(["run", "--force", "--echo"]) == 0
    assert "memory:old.md" not in pending.load(cfg.state_dir)        # a clean run asked nothing about it


def test_disabled_step_retains_approval_and_completed_owner_expires_it(upkeep, monkeypatch):
    cfg = upkeep
    key = "memory:old.md"
    old = cfg.home / "old.md"
    old.write_text("old")
    monkeypatch.setattr(notify, "deliver", lambda *args: (set(), False))

    def mirror(*args, **kwargs):
        if old.exists() and pending.due(key, "memory copy old.md"):
            old.unlink()
            pending.removed(key)
        return []

    monkeypatch.setattr(cli.memory, "mirror", mirror)
    cfg.mirror_memory = True
    assert cli.main(["run", "--force"]) == 0
    assert cli.main(["pending", "--approve", key]) == 0
    old.unlink()

    cfg.mirror_memory = None        # not chosen: no memory step runs (False now runs the opt-out cleanup)
    assert cli.main(["run", "--force"]) == 0
    assert pending.load(cfg.state_dir)[key]["approved"]

    cfg.mirror_memory = True
    monkeypatch.setattr(cli.tools, "extra_steps", lambda log, *args: log("FAIL", "unrelated failure"))
    assert cli.main(["run", "--force"]) == 1
    assert key not in pending.load(cfg.state_dir)
    old.write_text("new copy")
    assert cli.main(["run", "--force"]) == 1
    assert old.read_text() == "new copy"
    assert not pending.load(cfg.state_dir)[key]["approved"]


@pytest.mark.parametrize("delete_file", [False, True])
def test_malformed_mcp_file_preserves_only_its_own_stale_approval(upkeep, monkeypatch, delete_file):
    from tests.test_inventory import codex_plugin, write

    cfg = upkeep
    cfg.mirror_mcp = True
    cfg.status_line = False
    monkeypatch.setattr(notify, "deliver", lambda *args: (set(), False))
    url = "https://example.com/mcp"
    server = {"url": url}
    root = codex_plugin(cfg.home, "pack@remote", "1.0.0", remote=True)
    write(root, ".mcp.json", {"pack": server})
    write(cfg.home, ".cursor/plugins/local/pack/mcp.json", {"pack": server})
    codex_entry = f'[mcp_servers.pack]\nurl = "{url}"\n'
    codex_path = write(cfg.home, ".codex/config.toml", codex_entry)
    cursor_path = write(cfg.home, ".cursor/mcp.json", {"mcpServers": {"pack": server}})
    codex_key, cursor_key = "mcp:codex:pack", "mcp:cursor:pack"

    assert cli.main(["run", "--force"]) == 0
    assert cli.main(["pending", "--approve", codex_key, cursor_key]) == 0
    if delete_file:
        codex_path.unlink()
    else:
        codex_path.write_text("")
    cursor_path.write_text("{")

    assert cli.main(["run", "--force"]) == 1
    approvals = pending.load(cfg.state_dir)
    assert set(approvals) == {cursor_key}
    assert approvals[cursor_key]["approved"]

    codex_path.write_text(codex_entry)
    assert cli.main(["run", "--force"]) == 1
    assert codex_path.read_text() == codex_entry
    assert not pending.load(cfg.state_dir)[codex_key]["approved"]


def test_launcher_and_npm_cache_failures_leave_later_steps_running(upkeep, monkeypatch):
    upkeep.launcher = True
    upkeep.mirror_mcp = True
    monkeypatch.setattr(Config, "macos", property(lambda _: True))
    monkeypatch.setattr(schedule, "LAUNCHER", True)          # a system with a Desktop launcher, on any test machine

    def unavailable(*args):
        raise OSError("read-only filesystem")

    monkeypatch.setattr(cli.schedule, "refresh_launcher", unavailable)
    monkeypatch.setattr(cli.mcp, "NpmLookup", unavailable)
    monkeypatch.setattr(notify, "deliver", lambda *args: (set(), False))
    assert cli.main(["run", "--force"]) == 1
    log = upkeep.log_file.read_text()
    assert "FAIL  Desktop launcher: read-only filesystem" in log
    assert "FAIL  MCP versions: read-only filesystem" in log
    assert (upkeep.home / ".claude/settings.json").is_file()


def test_pending_lists_only_warnings_the_latest_run_still_gives(upkeep, capsys):
    log = Log(upkeep.log_file)
    log("WARN", "instructions are on hold until you approve or keep the deletion of 1 line(s)")
    log("WARN", "Codex loads plugin visualize twice")
    log("done", "agent-sync finished: 1 change")
    log("WARN", "Codex loads plugin visualize twice")
    log("done", "agent-sync finished: no changes")
    log("WARN", "a warning after the last run")

    assert cli.main(["pending"]) == 0
    output = capsys.readouterr().out
    assert "on hold" not in output
    assert "Codex loads plugin visualize twice" in output and "a warning after the last run" in output


def test_a_failed_check_keeps_the_warnings_it_could_not_repeat(upkeep, capsys):
    log = Log(upkeep.log_file)
    log("WARN", "instructions are on hold until you approve or keep the deletion of 1 line(s)")
    log("done", "agent-sync finished: 1 change")
    log("FAIL", "instructions: could not read a file")
    log("done", "agent-sync finished: no changes, 1 problem")

    assert cli.main(["pending"]) == 0
    assert "on hold" in capsys.readouterr().out


def test_a_later_failed_run_does_not_bring_back_a_cleared_warning(upkeep, capsys):
    log = Log(upkeep.log_file)
    log("WARN", "instructions are on hold until you approve or keep the deletion of 1 line(s)")
    log("done", "agent-sync finished: 1 change")
    log("done", "agent-sync finished: no changes")
    log("FAIL", "plugins: could not update")
    log("done", "agent-sync finished: no changes, 1 problem")

    assert cli.main(["pending"]) == 0
    assert "on hold" not in capsys.readouterr().out


def test_run_lock_recovers_a_recent_abandoned_lock(tmp_path):
    lock = tmp_path / "state/lock"
    lock.mkdir(parents=True)
    with run_lock(lock) as held:
        assert held and lock.is_dir()
    assert not lock.exists()


HOLD_LOCK = """import sys, time
from pathlib import Path
from agent_sync.locking import run_lock
with run_lock(Path(sys.argv[1])) as held:
    print(held, flush=True)
    time.sleep(60)
"""


def test_pending_edits_wait_for_a_run_in_another_process_but_not_for_a_killed_one(upkeep, capsys):
    lock = upkeep.state_dir / "lock"
    with subprocess.Popen([sys.executable, "-c", HOLD_LOCK, str(lock)], stdout=subprocess.PIPE, encoding="utf-8",
                          errors="replace", cwd=Path(__file__).resolve().parents[1]) as holder:
        try:
            assert holder.stdout.readline() == "True\n"
            assert cli.main(["pending", "--ack"]) == 1
            assert "another agent-sync run is in progress" in capsys.readouterr().err
        finally:
            holder.kill()
    assert cli.main(["pending", "--ack"]) == 0
    assert not lock.exists()


@pytest.mark.posix("POSIX permission bits")
def test_run_lock_tightens_existing_state_files(tmp_path):
    from stat import S_IMODE

    state = tmp_path / "state"
    state.mkdir(mode=0o755)
    review = state / "review"
    review.mkdir(mode=0o755)
    baseline = review / "baselines.json"
    baseline.write_text("{}\n")
    baseline.chmod(0o644)
    outside = tmp_path / "outside"
    outside.touch(mode=0o644)
    (state / "link").symlink_to(outside)
    with run_lock(state / "lock") as held:
        assert held
        assert S_IMODE(state.stat().st_mode) == 0o700
        assert S_IMODE(review.stat().st_mode) == 0o700
        assert S_IMODE(baseline.stat().st_mode) == 0o600
        assert S_IMODE(outside.stat().st_mode) == 0o644


def test_a_run_finishes_before_the_window_and_does_not_open_a_second_one(
        upkeep, removable_items, monkeypatch):
    monkeypatch.setattr(notify, "in_terminal", lambda: False)
    monkeypatch.setattr(notify, "find_command", lambda name: name if name == "osascript" else None)
    monkeypatch.setattr(cli, "log_review", lambda cfg, log: log("FAIL", "example problem"))
    on_system(monkeypatch, "darwin")
    calls = []

    def dialog(args, **_):
        calls.append(args)
        if len(calls) == 1:
            assert (upkeep.state_dir / "last-run").is_file()
            text = upkeep.log_file.read_text()
            assert text.count("done  agent-sync finished") == 1
            assert "1 problem" in text.split("done  agent-sync finished")[-1]
            with run_lock(upkeep.state_dir / "lock") as held:
                assert held
            assert cli.main(["run", "--force"]) == 1
            return subprocess.CompletedProcess(args, 0, stdout="")
        if len(calls) == 2:
            return subprocess.CompletedProcess(args, 0, stdout="button returned:OK, gave up:false")
        return subprocess.CompletedProcess(args, 0, stdout="")

    monkeypatch.setattr(notify.subprocess, "run", dialog)
    assert cli.main(["run", "--force"]) == 1
    assert len(calls) == 2
    assert "a question is already waiting for an answer" in upkeep.log_file.read_text()
    assert json.loads((upkeep.state_dir / "acknowledged-warnings.json").read_text())


def test_an_acknowledged_duplicate_stays_quiet_until_its_sources_change(upkeep, monkeypatch):
    skill = ["Codex loads visualize more than once, from Codex plugin visualize@openai-bundled; "
             "Codex plugin visualize@openai-curated-remote"]
    plugin = ["Codex loads plugin visualize twice: visualize@openai-bundled 1.0.130, "
              "visualize@openai-curated-remote 1.0.109"]
    monkeypatch.setattr(cli.duplicates, "report", lambda *args, **kwargs: list(skill))
    monkeypatch.setattr(cli.plugins, "twice", lambda *args, **kwargs: list(plugin))
    monkeypatch.setattr(notify, "deliver", lambda *args: (set(), False))

    assert cli.main(["run", "--force"]) == 0
    assert cli.main(["pending", "--ack"]) == 0
    plugin[0] = plugin[0].replace("1.0.130", "9.9.9").replace("1.0.109", "8.8.8")
    assert cli.main(["run", "--force"]) == 0
    text = upkeep.log_file.read_text()
    assert "info  Codex loads plugin visualize twice: visualize@openai-bundled 9.9.9, " \
           "visualize@openai-curated-remote 8.8.8" in text
    assert "info  Codex loads visualize more than once, from Codex plugin visualize@openai-bundled; " \
           "Codex plugin visualize@openai-curated-remote" in text
    assert text.count("WARN  Codex loads") == 2

    skill[0] += "; Codex plugin visualize@extra"
    assert cli.main(["run", "--force"]) == 0
    text = upkeep.log_file.read_text()
    assert "WARN  Codex loads visualize more than once, from Codex plugin visualize@openai-bundled; " \
           "Codex plugin visualize@openai-curated-remote; Codex plugin visualize@extra" in text
    assert text.count("WARN  Codex loads plugin visualize twice") == 1


def test_an_acknowledged_duplicate_stays_a_note_past_the_ack_age(upkeep, monkeypatch):
    from agent_sync import log as ack_log

    line = ("Codex loads visualize more than once, from Codex plugin visualize@openai-bundled; "
            "Codex plugin visualize@openai-curated-remote")
    monkeypatch.setattr(cli.duplicates, "report", lambda *args, **kwargs: [line])
    monkeypatch.setattr(cli.plugins, "twice", lambda *args, **kwargs: [])
    monkeypatch.setattr(notify, "deliver", lambda *args: (set(), False))

    assert cli.main(["run", "--force"]) == 0
    assert cli.main(["pending", "--ack"]) == 0
    path = upkeep.state_dir / "acknowledged-warnings.json"
    stored = json.loads(path.read_text())
    key = ack_log.WarningAcks.key(line)
    aged = time.time() - ACK_AGE + 60
    stored[key] = aged
    path.write_text(json.dumps(stored))

    assert cli.main(["run", "--force", "--dry-run"]) == 0
    assert json.loads(path.read_text())[key] == aged

    assert cli.main(["run", "--force"]) == 0
    refreshed = json.loads(path.read_text())[key]
    assert refreshed > aged + 60
    text = upkeep.log_file.read_text()
    assert f"info  {line}" in text
    assert text.count(f"WARN  {line}") == 1

    later = time.time() + ACK_AGE - 30
    monkeypatch.setattr(ack_log.time, "time", lambda: later)
    assert cli.main(["run", "--force"]) == 0
    text = upkeep.log_file.read_text()
    last = text.split("done  agent-sync finished")[-2]
    assert f"info  {line}" in last and f"WARN  {line}" not in last
    assert text.count(f"WARN  {line}") == 1
    assert json.loads(path.read_text())[key] >= later - 1
