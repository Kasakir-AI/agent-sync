import json
import subprocess

from agent_sync import streaks, tools


def test_a_network_step_retries_once_and_fails_only_on_the_third_run(tmp_path, monkeypatch):
    timeouts = []

    def run(args, **kwargs):
        timeouts.append(kwargs["timeout"])
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(tools.subprocess, "run", run)
    lines = []
    label = "Grok Build plugin marketplaces"
    args = ["grok", "plugin", "marketplace", "update"]
    state = tmp_path / "state"

    def once():
        with streaks.tracking(state, write=True):
            return tools.act(lambda kind, message: lines.append((kind, message)), False, label, args, timeout=15)

    assert once() is False and once() is False
    assert timeouts == [15, 60, 15, 60]
    assert [kind for kind, _ in lines] == ["WARN", "WARN"]
    stored = json.loads((state / streaks.FILE).read_text())
    assert stored == {label: 2}

    assert once() is False
    assert lines[-1][0] == "FAIL"
    assert json.loads((state / streaks.FILE).read_text()) == {label: 3}

    def ok(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, "updated", "")

    monkeypatch.setattr(tools.subprocess, "run", ok)
    with streaks.tracking(state, write=True):
        assert tools.act(lambda kind, message: lines.append((kind, message)), False, label, args) is True
    assert lines[-1][0] == "ran"
    assert json.loads((state / streaks.FILE).read_text()) == {}


def test_a_lookup_that_exits_one_on_purpose_runs_once(monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append(list(args))
        return subprocess.CompletedProcess(args, 1, '{"pkg":{}}', "")

    monkeypatch.setattr(tools.subprocess, "run", run)
    assert tools.raw(["npm", "outdated", "-g", "--json"], ok_codes=(0, 1)) == '{"pkg":{}}'
    assert [call[1:] for call in calls] == [["outdated", "-g", "--json"]]   # Windows runs npm by its full path


def test_a_local_command_failure_is_still_a_problem(tmp_path, monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append(kwargs["timeout"])
        return subprocess.CompletedProcess(args, 1, "", "not found")

    monkeypatch.setattr(tools.subprocess, "run", run)
    lines = []
    with streaks.tracking(tmp_path, write=True):
        assert tools.act(lambda kind, message: lines.append((kind, message)), False, "claude update",
                         ["claude", "update"], timeout=15) is False
    assert calls == [15]
    assert lines == [("FAIL", "claude update: not found")]
    assert not (tmp_path / streaks.FILE).exists()


def test_a_quiet_homebrew_refresh_still_warns_when_it_cannot_reach_the_network(tmp_path, monkeypatch):
    def run(args, **kwargs):
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(tools.subprocess, "run", run)
    lines = []
    with streaks.tracking(tmp_path / "state", write=True):
        tools.refresh_brew(lambda kind, message: lines.append((kind, message)), False, tools.UpdateState(),
                           quiet=True)
    assert [kind for kind, _ in lines] == ["WARN"]
