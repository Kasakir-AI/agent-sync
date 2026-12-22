import time

import pytest

from agent_sync import cli, notify
from agent_sync.config import Config
from agent_sync.locking import run_lock
from agent_sync.log import Log
from tests.test_notify import available, dialogs, inbox, on_system


@pytest.fixture
def upkeep(tmp_path, monkeypatch):
    cfg = Config(home=tmp_path, skill_packages=[], mirror_skills=False, mirror_roles=False, mirror_mcp=False,
                 update_plugins=False, update_clis=False, update_mcp_programs=False, update_self=False,
                 fix_duplicates=True, status_line=False)
    monkeypatch.setattr(cli, "load", lambda: cfg)
    monkeypatch.setattr(cli, "online", lambda: True)
    monkeypatch.setattr(cli.membership, "available", lambda cfg: {})
    monkeypatch.setattr(cli.tools, "skills", lambda *args: (0, "test"))
    return cfg


def test_step_timings_go_to_the_log_file_not_the_screen(upkeep, monkeypatch, capsys):
    clock = {"t": 0.0}

    def monotonic():
        clock["t"] += 0.4
        return clock["t"]

    monkeypatch.setattr(cli.time, "monotonic", monotonic)
    monkeypatch.setattr(cli, "steps", lambda *args, **kwargs: cli.guarded(args[1], "MCP repair", lambda: None))
    monkeypatch.setattr(notify, "in_terminal", lambda: True)
    monkeypatch.setattr(notify, "deliver", lambda *args: (set(), False))
    assert cli.run(force=True, echo=True) == 0
    output = capsys.readouterr().out
    text = upkeep.log_file.read_text()
    assert "time  MCP repair 0.4 s" in text
    assert "time  MCP repair" not in output
    assert "done  agent-sync finished:" in text and " s" in text.split("done  agent-sync finished:")[-1]


def test_echo_ends_with_one_compact_summary(upkeep, monkeypatch, capsys):
    monkeypatch.setattr(notify, "in_terminal", lambda: True)
    monkeypatch.setattr(notify, "deliver", lambda *args: (set(), False))
    monkeypatch.setattr(cli, "log_review", lambda cfg, log: log("sync", "updated a setting"))
    assert cli.run(force=True, echo=True) == 0
    lines = [line for line in capsys.readouterr().out.splitlines() if line]
    assert lines[-1].endswith(" s")
    assert " updated · " in lines[-1] and " warning" in lines[-1] and " problem" in lines[-1]
    assert lines[-1].startswith("1 updated")


def test_echo_collapses_no_change_lines_and_the_file_keeps_them(upkeep, monkeypatch, capsys):
    def steps(cfg, log, *args, **kwargs):
        log("ok", "MCP servers mirrored")
        log("ok", "claude is current (Homebrew)")
        log("skip", "no ~/.claude/rules/pstack-models.md")
        log("sync", "updated ~/.codex/AGENTS.md")
        log("ran", "codex update")
        log("WARN", "something to read")
        log("info", "Installed outside sync: Gemini CLI. Run `agent-sync agents add gemini` to add them.")

    monkeypatch.setattr(cli, "steps", steps)
    monkeypatch.setattr(notify, "in_terminal", lambda: False)
    assert cli.main(["run", "--force", "--echo"]) == 0
    output = capsys.readouterr().out
    text = upkeep.log_file.read_text()
    assert "MCP servers mirrored" in text and "claude is current" in text
    assert "skip  no ~/.claude/rules/pstack-models.md" in text
    assert "MCP servers mirrored" not in output and "claude is current" not in output
    assert "skip  no ~/.claude" not in output
    assert "updated ~/.codex/AGENTS.md" in output and "codex update" in output
    assert "WARN  something to read" in output
    assert "Installed outside sync" in output
    assert "3 items already up to date" in output
    assert output.strip().splitlines()[-1].endswith(" s")


