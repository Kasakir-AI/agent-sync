"""The schedule (hourly and at login; a run only works when the last one is 20+ hours old) and the launcher.

- macOS: a launchd agent, ~/Library/LaunchAgents/io.github.agent-sync.plist
- Linux: a systemd user timer, ~/.config/systemd/user/agent-sync.{service,timer}
- Windows: a Task Scheduler task, agent-sync, defined by ~/AppData/Local/agent-sync/task.xml. It runs
  `conhost.exe --headless agent-sync run --scheduled`, so no window opens for the run or for the programs it starts.
- Launcher (macOS and Windows): Agent Upkeep.command (macOS) or Agent Upkeep.cmd (Windows) on the Desktop, which
  runs the upkeep now with every step on screen. With `launcher = true` in the config, every run puts it back when it
  is missing and rewrites it when a new version writes it differently.
"""
from __future__ import annotations

import getpass
import os
import platform
import shlex
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple
from xml.sax.saxutils import escape

from . import __version__, backups, system

LABEL = "io.github.agent-sync"
OUTPUT_FILE = "launchd.out"   # where launchd sends the scheduled run's stdout and stderr
LAUNCHER_MARK = "# made by agent-sync install --launcher"
TASK = "agent-sync"           # the Task Scheduler task's name
SCHEDULED = False             # set by `agent-sync run --scheduled`, the command the Task Scheduler task runs
LAUNCHER = system.MACOS or system.WINDOWS     # where agent-sync can put a launcher on the Desktop


def command(path: str | None = None) -> tuple[list[str], str | None]:
    """How the schedule starts agent-sync, and the PYTHONPATH it needs (None: none).

    The `agent-sync` command on PATH (or on `path`) comes first: it is a link that stays put when Homebrew or pipx
    upgrade the package, while this Python's own path can change with every version. From a source checkout with
    no command installed, this Python runs this copy of the package."""
    exe = system.which("agent-sync", path=path)
    if exe:
        return [system.disk_name(exe)], None      # agent-sync.exe as the folder spells it, not PATHEXT's .EXE
    return [sys.executable, "-m", "agent_sync"], str(Path(__file__).resolve().parents[1])


def plist_path(home: Path) -> Path:
    return home / "Library/LaunchAgents" / f"{LABEL}.plist"


def systemd_dir(home: Path) -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME") if home == Path.home() else None
    return (Path(xdg) if xdg else home / ".config") / "systemd/user"


def task_path(home: Path) -> Path:
    return home / "AppData/Local/agent-sync/task.xml"


def started_this_run() -> bool:
    """True inside the launchd job (launchd names it in XPC_SERVICE_NAME), a systemd service, or the Task Scheduler
    task (`run --scheduled`)."""
    return SCHEDULED or os.environ.get("XPC_SERVICE_NAME") == LABEL or "INVOCATION_ID" in os.environ


def launcher_path(home: Path) -> Path:
    return system.desktop(home) / ("Agent Upkeep.cmd" if system.WINDOWS else "Agent Upkeep.command")


def plist(log_out: Path, path: str | None = None) -> str:
    cmd, pythonpath = command(path)
    args = "".join(f"<string>{escape(a)}</string>" for a in [*cmd, "run"])
    env = (f"\n  <key>EnvironmentVariables</key><dict><key>PYTHONPATH</key><string>{escape(pythonpath)}</string></dict>"
           if pythonpath else "")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key><array>{args}</array>{env}
  <key>StartInterval</key><integer>3600</integer>
  <key>RunAtLoad</key><true/>
  <key>ProcessType</key><string>Background</string>
  <key>LowPriorityIO</key><true/>
  <key>StandardOutPath</key><string>{escape(str(log_out))}</string>
  <key>StandardErrorPath</key><string>{escape(str(log_out))}</string>
