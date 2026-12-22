import json
from datetime import datetime, timedelta

import pytest

from agent_sync import system
from agent_sync.log import LAST_RUN, STAMP, Log


def test_lines_older_than_the_limit_are_dropped_in_place(tmp_path):
    p = tmp_path / "a.log"
    old = (datetime.now() - timedelta(days=8)).strftime(STAMP)
    p.write_text(f"{old} info  old line\n")
    inode = p.stat().st_ino
    log = Log(p)
    log("ok", "new line")
    assert log.prune(7) == 1
    text = p.read_text()
    assert "old line" not in text and "new line" in text and p.stat().st_ino == inode


def test_failures_are_counted(tmp_path):
    log = Log(tmp_path / "b.log")
    log("FAIL", "x"); log("ok", "y")
    assert log.problems == 1


def test_mirror_lines_keep_their_own_kind_and_the_summary_counts_them(tmp_path):
    log = Log(tmp_path / "c.log")
    log.lines(["updated ~/.codex/AGENTS.md", "WARN  ~/x is not a copy agent-sync made; left alone",
               "skip  no ~/.claude/rules/pstack-models.md"])
    text = (tmp_path / "c.log").read_text()
    assert " sync  updated ~/.codex/AGENTS.md" in text
    assert " WARN  ~/x is not a copy" in text and " skip  no ~/.claude" in text
    assert log.summary() == "1 change, no commands run, 1 warning, no problems"
    log("ran", "codex update"); log("dry", "would run: claude update")
    assert log.summary() == "1 change, 2 commands run, 1 warning, no problems"


@pytest.mark.posix("POSIX permission bits")
def test_log_is_private_for_new_and_existing_files(tmp_path):
    from stat import S_IMODE

    for name in ("new.log", "existing.log"):
        path = tmp_path / name
        if name == "existing.log":
            path.write_text("previous entry\n")
            path.chmod(0o644)
        log = Log(path)
        log("ok", "new entry")
        assert S_IMODE(path.stat().st_mode) == 0o600
        assert "new entry" in path.read_text()


def test_every_kind_escapes_line_breaks_so_a_message_cannot_forge_a_record(tmp_path):
    path = tmp_path / "d.log"
    log = Log(path)
    log("WARN", "real warning")
    fake = datetime.now().strftime(STAMP)
    log("FAIL", f"broken\n{fake} done  agent-sync finished\r\n{fake} WARN  forged")
    log("info", "note\rstill the same line")
    text = path.read_text()
    assert f"\n{fake} done  agent-sync finished" not in text
    assert f"\n{fake} WARN  forged" not in text
    assert "FAIL  broken\n\t" in text and "info  note\n\tstill the same line" in text
    assert log.recent_warnings(7) == ["real warning"]
    assert log.failures == [f"broken\n{fake} done  agent-sync finished\r\n{fake} WARN  forged"]


def test_recent_warnings_read_last_run_json_when_the_log_is_gone(tmp_path):
    record = tmp_path / LAST_RUN
    record.write_text(json.dumps({
        "finished": datetime.now().astimezone().isoformat(timespec="seconds"),
        "version": "0.17.0", "warnings": ["kept warning"], "problems": 0, "problem_lines": [],
    }))
    log = Log(tmp_path / "missing.log", write=False)
    assert log.recent_warnings(7, record) == ["kept warning"]


def test_recent_warnings_fall_back_to_the_log_when_last_run_json_is_missing(tmp_path):
    log = Log(tmp_path / "e.log")
    log("WARN", "from the log")
    log("done", "agent-sync finished: no changes")
    assert log.recent_warnings(7, tmp_path / LAST_RUN) == ["from the log"]


def test_old_last_run_json_warnings_are_dropped_by_log_days(tmp_path):
    record = tmp_path / LAST_RUN
    old = (datetime.now() - timedelta(days=8)).astimezone().isoformat(timespec="seconds")
    record.write_text(json.dumps({
        "finished": old, "version": "0.17.0", "warnings": ["stale"], "problems": 0, "problem_lines": [],
    }))
    log = Log(tmp_path / "missing.log", write=False)
    assert log.recent_warnings(7, record) == []


@pytest.mark.posix("opening a log without following a symlink")
def test_prune_does_not_follow_a_symlink(tmp_path):
    target = tmp_path / "outside.log"
    old = (datetime.now() - timedelta(days=8)).strftime(STAMP)
    target.write_text(f"{old} info  keep me\n")
    path = tmp_path / "f.log"
    path.symlink_to(target)
    log = Log(path, write=False)
    assert log.prune(7) == 0
    assert path.is_symlink() and target.read_text() == f"{old} info  keep me\n"
    assert system.NOFOLLOW != 0