def test_scheduled_problems_are_delivered_and_terminal_or_echo_runs_are_not(upkeep, monkeypatch):
    delivered = []

    def deliver(cfg, log, warnings, questions, problems=None):
        delivered.append((list(warnings), dict(questions), list(problems or [])))
        return set(), False

    monkeypatch.setattr(cli, "log_review", lambda cfg, log: log("FAIL", "settings review: broken"))
    monkeypatch.setattr(notify, "deliver", deliver)

    monkeypatch.setattr(notify, "in_terminal", lambda: False)
    assert cli.main(["run", "--force"]) == 1
    assert delivered and delivered[-1][2] == ["settings review: broken"]

    delivered.clear()
    monkeypatch.setattr(notify, "in_terminal", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    assert cli.main(["run", "--force"]) == 1
    assert all(not call[2] for call in delivered)

    delivered.clear()
    monkeypatch.setattr(notify, "in_terminal", lambda: False)
    assert cli.main(["run", "--force", "--echo"]) == 1
    assert delivered == []


def test_a_clean_scheduled_run_never_notifies(upkeep, monkeypatch):
    delivered = []
    monkeypatch.setattr(notify, "in_terminal", lambda: False)
    monkeypatch.setattr(notify, "deliver", lambda *args: delivered.append(args) or (set(), False))
    assert cli.main(["run", "--force"]) == 0
    assert delivered == []


def test_a_scheduled_one_time_question_does_not_hold_the_run_lock(upkeep, monkeypatch):
    upkeep.fix_duplicates = None
    asked = []

    def ask(cfg, log, choice):
        asked.append(choice.title)
        with run_lock(upkeep.state_dir / "lock") as held:
            assert held
        return None

    monkeypatch.setattr(notify, "in_terminal", lambda: False)
    monkeypatch.setattr(notify, "ask", ask)
    started = time.monotonic()
    assert cli.main(["run", "--force"]) == 0
    assert time.monotonic() - started < 5
    assert asked == [cli.DUPLICATES.title]
    assert upkeep.fix_duplicates is None


def test_inbox_posts_only_what_the_dialog_left_unhandled(tmp_path, monkeypatch):
    on_system(monkeypatch, "darwin")
    available(monkeypatch, "osascript", "plannotator")
    dialogs(monkeypatch, (0, "1\n"), (0, "button returned:OK, gave up:false\n"))
    processes = inbox(monkeypatch, {"result": {}})
    cfg = Config(home=tmp_path)
    assert notify.deliver(cfg, Log(cfg.log_file), ["warning"], {"a": "first item", "b": "second item"}) == ({"a"}, True)
    body = processes[0].messages[-1]["params"]["arguments"]["body"]
    assert "second item" in body and "first item" not in body
    assert "warning" not in body


def test_an_unanswered_inbox_question_is_posted_once(tmp_path, monkeypatch):
    available(monkeypatch, "plannotator")
    processes = inbox(monkeypatch, {"result": {}}, {"result": {}})
    cfg = Config(home=tmp_path)
    log = Log(cfg.log_file)
    choice = notify.Choice("agent-sync: share memory notes?", "Share them?", "", "Share", "Don't share")
    notify.ask_in_inbox(cfg, log, choice, "memory-sharing")
    notify.ask_in_inbox(cfg, log, choice, "memory-sharing")
    assert len(processes) == 1
    key = processes[0].messages[-1]["params"]["arguments"]["idempotency_key"]
    assert len(key) == 64
    assert key in (cfg.state_dir / notify.INBOX_FILE).read_text()


def test_inbox_kill_of_an_exited_child_does_not_fail_the_send(tmp_path, monkeypatch):
    available(monkeypatch, "plannotator")
    processes = inbox(monkeypatch, {"result": {}})
    real_popen = notify.subprocess.Popen

    def tracking(args, **kwargs):
        process = real_popen(args, **kwargs)

        def kill():
            process.returncode = 0
            process.stopped.set()
            process.replies.put(None)
            raise OSError("already exited")

        process.kill = kill
        process.poll = lambda: None
        return process

    monkeypatch.setattr(notify.subprocess, "Popen", tracking)
    cfg = Config(home=tmp_path)
    log = Log(cfg.log_file)
    assert notify.deliver(cfg, log, ["warning"], {}) == (set(), False)
    text = log.path.read_text() if log.path.exists() else ""
    assert "Plannotator Inbox notification failed" not in text
    assert notify.deliver(cfg, log, ["warning"], {}) == (set(), False)
    assert len(processes) == 1


def test_linux_warning_text_is_capped_like_the_other_desktops(tmp_path, monkeypatch):
    on_system(monkeypatch, "linux")
    monkeypatch.setenv("DISPLAY", "test-display")
    available(monkeypatch, "zenity")
    warnings = [f"warning-{i:02}" for i in range(17)]
    calls = dialogs(monkeypatch, (0, ""))
    cfg = Config(home=tmp_path)
    log = Log(cfg.log_file)
    assert notify.deliver(cfg, log, warnings, {}) == (set(), True)
    text = next(arg for arg in calls[0][0] if arg.startswith("--text="))
    assert text == "--text=" + notify._warning_body(log, warnings)
    assert "warning-16" not in text
    assert f"and 2 more in {log.path}" in text


def test_problems_appear_under_their_own_heading(tmp_path, monkeypatch):
    on_system(monkeypatch, "darwin")
    available(monkeypatch, "osascript", "plannotator")
    calls = dialogs(monkeypatch, (0, "button returned:OK, gave up:false\n"))
    processes = inbox(monkeypatch, {"result": {}})
    cfg = Config(home=tmp_path)
    log = Log(cfg.log_file)
    assert notify.deliver(cfg, log, [], {}, ["MCP repair: boom"]) == (set(), True)
    assert "Problems" in calls[0][0][-1] and "MCP repair: boom" in calls[0][0][-1]
    assert processes == []


def test_no_network_stays_on_screen():
    from agent_sync.log import quiet
    assert not quiet("skip", "no network; will try again at the next scheduled check")
    assert quiet("skip", "no skills to update")