</dict></plist>
"""


def unit_word(value: str, in_command: bool = True) -> str:
    """One double-quoted word for a systemd unit file: `%` starts a specifier there and, in a command line, `$` a
    variable, so both are doubled."""
    value = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return '"' + (value.replace("$", "$$") if in_command else value) + '"'


def systemd_units(path: str | None = None) -> dict[str, str]:
    cmd, pythonpath = command(path)
    exec_start = " ".join(unit_word(a) for a in [*cmd, "run"])
    env = f"Environment={unit_word(f'PYTHONPATH={pythonpath}', in_command=False)}\n" if pythonpath else ""
    return {
        "agent-sync.service": f"""[Unit]
Description=agent-sync: keep your AI coding agents in step
After=network-online.target

[Service]
Type=oneshot
{env}ExecStart={exec_start}
Nice=10
""",
        "agent-sync.timer": """[Unit]
Description=Run agent-sync hourly and soon after login (it works once every 20 hours)

[Timer]
OnStartupSec=2min
OnUnitActiveSec=1h
Persistent=true

[Install]
WantedBy=timers.target
""",
    }


def task(path: str | None = None) -> str:
    """The Task Scheduler task's definition. The run starts under `conhost.exe --headless`: it has a console, so the
    programs it starts open no window of their own, and nobody sees it. Its console looks like a terminal, so the
    run is told it was started by the schedule and never waits for an answer typed there. A source checkout runs
    with this Python's `-m`, which needs the checkout installed (`pip install -e`)."""
    cmd, _pythonpath = command(path)
    arguments = subprocess.list2cmdline(["--headless", *cmd, "run", "--scheduled"])
    user = escape(f"{os.environ['USERDOMAIN']}\\{os.environ['USERNAME']}"
                  if os.environ.get("USERDOMAIN") and os.environ.get("USERNAME") else getpass.getuser())
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Run agent-sync hourly and soon after login (it works once every 20 hours)</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{user}</UserId>
      <Delay>PT2M</Delay>
    </LogonTrigger>
    <TimeTrigger>
      <Enabled>true</Enabled>
      <StartBoundary>2026-01-01T00:00:00</StartBoundary>
      <Repetition>
        <Interval>PT1H</Interval>
      </Repetition>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT13H</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>conhost.exe</Command>
      <Arguments>{escape(arguments)}</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def launcher(path: str | None = None) -> str:
    if system.WINDOWS:
        return batch_launcher(path)
    cmd, pythonpath = command(path)
    start = " ".join(shlex.quote(a) for a in cmd)
    if pythonpath:
        start = f"PYTHONPATH={shlex.quote(pythonpath)} {start}"
    prompt = ("Press r to review differences between the tools, s to change the settings, "
              "l to open the log, p to list pending choices, or any other key to close this window. ")
    log = '"$HOME/Library/Logs/agent-sync.log"'
    return f"""#!/bin/bash
{LAUNCHER_MARK}
# Written by agent-sync {__version__}; agent-sync rewrites this file when a new version changes it.
# Double-click to run the upkeep now, with every step on screen.
printf '\\033]0;Agent Upkeep\\007'
{start} run --force --echo
status=$?
echo
[ "$status" -eq 0 ] && echo "Finished." || echo "Finished with problems (exit $status); see the lines above."
echo
read -n 1 -s -r -p "{prompt}" key
echo
case "$key" in
    r|R) {start} review ;;
    s|S) {start} config ;;
    l|L) if [ -f {log} ]; then open -t {log}
         else echo "The log is not there yet: $HOME/Library/Logs/agent-sync.log"; fi ;;
    p|P) {start} pending ;;
esac
"""


