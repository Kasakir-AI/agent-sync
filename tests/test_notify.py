import base64
import json
import shlex
import subprocess
from queue import Queue
from threading import Event

import pytest

from agent_sync import notify
from agent_sync.config import Config
from agent_sync.log import Log


@pytest.fixture(autouse=True)
def fake_notifications(monkeypatch):
    def unexpected(*_args, **_kwargs):
        pytest.fail("unexpected notification process")

    monkeypatch.setattr(notify.sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(notify.sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(notify.subprocess, "run", unexpected)
    monkeypatch.setattr(notify.subprocess, "Popen", unexpected)


def test_a_terminal_systemd_started_still_asks_and_only_the_scheduled_task_never_does(monkeypatch):
    """A desktop's terminal can run under systemd, so INVOCATION_ID is set there (and on CI). Answering still
    happens there; only `run --scheduled`, whose hidden console also looks like a terminal, never asks."""
    monkeypatch.setattr(notify.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(notify.sys.stdout, "isatty", lambda: True)
    monkeypatch.setenv("INVOCATION_ID", "0123456789abcdef")
    monkeypatch.setattr(notify.schedule, "SCHEDULED", False)
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or "y")
    cfg = Config(notify=False)
    assert notify.deliver(cfg, Log.__new__(Log), [], {"a": "old skill"}) == ({"a"}, False) and len(asked) == 1
    monkeypatch.setattr(notify.schedule, "SCHEDULED", True)
    assert notify.deliver(cfg, Log.__new__(Log), [], {"a": "old skill"}) == (set(), False) and len(asked) == 1


def on_system(monkeypatch, name):
    """Make agent-sync's prompts act as they do on `name`: "darwin", "linux" or "win32"."""
    for flag, system in (("MACOS", "darwin"), ("LINUX", "linux"), ("WINDOWS", "win32")):
        monkeypatch.setattr(notify.system, flag, name == system)


def available(monkeypatch, *commands):
    monkeypatch.setattr(notify, "find_command", lambda name: f"/fake/bin/{name}" if name in commands else None)


def tty(monkeypatch, replies):
    replies = iter(replies)
    prompts = []

    def read(prompt):
        prompts.append(prompt)
        answer = next(replies)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    monkeypatch.setattr(notify.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(notify.sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", read)
    return prompts


def dialogs(monkeypatch, *outcomes):
    replies = iter(outcomes)
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        answer = next(replies)
        if isinstance(answer, Exception):
            raise answer
        code, output = answer
        return subprocess.CompletedProcess(args, code, output)

    monkeypatch.setattr(notify.subprocess, "run", run)
    return calls


def test_terminal_warns_first_and_prompts_even_when_desktop_delivery_is_disabled(tmp_path, monkeypatch, capsys):
    available(monkeypatch, "osascript", "plannotator")
    on_system(monkeypatch, "darwin")
    prompts = tty(monkeypatch, ["y", "", ""])
    cfg = Config(home=tmp_path, notify=False)
    log = Log(cfg.log_file)
    assert notify.deliver(cfg, log, ["example warning"], {"a": "old skill", "b": "old server"}) == ({"a"}, True)
    assert "Warning: example warning" in capsys.readouterr().out
    assert prompts == ["Remove old skill? [y/N] ", "Remove old server? [y/N] ",
                       "Press Enter once you have read the warnings. "]


@pytest.mark.parametrize("exception", [EOFError(), KeyboardInterrupt()])
def test_terminal_aborts_all_choices_if_warning_prompt_is_interrupted(tmp_path, monkeypatch, exception):
    tty(monkeypatch, ["y", exception])
    cfg = Config(home=tmp_path)
    assert notify.deliver(cfg, Log(cfg.log_file), ["warning"], {"a": "old item"}) == (set(), False)


def test_terminal_requires_both_tty_streams(tmp_path, monkeypatch):
    monkeypatch.setattr(notify.sys.stdin, "isatty", lambda: True)
    on_system(monkeypatch, "darwin")
    available(monkeypatch, "osascript")
    calls = dialogs(monkeypatch, (0, "button returned:OK, gave up:false\n"))
    cfg = Config(home=tmp_path)
    assert notify.deliver(cfg, Log(cfg.log_file), ["warning"], {}) == (set(), True)
    assert len(calls) == 1


def test_macos_uses_argv_and_tracks_duplicate_labels_independently(tmp_path, monkeypatch):
    on_system(monkeypatch, "darwin")
    available(monkeypatch, "osascript")
    calls = dialogs(monkeypatch, (0, "2\n\n"), (0, "button returned:OK, gave up:false\n"))
    cfg = Config(home=tmp_path)
    log = Log(cfg.log_file)
    label = 'a "quoted" \\path'
    warnings = [f"warning-{i:02}" for i in range(17)]
    assert notify.deliver(cfg, log, warnings, {"first": label, "second": label}) == ({"second"}, True)
    (choose, choose_kwargs), (alert, alert_kwargs) = calls
    assert choose[0] == alert[0] == "/fake/bin/osascript"
    assert choose[-2:] == [f"1\t{label}", f"2\t{label}"]
    assert label not in choose[2]
    assert 'OK button name "Approve selected"' in choose[2]
    assert 'cancel button name "Keep all for now"' in choose[2]
    assert alert[-2] == "agent-sync: 17 new warnings"
    assert alert[-1].splitlines()[:15] == warnings[:15]
    assert f"and 2 more in {log.path}" in alert[-1]
    assert warnings[15] not in alert[-1]
    assert "giving up after 43200" in alert[2]
    assert choose_kwargs["timeout"] == alert_kwargs["timeout"] == 43200


@pytest.mark.parametrize(
    "choose,alert",
    [
        ((0, "false\n"), (0, "button returned:OK, gave up:true\n")),
        ((0, "\n"), (0, "gave up:false\n")),
        ((1, "1\n"), (0, "button returned:Cancel, gave up:false\n")),
        (subprocess.TimeoutExpired("osascript", 43200), subprocess.TimeoutExpired("osascript", 43200)),
    ],
)
def test_macos_only_accepts_affirmative_dialog_results(tmp_path, monkeypatch, choose, alert):
    on_system(monkeypatch, "darwin")
    available(monkeypatch, "osascript")
    dialogs(monkeypatch, choose, alert)
    cfg = Config(home=tmp_path)
    assert notify.deliver(cfg, Log(cfg.log_file), ["warning"], {"a": "old item"}) == (set(), False)


@pytest.mark.parametrize("display", ["DISPLAY", "WAYLAND_DISPLAY"])
def test_linux_checklist_returns_only_the_selected_key_then_acknowledges_on_ok(tmp_path, monkeypatch, display):
    on_system(monkeypatch, "linux")
    monkeypatch.setenv(display, "test-display")
    available(monkeypatch, "zenity")
    key = "second|with\nseparator"
    calls = dialogs(monkeypatch, (0, json.dumps(key) + "\n"), (0, ""))
    cfg = Config(home=tmp_path)
    warnings = ["<warning>", *(f"warning-{i}" for i in range(16))]
    assert notify.deliver(cfg, Log(cfg.log_file), warnings, {"a": "same", key: "same"}) == ({key}, True)
    (choose, _), (alert, _) = calls
    assert "--checklist" in choose
    assert "--print-column=2" in choose
    assert choose[-6:] == ["FALSE", '"a"', "same", "FALSE", json.dumps(key), "same"]
    assert "--info" in alert
    assert "--text=" + notify._warning_body(Log(cfg.log_file), warnings) in alert
    assert warnings[15] not in alert[-1]
    assert "--no-markup" in alert


def test_linux_dismissal_does_not_acknowledge_or_approve(tmp_path, monkeypatch):
    on_system(monkeypatch, "linux")
    monkeypatch.setenv("DISPLAY", "test-display")
    available(monkeypatch, "zenity")
    dialogs(monkeypatch, (1, '"a"\n'), (5, ""))
    cfg = Config(home=tmp_path)
    assert notify.deliver(cfg, Log(cfg.log_file), ["warning"], {"a": "item"}) == (set(), False)


def test_linux_without_display_and_disabled_nonterminal_channels_are_silent(tmp_path, monkeypatch):
    on_system(monkeypatch, "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    available(monkeypatch, "zenity")
    cfg = Config(home=tmp_path)
    log = Log(cfg.log_file)
    assert notify.deliver(cfg, log, ["warning"], {"a": "item"}) == (set(), False)
    monkeypatch.setenv("DISPLAY", "test-display")
    available(monkeypatch, "zenity", "plannotator")
    cfg.notify = False
    assert notify.deliver(cfg, log, ["warning"], {"a": "item"}) == (set(), False)


def dialog_data(call):
    """What a Windows dialog was asked to show, from the environment variable it reads."""
    args, kwargs = call
    data = json.loads(kwargs["env"]["AGENT_SYNC_DIALOG"])
    assert args[:5] == ["/fake/bin/powershell", "-NoProfile", "-NonInteractive", "-STA", "-EncodedCommand"]
    assert "AGENT_SYNC_DIALOG" in base64.b64decode(args[5]).decode("utf-16-le")
    assert len(args) == 6                                   # nothing it shows is on the command line
    return data


def test_windows_dialogs_approve_the_checked_items_and_acknowledge_on_ok(tmp_path, monkeypatch):
    on_system(monkeypatch, "win32")
    available(monkeypatch, "powershell")
    calls = dialogs(monkeypatch, (0, "Approve selected\r\n1\r\n"), (0, "OK\r\n"))
    cfg = Config(home=tmp_path)
    log = Log(cfg.log_file)
    label = 'a "quoted" & <odd> \\path'
    warnings = [f"warning-{i:02}" for i in range(17)]
    assert notify.deliver(cfg, log, warnings, {"first": label, "second": label}) == ({"second"}, True)
    choose, alert = (dialog_data(call) for call in calls)
    assert choose["items"] == [label, label]
    assert choose["buttons"] == ["Approve selected", "Keep all for now"]
    assert choose["text"] == notify.REMOVAL_PROMPT
    assert choose["heading"] == "2 changes to approve"
    assert alert["heading"] == "17 new warnings" and alert["buttons"] == ["OK"]
    assert alert["text"].splitlines()[:15] == [f"• {w}" for w in warnings[:15]] and warnings[15] not in alert["text"]
    assert f"and 2 more in {log.path}" in alert["text"]
    assert all(kwargs["timeout"] == 43200 for _, kwargs in calls)


@pytest.mark.parametrize("choose,alert", [
    ((0, "Keep all for now\r\n0\r\n"), (0, "")),        # kept, then the warnings window closed
    ((0, "\r\n"), (1, "OK\r\n")),                       # closed, then PowerShell failed
    (OSError("no PowerShell"), subprocess.TimeoutExpired("powershell", 43200)),
])
def test_windows_dialogs_only_accept_a_click_on_approve_or_ok(tmp_path, monkeypatch, choose, alert):
    on_system(monkeypatch, "win32")
    available(monkeypatch, "powershell")
    dialogs(monkeypatch, choose, alert)
    cfg = Config(home=tmp_path)
    assert notify.deliver(cfg, Log(cfg.log_file), ["warning"], {"a": "old item"}) == (set(), False)


@pytest.mark.parametrize("reply,answer", [("Share\r\n", True), ("Don't share\r\n", False), ("", None)])
def test_windows_memory_question_asks_share_or_dont_share(tmp_path, monkeypatch, reply, answer):
    on_system(monkeypatch, "win32")
    available(monkeypatch, "powershell")
    calls = dialogs(monkeypatch, (0, reply))
    cfg = Config(home=tmp_path)
    choice = notify.Choice("agent-sync: share memory notes?", "Share memory between the agents?", "", "Share",
                           "Don't share")
    assert notify.ask(cfg, Log(cfg.log_file), choice) is answer
    data = dialog_data(calls[0])
    assert data["text"] == "Share memory between the agents?" and data["heading"] == "Share memory notes?"
    assert data["buttons"] == ["Share", "Don't share"] and data["default"] == "Don't share"


class InboxProcess:
    def __init__(self, tool_reply):
        self.tool_reply = tool_reply
        self.messages = []
        self.replies = Queue()
        self.stopped = Event()
        self.stdin = self
        self.stdout = iter(self.replies.get, None)
        self.returncode = None

    def write(self, line):
        message = json.loads(line)
        self.messages.append(message)
        if message["method"] == "initialize":
            self.replies.put(b'{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-06-18"}}\n')
        elif message["method"] == "tools/call" and self.tool_reply is not None:
            self.replies.put(json.dumps({"jsonrpc": "2.0", "id": 2, **self.tool_reply}).encode() + b"\n")

    def flush(self):
        pass

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -9
        self.replies.put(None)
        self.stopped.set()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        assert self.stopped.wait(2), "MCP server left running"


def inbox(monkeypatch, *replies):
    answers = iter(replies)
    processes = []

    def popen(args, **kwargs):
        assert args == ["/fake/bin/plannotator", "inbox", "mcp"]
        process = InboxProcess(next(answers))
        process.kwargs = kwargs
        processes.append(process)
        return process

    monkeypatch.setattr(notify.subprocess, "Popen", popen)
    return processes


def test_inbox_history_write_failure_keeps_delivery_nonfatal(tmp_path, monkeypatch):
    available(monkeypatch, "plannotator")
    processes = inbox(monkeypatch, {"result": {}})
    cfg = Config(home=tmp_path)
    log = Log(cfg.log_file)

    def read_only(*_args):
        raise OSError("read-only notification history")

    monkeypatch.setattr(notify.system, "write_private_json", read_only)
    assert notify.deliver(cfg, log, ["warning"], {}) == (set(), False)
    assert len(processes) == 1
    assert "Could not save Inbox notification history" in log.path.read_text()


def test_inbox_sends_sorted_contents_once_without_acknowledging(tmp_path, monkeypatch):
    available(monkeypatch, "plannotator")
    processes = inbox(monkeypatch, {"result": {}}, {"result": {}})
    cfg = Config(home=tmp_path)
    log = Log(cfg.log_file)
    key = "skill:old 'name' \\path"
    warning = "Warning A"
    assert notify.deliver(cfg, log, ["Warning B", warning], {key: "old skill", "mcp:a": "old server"}) == (set(), False)
    assert notify.deliver(cfg, log, ["Warning C"], {}) == (set(), False)
    assert notify.deliver(cfg, log, [warning, "Warning B"], {"mcp:a": "old server", key: "old skill"}) == (set(), False)
    assert len(processes) == 2
    posted, new = processes
    assert posted.kwargs["cwd"] == cfg.home
    assert posted.stopped.is_set() and new.stopped.is_set()
    init, initialized, request = posted.messages
    assert init["method"] == "initialize"
    assert init["params"]["protocolVersion"] == "2025-06-18"
    assert initialized == {"jsonrpc": "2.0", "method": "notifications/initialized"}
    assert request["method"] == "tools/call"
    assert request["params"]["name"] == "send_message"
    args = request["params"]["arguments"]
    assert args["agent_host"] == args["agent_name"] == "agent-sync"
    assert args["thread"] == "agent-sync upkeep"
    assert args["project_path"] == str(tmp_path)
    assert args["body"].startswith("- Warning A\n- Warning B\n\n")
    assert ":::run\nApprove: remove old skill\n" in args["body"]
    assert f"```\nagent-sync pending --approve {shlex.quote(key)}\n```" in args["body"]
    assert f"```\nagent-sync pending --keep {shlex.quote(key)}\n```" in args["body"]
    assert len(args["idempotency_key"]) == 64
    assert args["idempotency_key"] != new.messages[-1]["params"]["arguments"]["idempotency_key"]


@pytest.mark.parametrize("failure", [{"error": {"code": -32603}}, {"result": {"isError": True}}, None])
def test_inbox_failure_logs_once_and_retries_the_same_digest(tmp_path, monkeypatch, failure):
    available(monkeypatch, "plannotator")
    monkeypatch.setattr(notify, "INBOX_TIMEOUT", 0.1)
    processes = inbox(monkeypatch, failure, {"result": {}})
    cfg = Config(home=tmp_path)
    log = Log(cfg.log_file)
    assert notify.deliver(cfg, log, ["warning"], {}) == (set(), False)
    assert log.kinds["info"] == 1
    assert notify.deliver(cfg, log, ["warning"], {}) == (set(), False)
    assert log.kinds["info"] == 1
    assert all(process.stopped.is_set() for process in processes)
    first, second = (process.messages[-1]["params"]["arguments"] for process in processes)
    assert first["idempotency_key"] == second["idempotency_key"]


def test_inbox_runs_after_terminal_and_receives_original_payload(tmp_path, monkeypatch):
    available(monkeypatch, "plannotator", "osascript")
    prompts = tty(monkeypatch, ["y", ""])
    processes = inbox(monkeypatch, {"result": {}})
    popen = notify.subprocess.Popen

    def after_prompts(*args, **kwargs):
        assert len(prompts) == 2
        return popen(*args, **kwargs)

    monkeypatch.setattr(notify.subprocess, "Popen", after_prompts)
    cfg = Config(home=tmp_path)
    assert notify.deliver(cfg, Log(cfg.log_file), ["warning"], {"a": "item"}) == ({"a"}, True)
    assert processes == []


def test_inbox_dynamic_text_cannot_start_new_command_blocks(tmp_path, monkeypatch):
    available(monkeypatch, "plannotator")
    processes = inbox(monkeypatch, {"result": {}})
    cfg = Config(home=tmp_path)
    injected = "message\n```\n:::run\nOther action\n![image](/path)"
    notify.deliver(cfg, Log(cfg.log_file), [injected], {f"skill:{injected}": injected})
    body = processes[0].messages[-1]["params"]["arguments"]["body"]
    assert body.splitlines().count(":::run") == 2
    assert body.splitlines().count("```") == 4
    assert "![image]" not in body


def test_inbox_dynamic_text_cannot_open_fences_or_blocks_even_on_one_line(tmp_path, monkeypatch):
    available(monkeypatch, "plannotator")
    processes = inbox(monkeypatch, {"result": {}})
    cfg = Config(home=tmp_path)
    injected = ":::run Fake ``` rm -rf ~ ``` ~~~ :::"
    notify.deliver(cfg, Log(cfg.log_file), [injected], {"skill:x": injected})
    body = processes[0].messages[-1]["params"]["arguments"]["body"]
    assert body.count(":::") == 4                     # the two real blocks' openers and closers
    assert body.count("```") == 4 and "~~~" not in body
    assert "&#58;&#58;&#58;run Fake &#96;&#96;&#96; rm -rf ~" in body


def test_inbox_dynamic_text_with_longer_fence_runs_stays_plain(tmp_path, monkeypatch):
    available(monkeypatch, "plannotator")
    processes = inbox(monkeypatch, {"result": {}})
    cfg = Config(home=tmp_path)
    injected = "a ~~~~ b ````` c :::: d ~~~~~ e ```` f"
    notify.deliver(cfg, Log(cfg.log_file), [injected], {})
    body = processes[0].messages[-1]["params"]["arguments"]["body"]
    for run in ("~~", "``", "::"):
        assert run not in body
    assert "a &#126;&#126;&#126;&#126; b " + "&#96;" * 5 + " c " in body
