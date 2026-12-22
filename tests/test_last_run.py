import json
from datetime import datetime
from pathlib import Path

import pytest

from agent_sync import cli, notify
from agent_sync.config import Config
from agent_sync.log import LAST_RUN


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


def test_state_dir_ignores_a_relative_xdg_state_home(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", "relative-state")
    assert Config(home=tmp_path).state_dir == tmp_path / ".local/state/agent-sync"
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    assert Config(home=tmp_path).state_dir == tmp_path / "state" / "agent-sync"


def test_a_deleted_log_still_lists_warnings_from_last_run(upkeep, monkeypatch, capsys):
    monkeypatch.setattr(cli, "log_review", lambda cfg, log: log("WARN", "Settings differ"))
    monkeypatch.setattr(notify, "deliver", lambda *args: (set(), False))
    assert cli.main(["run", "--force"]) == 0
    record = json.loads((upkeep.state_dir / LAST_RUN).read_text())
    assert record["warnings"] == ["Settings differ"]
    assert record["problems"] == 0 and record["problem_lines"] == []
    assert record["version"] and datetime.fromisoformat(record["finished"])
    upkeep.log_file.unlink()

    assert cli.main(["pending"]) == 0
    output = capsys.readouterr().out
    assert "Settings differ" in output
    assert f"log missing (expected at {upkeep.log_file})" in output

    assert cli.main(["pending", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert "Settings differ" in data["warnings"]
    assert data["log_missing"] is True and data["run_recorded"] is True
    assert data["log"] == str(upkeep.log_file)
    assert f"log missing (expected at {upkeep.log_file})" in data["notes"]

    assert cli.main(["status"]) == 0
    status_text = capsys.readouterr().out
    assert "Settings differ" in status_text
    assert f"log missing (expected at {upkeep.log_file})" in status_text

    assert cli.main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert "Settings differ" in status["recent_warnings"]
    assert status["log_missing"] is True and status["run_recorded"] is True


def test_missing_last_run_json_falls_back_to_the_log(upkeep, capsys):
    from agent_sync.log import Log

    log = Log(upkeep.log_file)
    log("WARN", "from the log")
    log("done", "agent-sync finished: no changes")
    assert not (upkeep.state_dir / LAST_RUN).exists()
    assert cli.main(["pending"]) == 0
    assert "from the log" in capsys.readouterr().out


def test_pending_and_status_say_when_the_log_and_run_are_missing(upkeep, capsys):
    assert cli.main(["pending"]) == 0
    output = capsys.readouterr().out
    assert f"log missing (expected at {upkeep.log_file})" in output
    assert "no run has been recorded" in output
    assert "Unacknowledged recent warnings\n  None" not in output

    assert cli.main(["pending", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["warnings"] == [] and data["log_missing"] is True and data["run_recorded"] is False
    assert data["notes"] == [f"log missing (expected at {upkeep.log_file})", "no run has been recorded"]

    assert cli.main(["status"]) == 0
    status_text = capsys.readouterr().out
    assert f"log missing (expected at {upkeep.log_file})" in status_text
    assert "no run has been recorded" in status_text

    assert cli.main(["status", "--json"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["last_run"] is None and status["log_missing"] is True and status["run_recorded"] is False
    assert status["notes"] == data["notes"]


def test_a_dry_run_writes_no_last_run_json(upkeep, monkeypatch, capsys):
    monkeypatch.setattr(notify, "deliver", lambda *args: (set(), False))
    assert cli.main(["run", "--dry-run"]) == 0
    capsys.readouterr()
    assert not (upkeep.state_dir / LAST_RUN).exists()
    assert not (upkeep.state_dir / "last-run").exists()


def test_a_real_run_records_problem_lines(upkeep, monkeypatch):
    monkeypatch.setattr(cli, "log_review", lambda cfg, log: log("FAIL", "example problem"))
    monkeypatch.setattr(notify, "deliver", lambda *args: (set(), False))
    assert cli.main(["run", "--force"]) == 1
    record = json.loads((upkeep.state_dir / LAST_RUN).read_text())
    assert record["problems"] >= 1
    assert "example problem" in record["problem_lines"]


@pytest.mark.posix("refusing to update a last-run stamp through a symlink")
def test_upkeep_refuses_a_symlinked_last_run_stamp(upkeep, monkeypatch, tmp_path):
    target = tmp_path / "outside-stamp"
    target.write_text("keep")
    upkeep.state_dir.mkdir(parents=True, exist_ok=True)
    stamp = upkeep.state_dir / "last-run"
    stamp.symlink_to(target)
    before = target.stat().st_mtime
    monkeypatch.setattr(notify, "deliver", lambda *args: (set(), False))
    assert cli.main(["run", "--force"]) == 0
    assert stamp.is_symlink() and target.read_text() == "keep"
    assert target.stat().st_mtime == before
    assert (upkeep.state_dir / LAST_RUN).is_file()
    assert "skipped symlink" in upkeep.log_file.read_text()


@pytest.mark.parametrize("by_fd", [True, False])
def test_the_run_stamp_is_touched_where_utime_takes_a_path_only(tmp_path, monkeypatch, by_fd):
    """Windows sets file times by path only (os.utime is not in os.supports_fd there)."""
    stamp = tmp_path / "last-run"
    stamp.touch()
    os_ = cli.os
    old = 1_000_000_000
    os_.utime(stamp, (old, old))
    supported = set(os_.supports_fd) if by_fd else set(os_.supports_fd) - {os_.utime}
    monkeypatch.setattr(os_, "supports_fd", supported)
    cli.touch_stamp(stamp, lambda *args: None)
    assert stamp.stat().st_mtime > old


@pytest.mark.parametrize("notify_on", [True, False])
def test_a_deferred_question_left_unanswered_keeps_its_warning_once(tmp_path, monkeypatch, notify_on):
    cfg = Config(home=tmp_path, notify=notify_on)
    lines = []
    monkeypatch.setattr(notify, "ask", lambda cfg, log, choice: None)
    monkeypatch.setattr(notify, "ask_in_inbox", lambda *args: None)
    waiting = ("WARN", "Removing exact duplicates is waiting for your choice")
    cli.answer_after(cfg, lambda *line: lines.append(line), "fix_duplicates", "setting:fix_duplicates",
                     cli.DUPLICATES, waiting)
    assert lines == ([waiting] if notify_on else [])