def batch_launcher(path: str | None = None) -> str:
    """The Windows launcher: a batch file that does what the macOS one does. A run rewrites this file while it runs,
    and cmd.exe reads a batch file a line at a time from where it left off, so everything it runs is one block in
    parentheses, which cmd.exe reads whole before it starts, ending in `exit /b`. It switches the console to UTF-8,
    so a path with letters outside the console's code page runs, and doubles each % in a path."""
    cmd, pythonpath = command(path)
    start = " ".join(f'"{arg}"' for arg in cmd).replace("%", "%%")   # quoted, so & ( ) in a path stay in it
    setup = f'set "PYTHONPATH={pythonpath.replace("%", "%%")}"\n' if pythonpath else ""
    prompt = "Press r to review differences between the tools, s to change the settings, or x to close."
    done = ("if errorlevel 1 (echo. & call echo Finished with problems, exit code %%errorlevel%%; "
            "see the lines above.) else (echo. & echo Finished.)")
    return f"""@echo off
chcp 65001 >nul
title Agent Upkeep
(
{setup}{start} run --force --echo
{done}
echo.
choice /c rsx /n /m "{prompt}"
if errorlevel 3 exit /b
if errorlevel 2 ({start} config) else ({start} review)
exit /b
)
rem {LAUNCHER_MARK}
rem Written by agent-sync {__version__}; agent-sync rewrites this file when a new version changes it.
rem Double-click to run the upkeep now, with every step on screen.
"""


def write_regular(path: Path, text: str, *, encoding: str = "utf-8", newline: str = "\n",
                  mode: int = 0o644) -> None:
    """Replace `path` with `text`. A symlink or anything that is not a regular file is refused."""
    if system.is_link(path) or (path.exists() and not path.is_file()):
        raise SystemExit(f"{path} is not a regular file")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline=newline) as file:
            file.write(text)
        os.chmod(temp, mode)
        system.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def refresh_launcher(home: Path, dry: bool = False, path: str | None = None) -> str | None:
    """Put the launcher on the Desktop, or rewrite it when this version writes it differently.
    Returns a change line, a "WARN ..." line when a file agent-sync did not make has its name, or None."""
    p = launcher_path(home)
    text = launcher(path)
    if p.exists() and LAUNCHER_MARK not in p.read_text(errors="replace", encoding="utf-8-sig"):
        return f"WARN  {p} has the Desktop launcher's name, but agent-sync did not make it; left alone"
    if p.exists() and p.read_text(encoding="utf-8-sig") == text:
        return None
    verb = ("would update" if p.exists() else "would add") if dry else ("updated" if p.exists() else "added")
    if not dry:
        p.parent.mkdir(parents=True, exist_ok=True)
        backups.save(p, follow=True)
        # A new file renamed over the old one, never the old one rewritten: the launcher may be the script running
        # this, and bash goes on reading the file it opened, so it must stay as it was until bash is done.
        new = p.with_name(p.name + ".new")
        if system.is_link(new) or new.exists():
            if new.is_dir() and not system.is_link(new):
                raise SystemExit(f"{new} is not a regular file")
            new.unlink()
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | system.NOFOLLOW | getattr(os, "O_BINARY", 0)
        fd = os.open(new, flags, 0o755)
        try:
            ending = "\r\n" if system.WINDOWS else "\n"
            data = text.replace("\n", ending).encode("utf-8")
            while data:
                data = data[os.write(fd, data):]
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o755)
        finally:
            os.close(fd)
        if not hasattr(os, "fchmod"):
            new.chmod(0o755)
        try:
            system.replace(new, p)
        finally:
            if system.is_link(new) or new.exists():
                new.unlink()
    return f"{verb} the Desktop launcher {p}"


def refresh_task(home: Path, dry: bool = False, path: str | None = None) -> str | None:
    """Rewrite the Task Scheduler task when this version defines it differently, so a fix to it reaches a task made
    by an older version. Only an installed task with the agent-sync program on `path` is rewritten: a run from a
    source checkout leaves the task as `install` made it. Returns a change line, or None."""
    p = task_path(home)
    if not p.exists() or command(path)[1] is not None:
        return None
    if p.read_text(encoding="utf-16", errors="replace") == task(path):
        return None
    if not dry:
        backups.save(p)
        try:
            _task_install(home, home, path)
        except SystemExit as refused:
            return (f"WARN  {str(refused).rstrip('.')}. The task keeps its old definition until this works. "
                    "If a program run as administrator made it, run `agent-sync install` once in PowerShell opened "
                    "as administrator")
    return f"{'would update' if dry else 'updated'} the Task Scheduler task {TASK}"


