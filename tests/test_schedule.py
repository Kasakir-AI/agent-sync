import codecs
import json
import plistlib
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from agent_sync import checks, cli, schedule
from agent_sync.config import load


def test_plist_and_systemd_units_are_valid(tmp_path):
    p = plistlib.loads(schedule.plist(tmp_path / "out").encode())
    assert p["Label"] == schedule.LABEL and p["ProgramArguments"][-1] == "run"
    assert p["StartInterval"] == 3600 and p["RunAtLoad"]
    units = schedule.systemd_units()
    assert "ExecStart=" in units["agent-sync.service"] and units["agent-sync.service"].rstrip().endswith("Nice=10")
    assert "OnUnitActiveSec=1h" in units["agent-sync.timer"] and "Persistent=true" in units["agent-sync.timer"]


@pytest.mark.macos("the Desktop launcher")
def test_launcher_runs_upkeep_and_dispatches_keys(tmp_path):
    exe = tmp_path / "agent-sync"
    exe.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\n')
    exe.chmod(0o755)
    text = schedule.launcher(str(tmp_path))
    assert text.startswith("#!/bin/bash\n" + schedule.LAUNCHER_MARK)
    assert f"agent-sync {schedule.__version__}" in text
    assert "Press r to review differences between the tools, s to change the settings" in text
    assert "l to open the log, p to list pending choices" in text
    assert "Written by agent-sync" in text and "agent-sync rewrites this file when a new version changes it." in text
    subprocess.run(["/bin/bash", "-n"], input=text, text=True, capture_output=True, check=True)
    for key, later in (("r", ["review"]), ("s", ["config"]), ("p", ["pending"]), ("x", [])):
        calls = tmp_path / key
        subprocess.run(["/bin/bash", "-c", text], input=key, text=True, capture_output=True,
                       env={"CALLS": str(calls), "HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}, check=True)
        assert calls.read_text().splitlines() == ["run --force --echo", *later]
    missing = subprocess.run(["/bin/bash", "-c", text], input="l", text=True, capture_output=True,
                             env={"CALLS": str(tmp_path / "l-missing"), "HOME": str(tmp_path),
                                  "PATH": "/usr/bin:/bin"}, check=True)
    assert f"The log is not there yet: {tmp_path}/Library/Logs/agent-sync.log" in missing.stdout
    log = tmp_path / "Library/Logs/agent-sync.log"
    log.parent.mkdir(parents=True)
    log.write_text("run\n")
    opened = tmp_path / "opened"
    fake_open = tmp_path / "open"
    fake_open.write_text('#!/bin/sh\nprintf "%s\\n" "$*" > "$OPENED"\n')
    fake_open.chmod(0o755)
    subprocess.run(["/bin/bash", "-c", text], input="l", text=True, capture_output=True,
                   env={"CALLS": str(tmp_path / "l-open"), "HOME": str(tmp_path), "PATH": str(tmp_path),
                        "OPENED": str(opened)}, check=True)
    assert opened.read_text().strip() == f"-t {log}"


@pytest.mark.macos("the Desktop launcher")
def test_launcher_is_added_kept_current_and_never_replaces_a_stranger(tmp_path, monkeypatch):
    p = schedule.launcher_path(tmp_path)
    assert schedule.refresh_launcher(tmp_path, dry=True) == f"would add the Desktop launcher {p}"
    assert not p.exists()
    assert schedule.refresh_launcher(tmp_path) == f"added the Desktop launcher {p}"
    assert p.stat().st_mode & 0o111 and schedule.refresh_launcher(tmp_path) is None
    monkeypatch.setattr(schedule, "__version__", "99.0")              # a new version writes it differently
    assert schedule.refresh_launcher(tmp_path) == f"updated the Desktop launcher {p}"
    assert "agent-sync 99.0" in p.read_text()
    p.write_text("#!/bin/bash\necho mine\n")
    assert schedule.refresh_launcher(tmp_path) == (f"WARN  {p} has the Desktop launcher's name, but agent-sync "
                                                   "did not make it; left alone")
    assert p.read_text() == "#!/bin/bash\necho mine\n"


def test_save_setting_keeps_the_file(tmp_path):
    from agent_sync.config import config_path, save_setting
    path = config_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("# mine\nsource = \"claude\"\n")
    save_setting(tmp_path, "launcher", True)
    assert path.read_text() == "# mine\nsource = \"claude\"\nlauncher = true\n"
    assert load(path, home=tmp_path).launcher is True


@pytest.mark.parametrize("line", ["mirror_skils = false", 'plugin_skills = ["writing"]'])   # a typo, a retired one
def test_unknown_setting_is_an_error(tmp_path, line):
    (tmp_path / "c.toml").write_text(line + "\n")
    try:
        load(tmp_path / "c.toml", home=tmp_path)
    except ValueError as e:
        assert line.split(" ")[0] in str(e)
    else:
        raise AssertionError("a typo in a setting name should not be ignored")


def test_unwanted_models_are_reported(tmp_path):
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex/config.toml").write_text('model = "some-model-preview"\n')
    assert checks.unwanted_models(tmp_path, ["preview"]) == [
        f"{tmp_path / '.codex/config.toml'} names preview (listed in warn_models)"]
    assert checks.unwanted_models(tmp_path, []) == []


def test_schedule_prefers_the_installed_command(tmp_path, monkeypatch):
    exe = tmp_path / ("agent-sync.exe" if sys.platform == "win32" else "agent-sync")
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert schedule.command() == ([str(exe)], None)
    assert "PYTHONPATH" not in schedule.plist(tmp_path / "out") and "PYTHONPATH" not in schedule.launcher()
    monkeypatch.setenv("PATH", str(tmp_path / "nothing-here"))
    cmd, pythonpath = schedule.command()
    assert cmd[1:] == ["-m", "agent_sync"] and pythonpath and "PYTHONPATH" in schedule.plist(tmp_path / "out")


@pytest.mark.macos("launchd")
def test_install_keeps_the_scheduled_run_output_private(tmp_path, monkeypatch):
    """launchd writes the run's output (which can quote instructions and settings) to a file only the user can read."""
    from stat import S_IMODE

    state = tmp_path / "state"
    state.mkdir(mode=0o755)
    (state / schedule.OUTPUT_FILE).write_text("old output\n")
    (state / schedule.OUTPUT_FILE).chmod(0o644)
    monkeypatch.setattr(schedule.system, "SCHEDULER", "launchd")
    monkeypatch.setattr(schedule.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 0))
    schedule.install(tmp_path, state)
    assert S_IMODE(state.stat().st_mode) == 0o700
    assert S_IMODE((state / schedule.OUTPUT_FILE).stat().st_mode) == 0o600


class Schtasks:
    """A fake `schtasks`, which holds each task it is given as the bytes of its definition file at that moment."""

    def __init__(self, monkeypatch):
        self.tasks: dict[str, bytes] = {}
        self.other = subprocess.run
        monkeypatch.setattr(schedule.system, "SCHEDULER", "task-scheduler")
        monkeypatch.setattr(schedule.subprocess, "run", self.run)

    def run(self, args, **kwargs):
        if args[0] != "schtasks":
            return self.other(args, **kwargs)
        name = args[args.index("/TN") + 1]
        if args[:2] == ["schtasks", "/Create"] and "/F" in args:
            self.tasks[name] = Path(args[args.index("/XML") + 1]).read_bytes()
            return subprocess.CompletedProcess(args, 0, f'SUCCESS: The scheduled task "{name}" has been created.', "")
        if args[:2] == ["schtasks", "/Delete"]:
            if self.tasks.pop(name, None) is None:
                return subprocess.CompletedProcess(args, 1, "", "ERROR: The system cannot find the file specified.")
            return subprocess.CompletedProcess(args, 0, f'SUCCESS: The scheduled task "{name}" was deleted.', "")
        pytest.fail(f"unexpected command {args}")


TASK_XML = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def test_task_scheduler_runs_the_upkeep_hourly_and_at_login_without_a_window(tmp_path, monkeypatch):
    schtasks = Schtasks(monkeypatch)
    monkeypatch.setenv("USERDOMAIN", "DESK")
    monkeypatch.setenv("USERNAME", "sam")
    monkeypatch.setattr(schedule, "command", lambda path=None: ([r"C:\Users\R&D Team\agent-sync.exe"], None))
    assert not schedule.installed(tmp_path)
    assert schedule.install(tmp_path, tmp_path / "state") == [
        "Scheduled: Task Scheduler task agent-sync (hourly and at login)"]
    definition = schtasks.tasks["agent-sync"]
    assert definition.startswith(codecs.BOM_UTF16_LE)            # schtasks refuses a UTF-8 file
    assert schedule.task_path(tmp_path).read_bytes() == definition and schedule.installed(tmp_path)
    task = ET.fromstring(definition)
    assert task.findtext("t:Triggers/t:LogonTrigger/t:UserId", namespaces=TASK_XML) == "DESK\\sam"
    assert task.findtext("t:Triggers/t:TimeTrigger/t:Repetition/t:Interval", namespaces=TASK_XML) == "PT1H"
    assert task.findtext("t:Principals/t:Principal/t:LogonType", namespaces=TASK_XML) == "InteractiveToken"
    assert task.findtext("t:Settings/t:MultipleInstancesPolicy", namespaces=TASK_XML) == "IgnoreNew"
    # longer than a dialog waits (notify.DIALOG_TIMEOUT), so Windows doesn't close one early, as launchd never does
    assert task.findtext("t:Settings/t:ExecutionTimeLimit", namespaces=TASK_XML) == "PT13H"
    assert task.findtext("t:Actions/t:Exec/t:Command", namespaces=TASK_XML) == "conhost.exe"
    assert task.findtext("t:Actions/t:Exec/t:Arguments", namespaces=TASK_XML) == (
        '--headless "C:\\Users\\R&D Team\\agent-sync.exe" run --scheduled')

    assert schedule.install(tmp_path, tmp_path / "state") == [
        "Scheduled: Task Scheduler task agent-sync (hourly and at login)"]
    assert schtasks.tasks == {"agent-sync": definition}           # installing again changes nothing

    assert schedule.uninstall(tmp_path) == ["Schedule removed."]
    assert schtasks.tasks == {} and not schedule.task_path(tmp_path).exists() and not schedule.installed(tmp_path)
    assert schedule.uninstall(tmp_path) == ["Nothing was installed."]


def test_install_and_uninstall_schedule_the_run_on_windows(tmp_path, monkeypatch, capsys):
    schtasks = Schtasks(monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    assert cli.main(["install"]) == 0
    assert "Scheduled: Task Scheduler task agent-sync (hourly and at login)" in capsys.readouterr().out
    assert list(schtasks.tasks) == ["agent-sync"]
    assert cli.main(["status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["schedule_installed"] is True
    assert cli.main(["uninstall"]) == 0
    assert capsys.readouterr().out == "Schedule removed.\n" and schtasks.tasks == {}


def test_a_refused_task_stops_install_with_task_schedulers_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule.system, "SCHEDULER", "task-scheduler")
    monkeypatch.setattr(schedule.subprocess, "run", lambda args, **_: subprocess.CompletedProcess(
        args, 1, "", "ERROR: Access is denied.\n"))
    with pytest.raises(SystemExit, match="^Task Scheduler refused the task: ERROR: Access is denied.$"):
        schedule.install(tmp_path, tmp_path / "state")


def test_odd_characters_in_paths_stay_literal_in_the_schedule(tmp_path, monkeypatch):
    odd = tmp_path / 'a & <b> %h "$HOME"'
    monkeypatch.setattr(schedule, "command", lambda path=None: ([str(odd / "agent-sync")], str(odd)))
    p = plistlib.loads(schedule.plist(odd / "out").encode())
    assert p["ProgramArguments"] == [str(odd / "agent-sync"), "run"]
    assert p["EnvironmentVariables"]["PYTHONPATH"] == str(odd) and p["StandardOutPath"] == str(odd / "out")
    service = schedule.systemd_units()["agent-sync.service"]
    def quoted(path):       # a backslash (in a Windows path) is escaped too, then `"` and `%`
        return str(path).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    assert f'ExecStart="{quoted(odd / "agent-sync").replace("$", "$$")}" "run"\n' in service
    assert f'Environment="PYTHONPATH={quoted(odd)}"\n' in service


def test_a_run_rewrites_a_task_an_older_version_defined_differently(tmp_path, monkeypatch):
    schtasks = Schtasks(monkeypatch)
    program = [[r"C:\Users\sam\.local\bin\agent-sync.exe"], None]
    monkeypatch.setattr(schedule, "command", lambda path=None: tuple(program))
    assert schedule.refresh_task(tmp_path) is None                   # no task: nothing to refresh
    schedule.install(tmp_path, tmp_path / "state")
    assert schedule.refresh_task(tmp_path) is None                   # already as this version writes it
    old = schedule.task_path(tmp_path).read_text(encoding="utf-16")
    schedule.task_path(tmp_path).write_text(old.replace("PT13H", "PT2H"), encoding="utf-16", newline="\n")
    before = schedule.task_path(tmp_path).read_bytes()
    assert schedule.refresh_task(tmp_path, dry=True) == "would update the Task Scheduler task agent-sync"
    assert schedule.task_path(tmp_path).read_bytes() == before
    assert schedule.refresh_task(tmp_path) == "updated the Task Scheduler task agent-sync"
    assert b"PT13H" in schtasks.tasks["agent-sync"].decode("utf-16").encode()
    assert schedule.refresh_task(tmp_path) is None
    program[:] = [["python", "-m", "agent_sync"], "C:\\src\\agent-sync"]     # a source checkout: left alone
    assert schedule.refresh_task(tmp_path) is None


def test_the_windows_launcher_is_a_batch_file_that_runs_the_upkeep_on_screen(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule.system, "WINDOWS", True)
    monkeypatch.setattr(schedule.system, "desktop", lambda home: home / "OneDrive/Desktop")
    monkeypatch.setattr(schedule, "command", lambda path=None: ([r"C:\Users\100% sam\agent-sync.exe"], None))
    assert schedule.refresh_launcher(tmp_path) == (
        f"added the Desktop launcher {tmp_path / 'OneDrive/Desktop/Agent Upkeep.cmd'}")
    written = (tmp_path / "OneDrive/Desktop/Agent Upkeep.cmd").read_bytes()
    assert written.startswith(b"@echo off\r\n") and b"\n" not in written.replace(b"\r\n", b"")
    text = written.decode()
    start = r'"C:\Users\100%% sam\agent-sync.exe"'         # a batch file reads %, so it is doubled
    assert f"{start} run --force --echo\r\n" in text and f"({start} config) else ({start} review)" in text
    assert schedule.LAUNCHER_MARK in text and "chcp 65001" in text
    assert schedule.refresh_launcher(tmp_path) is None                     # already current


def test_a_task_windows_refuses_is_a_warning_and_is_tried_again(tmp_path, monkeypatch):
    schtasks = Schtasks(monkeypatch)
    monkeypatch.setattr(schedule, "command", lambda path=None: ([r"C:\Users\sam\.local\bin\agent-sync.exe"], None))
    schedule.install(tmp_path, tmp_path / "state")
    old = schedule.task_path(tmp_path).read_text(encoding="utf-16").replace("PT13H", "PT2H")
    schedule.task_path(tmp_path).write_text(old, encoding="utf-16", newline="\n")
    accept = schtasks.run
    monkeypatch.setattr(schedule.subprocess, "run", lambda args, **kwargs: subprocess.CompletedProcess(
        args, 1, "", "ERROR: Access is denied."))
    assert schedule.refresh_task(tmp_path) == (
        "WARN  Task Scheduler refused the task: ERROR: Access is denied. The task keeps its old definition until this "
        "works. If a program run as administrator made it, run `agent-sync install` once in PowerShell opened as "
        "administrator")
    assert schedule.task_path(tmp_path).read_text(encoding="utf-16") == old       # still the accepted one
    assert not (schedule.task_path(tmp_path).parent / "task.new.xml").exists()
    monkeypatch.setattr(schedule.subprocess, "run", accept)
    assert schedule.refresh_task(tmp_path) == "updated the Task Scheduler task agent-sync"


@pytest.mark.posix("a file renamed over one a program has open, as bash has its script")
def test_a_launcher_that_is_running_keeps_reading_the_version_it_started_with(tmp_path):
    """The run a launcher starts rewrites the launcher. bash reads the file it opened as it goes, so the new one
    replaces the old by name and the open file stays as it was."""
    schedule.refresh_launcher(tmp_path, path="")
    p = schedule.launcher_path(tmp_path)
    old = p.read_bytes()
    p.write_bytes(old.replace(b"agent-sync rewrites", b"agent-sync re-writes"))   # an older version's launcher
    with p.open("rb", buffering=0) as running:          # bash reads as it goes, not all at once
        first = running.read(10)
        assert schedule.refresh_launcher(tmp_path, path="").startswith("updated")
        assert first + running.read() == old.replace(b"agent-sync rewrites", b"agent-sync re-writes")
    assert p.read_bytes() == old and not p.with_name(p.name + ".new").exists()


@pytest.mark.macos("launchd")
def test_install_refuses_a_plist_that_is_not_a_regular_file(tmp_path, monkeypatch):
    target = tmp_path / "elsewhere.plist"
    target.write_text("keep\n")
    plist = schedule.plist_path(tmp_path)
    plist.parent.mkdir(parents=True)
    plist.symlink_to(target)
    monkeypatch.setattr(schedule.system, "SCHEDULER", "launchd")
    monkeypatch.setattr(schedule.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 0))
    with pytest.raises(SystemExit, match="not a regular file"):
        schedule.install(tmp_path, tmp_path / "state")
    assert target.read_text() == "keep\n" and plist.is_symlink()


@pytest.mark.macos("launchd")
def test_install_replaces_a_symlinked_launchd_output_file(tmp_path, monkeypatch):
    from stat import S_IMODE

    state = tmp_path / "state"
    state.mkdir()
    outside = tmp_path / "outside.log"
    outside.write_text("secret\n")
    outside.chmod(0o644)
    (state / schedule.OUTPUT_FILE).symlink_to(outside)
    monkeypatch.setattr(schedule.system, "SCHEDULER", "launchd")
    monkeypatch.setattr(schedule.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 0))
    schedule.install(tmp_path, state)
    log = state / schedule.OUTPUT_FILE
    assert not log.is_symlink() and log.is_file()
    assert S_IMODE(log.stat().st_mode) == 0o600
    assert outside.read_text() == "secret\n" and S_IMODE(outside.stat().st_mode) == 0o644


@pytest.mark.macos("the Desktop launcher")
def test_launcher_staging_does_not_follow_a_symlink(tmp_path):
    schedule.refresh_launcher(tmp_path, path="")
    p = schedule.launcher_path(tmp_path)
    p.write_bytes(p.read_bytes().replace(b"agent-sync rewrites", b"agent-sync re-writes"))
    outside = tmp_path / "outside.command"
    outside.write_text("keep\n")
    outside.chmod(0o644)
    staged = p.with_name(p.name + ".new")
    staged.symlink_to(outside)
    assert schedule.refresh_launcher(tmp_path, path="").startswith("updated")
    assert outside.read_text() == "keep\n" and outside.stat().st_mode & 0o777 == 0o644
    assert not staged.exists() and p.stat().st_mode & 0o111


@pytest.mark.macos("launchd")
def test_a_run_rewrites_a_launchd_plist_an_older_version_wrote(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setattr(schedule.system, "SCHEDULER", "launchd")
    loaded = []

    def run(args, **kwargs):
        loaded.append(args)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(schedule.subprocess, "run", run)
    monkeypatch.setattr(schedule, "command", lambda path=None: (["/opt/homebrew/bin/agent-sync"], None))
    assert schedule.refresh_unix(tmp_path, state) is None
    schedule.install(tmp_path, state)
    loaded.clear()
    assert schedule.refresh_unix(tmp_path, state) is None
    plist = schedule.plist_path(tmp_path)
    plist.write_text(plist.read_text().replace("3600", "60"))
    before = plist.read_text()
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.setenv("XPC_SERVICE_NAME", schedule.LABEL)     # inside the launchd job: a reload would stop it
    assert schedule.refresh_unix(tmp_path, state) is None
    assert plist.read_text() == before and loaded == []
    monkeypatch.delenv("XPC_SERVICE_NAME")
    assert schedule.refresh_unix(tmp_path, state, dry=True) == f"would update the launchd agent {schedule.LABEL}"
    assert plist.read_text() == before and loaded == []
    assert schedule.refresh_unix(tmp_path, state) == f"updated the launchd agent {schedule.LABEL}"
    assert "3600" in plist.read_text() and any(args[:2] == ["launchctl", "bootstrap"] for args in loaded)
    loaded.clear()
    assert schedule.refresh_unix(tmp_path, state) is None and loaded == []
    monkeypatch.setattr(schedule, "command", lambda path=None: (["python", "-m", "agent_sync"], "/src"))
    plist.write_text(plist.read_text().replace("3600", "60"))
    assert schedule.refresh_unix(tmp_path, state) is None


@pytest.mark.macos("launchd")
def test_a_launchd_reload_that_fails_is_a_warning_and_the_plist_uses_the_run_path(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setattr(schedule.system, "SCHEDULER", "launchd")
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.delenv("XPC_SERVICE_NAME", raising=False)
    failing = []

    def run(args, **kwargs):
        if failing and args[:2] == ["launchctl", "bootstrap"]:
            raise subprocess.CalledProcessError(5, args)
        return subprocess.CompletedProcess(args, 0)

    seen = []

    def command(path=None):
        seen.append(path)
        return ["/opt/homebrew/bin/agent-sync"], None

    monkeypatch.setattr(schedule.subprocess, "run", run)
    monkeypatch.setattr(schedule, "command", command)
    schedule.install(tmp_path, state)
    plist = schedule.plist_path(tmp_path)
    plist.write_text(plist.read_text().replace("3600", "60"))
    failing.append(True)
    seen.clear()
    line = schedule.refresh_unix(tmp_path, state, path="/run/path")
    assert line.startswith("WARN  ") and "launchd did not load it (exit 5)" in line
    assert "3600" in plist.read_text() and seen and set(seen) == {"/run/path"}


@pytest.mark.linux("systemd")
def test_a_run_rewrites_systemd_units_an_older_version_wrote(tmp_path, monkeypatch):
    monkeypatch.setattr(schedule.system, "SCHEDULER", "systemd")
    reloads = []

    def run(args, **kwargs):
        reloads.append(args)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(schedule.subprocess, "run", run)
    monkeypatch.setattr(schedule, "command", lambda path=None: (["/usr/bin/agent-sync"], None))
    assert schedule.refresh_unix(tmp_path, tmp_path / "state") is None
    schedule.install(tmp_path, tmp_path / "state")
    reloads.clear()
    assert schedule.refresh_unix(tmp_path, tmp_path / "state") is None
    timer = schedule.systemd_dir(tmp_path) / "agent-sync.timer"
    timer.write_text(timer.read_text().replace("1h", "2h"))
    assert schedule.refresh_unix(tmp_path, tmp_path / "state", dry=True) == (
        "would update the systemd user timer agent-sync")
    assert "2h" in timer.read_text() and reloads == []
    assert schedule.refresh_unix(tmp_path, tmp_path / "state") == "updated the systemd user timer agent-sync"
    assert "1h" in timer.read_text() and ["systemctl", "--user", "daemon-reload"] in reloads