def refresh_unix(home: Path, state_dir: Path, dry: bool = False, path: str | None = None) -> str | None:
    """Rewrite the launchd plist or systemd units when this version writes them differently. Only an installed
    schedule with the agent-sync program on `path` is rewritten. Reloads the scheduler only when a file changed."""
    if command(path)[1] is not None or not installed(home):
        return None
    if system.SCHEDULER == "launchd":
        if started_this_run():      # reloading launchd here would stop this very run; a run from a terminal does it
            return None
        p = plist_path(home)
        if system.is_link(p) or not p.is_file():
            return f"WARN  {p} is not a regular file; left alone"
        wanted = plist(state_dir / OUTPUT_FILE, path)
        if p.read_text(encoding="utf-8-sig") == wanted:
            return None
        if not dry:
            backups.save(p)
            write_regular(p, wanted)
            try:
                _launchd_load(home)
            except subprocess.CalledProcessError as error:
                return (f"WARN  updated {p}, but launchd did not load it (exit {error.returncode}); "
                        "run `agent-sync install`")
        return f"{'would update' if dry else 'updated'} the launchd agent {LABEL}"
    if system.SCHEDULER == "systemd":
        folder = systemd_dir(home)
        units = systemd_units(path)
        changed = False
        for name, text in units.items():
            target = folder / name
            if system.is_link(target) or (target.exists() and not target.is_file()):
                return f"WARN  {target} is not a regular file; left alone"
            if not target.is_file() or target.read_text(encoding="utf-8-sig") != text:
                changed = True
        if not changed:
            return None
        if not dry:
            for name, text in units.items():
                target = folder / name
                if target.is_file():
                    backups.save(target)
                write_regular(target, text)
            try:
                subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
            except subprocess.CalledProcessError as error:
                return (f"WARN  updated {folder}, but systemd did not reload it (exit {error.returncode}); "
                        "run `agent-sync install`")
        return f"{'would update' if dry else 'updated'} the systemd user timer agent-sync"
    return None


class Backend(NamedTuple):
    """One scheduler: put the schedule in place (returning what to tell the user), remove it, and whether it is in
    place."""
    install: Callable[[Path, Path], list[str]]
    uninstall: Callable[[Path], list[str]]
    installed: Callable[[Path], bool]


def _launchd_output(path: Path) -> None:
    """Keep the scheduled run's output in a regular file only the user can read. A link is replaced, never followed."""
    if system.is_link(path) or (path.exists() and not path.is_file()):
        if path.is_dir() and not system.is_link(path):
            raise SystemExit(f"{path} is not a regular file")
        path.unlink()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | system.NOFOLLOW, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise SystemExit(f"{path} is not a regular file")
        os.fchmod(fd, 0o600)
    finally:
        os.close(fd)


def _launchd_load(home: Path) -> None:
    p = plist_path(home)
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True)
    subprocess.run(["launchctl", "bootstrap", domain, str(p)], check=True)


def _launchd_install(home: Path, state_dir: Path) -> list[str]:
    p = plist_path(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    state_dir.chmod(0o700)
    _launchd_output(state_dir / OUTPUT_FILE)    # launchd creates it world-readable otherwise
    write_regular(p, plist(state_dir / OUTPUT_FILE))
    _launchd_load(home)
    return [f"Scheduled: {p} (hourly and at login)"]


def _launchd_uninstall(home: Path) -> list[str]:
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
    if plist_path(home).exists():
        plist_path(home).unlink()
        return ["Schedule removed."]
    return []


def _systemd_install(home: Path, _state_dir: Path) -> list[str]:
    d = systemd_dir(home)
    d.mkdir(parents=True, exist_ok=True)
    for name, text in systemd_units().items():
        write_regular(d / name, text)
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", "--now", "agent-sync.timer"], check=True)
    return [f"Scheduled: {d}/agent-sync.timer (hourly and after login). "
            "To keep it running while you are logged out: loginctl enable-linger"]


def _systemd_uninstall(home: Path) -> list[str]:
    done = []
    subprocess.run(["systemctl", "--user", "disable", "--now", "agent-sync.timer"], capture_output=True)
    for name in systemd_units():
        if (systemd_dir(home) / name).exists():
            (systemd_dir(home) / name).unlink()
            done.append(f"Removed {systemd_dir(home) / name}")
    subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
    return done


def _task_install(home: Path, _state_dir: Path, path: str | None = None) -> list[str]:
    """Register the task. task.xml keeps the definition Task Scheduler last accepted, so a refused one is retried."""
    p = task_path(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    new = p.with_name("task.new.xml")
    if system.is_link(new) or new.exists():
        if new.is_dir() and not system.is_link(new):
            raise SystemExit(f"{new} is not a regular file")
        new.unlink()
    write_regular(new, task(path), encoding="utf-16")     # schtasks refuses a UTF-8 file
    made = subprocess.run(["schtasks", "/Create", "/TN", TASK, "/XML", str(new), "/F"], capture_output=True,
                          encoding="utf-8", errors="replace")
    if made.returncode:
        new.unlink(missing_ok=True)
        raise SystemExit(f"Task Scheduler refused the task: {(made.stderr or made.stdout).strip()}")
    try:
        if system.is_link(p) or (p.exists() and not p.is_file()):
            raise SystemExit(f"{p} is not a regular file")
        system.replace(new, p)          # retries while another program, such as a virus scanner, holds the file
    finally:
        new.unlink(missing_ok=True)
    return [f"Scheduled: Task Scheduler task {TASK} (hourly and at login)"]


def _task_uninstall(home: Path) -> list[str]:
    # schtasks fails when there is no such task, which leaves nothing to remove
    subprocess.run(["schtasks", "/Delete", "/TN", TASK, "/F"], capture_output=True)
    if task_path(home).exists():
        task_path(home).unlink()
        return ["Schedule removed."]
    return []


BACKENDS = {
    "launchd": Backend(_launchd_install, _launchd_uninstall, lambda home: plist_path(home).exists()),
    "systemd": Backend(_systemd_install, _systemd_uninstall,
                       lambda home: (systemd_dir(home) / "agent-sync.timer").exists()),
    "task-scheduler": Backend(_task_install, _task_uninstall, lambda home: task_path(home).exists()),
}


def install(home: Path, state_dir: Path, with_launcher: bool = False) -> list[str]:
    if system.SCHEDULER is None:
        raise SystemExit(f"No scheduler support for {platform.system()}; run `agent-sync run` from your own "
                         "scheduler.")
    done = BACKENDS[system.SCHEDULER].install(home, state_dir)
    if with_launcher:
        if not LAUNCHER:
            done.append("The Desktop launcher is for macOS and Windows; run `agent-sync run --force --echo` instead.")
        else:
            line = refresh_launcher(home)
            if line and line.startswith("WARN"):
                done.append(line.removeprefix("WARN  "))
            else:
                done.append(f"Launcher: {launcher_path(home)} (double-click to run now; kept up to date by every run)")
    return done


def uninstall(home: Path) -> list[str]:
    done = BACKENDS[system.SCHEDULER].uninstall(home) if system.SCHEDULER else []
    p = launcher_path(home)
    if p.exists() and LAUNCHER_MARK in p.read_text(encoding="utf-8-sig"):
        p.unlink()
        done.append(f"Removed {p}")
    return done or ["Nothing was installed."]


def installed(home: Path) -> bool:
    return bool(system.SCHEDULER) and BACKENDS[system.SCHEDULER].installed(home)
