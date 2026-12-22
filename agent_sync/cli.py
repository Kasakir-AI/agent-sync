"""agent-sync: keep your agents in step.

    agent-sync run [--force] [--echo]   do the upkeep (only when the last run is 20+ hours old, unless --force;
                                        prints each step when started from a terminal)
    agent-sync run --dry-run            show everything a run would change, and change nothing
    agent-sync install [--launcher]     schedule it: hourly + at login, so a missed day catches up
                                        (macOS launchd, a Linux systemd user timer or Windows Task Scheduler);
                                        --launcher adds a double-click "Agent Upkeep" to the Desktop
    agent-sync launcher                 put the double-click "Agent Upkeep" on the Desktop (macOS, Windows); every run
                                        then keeps it there and up to date
    agent-sync uninstall                remove the schedule and the launcher
    agent-sync setup [--dry-run] [--yes] discover agents and install missing prerequisites and enabled CLIs
    agent-sync config                   change the settings by answering questions (also: agent-sync settings)
    agent-sync agents                   list supported agents and offer to enable installed agents
    agent-sync agents add <id>...       choose agents to keep in step
    agent-sync agents remove <id>...    stop keeping agents in step and leave their files in place
    agent-sync inventory [--json]       show loaded plugins, MCP servers, skills, and upkeep findings
    agent-sync pending [--json]         list pending choices and unacknowledged warnings
    agent-sync status [--json]          last run, log location, enabled CLI versions
    agent-sync audit [--json]           check the skills and MCP servers the agents load for credentials, curl | sh
                                        and paths outside the skill (exit 1 with findings)
    agent-sync review [--no-open]        compare settings and choose which versions to keep in a local page
    agent-sync review --list             print the comparison and recommendations in the terminal
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
import urllib.request
from collections import Counter
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path

from . import (
    __version__,
    agents,
    audit,
    backups,
    checks,
    cleanup,
    duplicates,
    instructions,
    inventory,
    mcp,
    membership,
    memory,
    notify,
    pending,
    plugins,
    review,
    roles,
    schedule,
    skills,
    statuslines,
    streaks,
    system,
    tools,
    writes,
)
from .config import Config, load, save_setting
from .locking import run_lock
from .log import ACK_AGE, ACK_FILE, LAST_RUN, Log, WarningAcks, took
from .registry import TOOLS

DUE_HOURS = 20


def online() -> bool:
    try:
        urllib.request.urlopen("https://github.com", timeout=15).close()
        return True
    except OSError:
        return False


def hours(n: float) -> str:
    return "under an hour" if n < 1 else f"{n:.0f} hour{'' if round(n) == 1 else 's'}"


def run(force: bool, echo: bool, dry: bool = False) -> int:
    cfg = load()
    echo = echo or (sys.stdout.isatty() and not schedule.SCHEDULED)   # the task's hidden console is a TTY
    later: list[tuple[Log, list[str], dict[str, str], list[str]]] = []
    asks: list[tuple[Log, str, str, notify.Choice, tuple[str, str]]] = []
    with ExitStack() as stack:
        work = cfg.state_dir
        if dry:
            # Keep both the package checkouts and npm downloads out of the real state directories.
            work = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="agent-sync-dry.")))
            cache = os.environ.get("npm_config_cache")
            if cache is None:
                stack.callback(os.environ.pop, "npm_config_cache", None)
            else:
                stack.callback(os.environ.__setitem__, "npm_config_cache", cache)
            os.environ["npm_config_cache"] = str(work / "npm-cache")
        if not stack.enter_context(run_lock(work / "lock")):
            if echo:
                print("another agent-sync run is in progress")
            return 0
        code = upkeep(cfg, log=Log(cfg.log_file, echo=echo or dry,
                                   write=not dry and not system.is_link(cfg.log_file)),
                      work=work, force=force, dry=dry, stack=stack, later=later, asks=asks)
    for log, warnings, questions, problems in later:
        ask_after(cfg, log, warnings, questions, problems)
    for log, setting, key, choice, waiting in asks:
        answer_after(cfg, log, setting, key, choice, waiting)
    return code


def ask_after(cfg: Config, log: Log, warnings: list[str], questions: dict[str, str],
              problems: list[str] | None = None) -> None:
    """Show the window after the run has finished. One window at a time; the answer waits for the run lock."""
    asking = cfg.state_dir / "asking"
    try:
        asking.mkdir(mode=system.PRIVATE_MODE, exist_ok=True)
        system.private_folder(asking)
    except OSError:
        return
    with system.lock(asking) as held:
        if not held:
            log("info", "a question is already waiting for an answer")
            return
        approved, acknowledged = notify.deliver(cfg, log, warnings, questions, problems or [])
        save_answer(cfg, warnings, approved, acknowledged)


def answer_after(cfg: Config, log: Log, setting: str, key: str, choice: notify.Choice,
                 waiting: tuple[str, str]) -> None:
    """Ask a one-time choice after the run lock is released, then save the answer. With no answer, `waiting` is
    logged (a warning stays a warning) and the Inbox gets the question."""
    asking = cfg.state_dir / "asking"
    try:
        asking.mkdir(mode=system.PRIVATE_MODE, exist_ok=True)
        system.private_folder(asking)
    except OSError:
        answer = None
    else:
        with system.lock(asking) as held:
            if not held:
                log("info", "a question is already waiting for an answer")
            answer = notify.ask(cfg, log, choice) if held else None
    if answer is None:
        if waiting[0] != "info" and cfg.notify:     # with notify off, the run logged it already
            log(*waiting)
        notify.ask_in_inbox(cfg, log, choice, key)
        return
    while True:
        with run_lock(cfg.state_dir / "lock") as held:
            if held:
                save_setting(cfg.home, setting, answer)
                setattr(cfg, setting, answer)
                return
        time.sleep(0.2)


def save_answer(cfg: Config, warnings: list[str], approved: set[str], acknowledged: bool) -> None:
    if not approved and not acknowledged:
        return
    while True:
        with run_lock(cfg.state_dir / "lock") as held:
            if held:
                if acknowledged:
                    WarningAcks(cfg.state_dir).save(warnings)
                if approved:
                    entries = pending.load(cfg.state_dir)
                    for key in approved:
                        if key in entries:
                            entries[key]["approved"] = True
                    if any(key in entries for key in approved):
                        system.write_private_json(cfg.state_dir / pending.FILENAME, entries)
                return
        time.sleep(0.2)


def upkeep(cfg: Config, log: Log, work: Path, force: bool, dry: bool, stack: ExitStack,
           later: list[tuple[Log, list[str], dict[str, str], list[str]]] | None = None,
           asks: list | None = None) -> int:
    started = time.monotonic()
    now = datetime.now()
    stamp = cfg.state_dir / "last-run"
    root = cfg.state_dir / "backups"
    removals, saved = None, None
    batch = ExitStack()
    finished = False
    try:
        try:
            age = None if system.is_link(stamp) else now.timestamp() - stamp.stat().st_mtime
        except FileNotFoundError:
            age = None
        if system.is_link(stamp):
            log("WARN", f"skipped symlink {stamp}")
        if not (force or dry) and age is not None and age < DUE_HOURS * 3600:
            if log.echo or not schedule.started_this_run():
                print(f"The last run was {hours(age / 3600)} ago; the next is due in "
                      f"{hours(DUE_HOURS - age / 3600)}. Run `agent-sync run --force` to run now.")
        else:
            if not dry:
                saved = batch.enter_context(backups.during(cfg.home, root, now=now))
            guarded(log, "memory-sharing choice", lambda: ask_to_share_memory(cfg, log, dry, stack, asks))
            found = membership.untracked(cfg, membership.available(cfg))
            if found:
                names = ", ".join(TOOLS[agent].name for agent in found)
                log("info", f"Installed outside sync: {names}. "
                    f"Run `agent-sync agents add {' '.join(found)}` to add them.")
            if not online():
                log("skip", "no network; will try again at the next scheduled check")
            else:
                removals = stack.enter_context(pending.during(cfg.state_dir, cfg.keep_installed, log, dry, scoped=True))
                log("start", f"agent-sync {__version__}, source of truth: {cfg.source}"
                    + ("  (dry run: nothing is changed)" if dry else ""))
                updates = tools.UpdateState()
                cfg.skills_cli = tools.skills_cli(cfg, log, updates, dry=dry) or ""
                if cfg.skills_cli:
                    log("info", f"skills tool: {tools.skills(cfg.skills_cli, '--version')[1]}")
                with streaks.tracking(cfg.state_dir, write=not dry):
                    steps(cfg, log, work, dry, updates, removals, stack, asks)
    finally:
        try:
            guarded(log, "backup finalization", batch.close)
        finally:
            clean_up(cfg, log, saved.folder if saved else None, dry, now)

    acknowledgements = WarningAcks(cfg.state_dir)
    warnings = acknowledgements.unseen(log.warnings)
    questions = removals.questions() if removals is not None else {}
    problems = list(log.failures)
    code = 1 if log.problems else 0
    elapsed = time.monotonic() - started
    if dry:
        for warning in warnings:
            print(f"WARN  {warning}")
        for what in questions.values():
            print(f"Would ask: {pending.question(what)} [y/N]")
        if warnings:
            print("Would ask: Press Enter once you have read the warnings")
        log("done", f"dry run finished, nothing was changed. A real run: {log.summary()}, {took(elapsed)}")
        log.finish_screen(elapsed)
        return 0
    if not notify.in_terminal():
        if log.echo:
            for warning in warnings:
                print(f"WARN  {warning}")
        if removals is not None:
            finish_run(cfg, log, stamp, saved, elapsed)
            finished = True
        if later is not None and not log.echo and (warnings or questions or problems):
            later.append((log, warnings, questions, problems))
        if finished:
            log.finish_screen(elapsed)
        return code
    approved, acknowledged = notify.deliver(cfg, log, warnings, questions)
    if acknowledged:
        acknowledgements.save(warnings)
    if removals is not None:
        for key in approved:
            removals.seen[key]["approved"] = True
        finish_run(cfg, log, stamp, saved, elapsed)
        finished = True
    if finished:
        log.finish_screen(elapsed)
    return code


def finish_run(cfg: Config, log: Log, stamp: Path, saved, elapsed: float) -> None:
    touch_stamp(stamp, log)
    write_last_run(cfg, log)
    summary = f", backups: {saved.folder}" if saved and saved.folder else ""
    log("done", f"agent-sync finished: {log.summary()}{summary}, {took(elapsed)}")


def touch_stamp(path: Path, log: Log) -> None:
    if system.is_link(path):
        log("WARN", f"skipped symlink {path}")
        return
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | system.NOFOLLOW, 0o600)
    except OSError as error:
        log("WARN", f"could not update {path}: {error}")
        return
    try:
        if os.utime in os.supports_fd:
            os.utime(fd)
    finally:
        os.close(fd)
    if os.utime not in os.supports_fd:      # Windows sets times by path; it has no links to refuse there anyway
        os.utime(path)


def write_last_run(cfg: Config, log: Log) -> None:
    path = cfg.state_dir / LAST_RUN
    previous = [] if system.is_link(path) else system.read_json(path).get("warnings")
    warnings = list(log.warnings)
    if log.problems and isinstance(previous, list):
        warnings = list(dict.fromkeys([*(item for item in previous if isinstance(item, str)), *warnings]))
    system.write_private_json(path, {
        "finished": datetime.now().astimezone().isoformat(timespec="seconds"),
        "version": __version__,
        "warnings": warnings,
        "problems": log.problems,
        "problem_lines": list(log.failures),
    })


def clean_up(cfg: Config, log: Log, current: Path | None, dry: bool, now: datetime) -> None:
    root = cfg.state_dir
    cutoff = now.timestamp() - ACK_AGE
    guarded(log, "backup retention",
            lambda: backups.prune(root / "backups", cfg.backup_days, cfg.backup_max_mb, current, dry, log, now=now))
    guarded(log, "package cache retention", lambda: cleanup.prune_packages(root / "packages", cfg.skill_packages,
                                                                          dry, log))
    for name in (ACK_FILE, notify.INBOX_FILE):
        guarded(log, name, lambda name=name: cleanup.prune_records(root / name, cutoff, dry, log))

    guarded(log, "scheduler output", lambda: cleanup.trim_output(root / schedule.OUTPUT_FILE, dry, log))

    def prune_log() -> None:
        if count := log.prune(cfg.log_days, now, dry=dry):
            log("info", f"{'Would delete' if dry else 'Deleted'} {count} expired log lines")
    guarded(log, "log retention", prune_log)


GUARDED = (OSError, ValueError, TypeError, KeyError)   # JSON and Unicode decode errors are ValueErrors


DUPLICATES = notify.Choice(        # the one-time fix_duplicates question
    "agent-sync: remove exact duplicate skills?",
    "Turn on automatic removal of exact duplicate skills and MCP entries?",
    "agent-sync removes a loose skill folder or a repeated MCP entry only when an identical copy that gets updates "
    "exists and every agent keeps loading it. It backs the copy up first.\n"
    "You can change this later with fix_duplicates in config.toml.",
    "Turn on", "Leave it off")


def ask_once(cfg: Config, log: Log, dry: bool, stack: ExitStack, setting: str, key: str, choice: notify.Choice,
             waiting: tuple[str, str], asks: list | None = None) -> None:
    """Ask `choice` while `setting` is unset and save the answer, yes or no, so it is never asked again. With no
    answer the setting stays unset, `waiting` (a log kind and line) says so, and the Inbox gets the question, whose
    buttons run `agent-sync pending --approve/--keep key`. A scheduled run does not wait here: the question is asked
    after the lock is released."""
    if dry:
        log("info", f"Would ask: {choice.question} [y/N]")
        return
    if not notify.in_terminal():
        log(waiting[0] if not cfg.notify else "info", waiting[1])   # asked once this run has finished
        if asks is not None:
            asks.append((log, setting, key, choice, waiting))
        else:
            stack.callback(notify.ask_in_inbox, cfg, log, choice, key)
        return
    answer = notify.ask(cfg, log, choice)
    if answer is None:
        log(*waiting)
        stack.callback(notify.ask_in_inbox, cfg, log, choice, key)
        return
    save_setting(cfg.home, setting, answer)
    setattr(cfg, setting, answer)


def ask_to_share_memory(cfg: Config, log: Log, dry: bool, stack: ExitStack, asks: list | None = None) -> None:
    if (question := memory.question(cfg)) is not None:
        ask_once(cfg, log, dry, stack, "mirror_memory", memory.CHOICE,
                 notify.Choice("agent-sync: share memory notes?", question, "", "Share", "Don't share"),
                 ("info", "Memory sharing is waiting for your choice. No memory was shared this run."), asks)


def ask_to_fix_duplicates(cfg: Config, log: Log, dry: bool, stack: ExitStack, asks: list | None = None) -> None:
    if cfg.fix_duplicates is None:
        ask_once(cfg, log, dry, stack, "fix_duplicates", duplicates.SETTING, DUPLICATES,
                 ("WARN", "Removing exact duplicates is waiting for your choice: duplicates stay until you answer. "
                          f"Answer the question, run `agent-sync pending --approve {duplicates.SETTING}` (or --keep), "
                          "or set fix_duplicates in config.toml."), asks)


def guarded(log: Log, label: str, action: Callable[[], object], *owners: str) -> None:
    """Run one step; a step that fails logs FAIL and the run goes on with the next."""
    run = pending.current.get() if owners else None
    before = log.problems, log.kinds["skip"]
    started = time.monotonic()
    if run is not None:
        run.step_incomplete = False
    try:
        action()
    except writes.Raced as raced:
        log("WARN", str(raced))
    except GUARDED as error:
        log("FAIL", f"{label}: {error}")
    else:
        if (run is not None and run.completed is not None and not run.step_incomplete
                and before == (log.problems, log.kinds["skip"])):
            run.completed.update(owners)
    finally:
        log("time", f"{label} {took(time.monotonic() - started)}")


def update_skills(cfg: Config, log: Log, work: Path, dry: bool) -> None:
    home, enabled = cfg.home, cfg.agents
    sources = {str(meta.get("source")) for meta in skills.locked(home).values() if meta.get("source")}
    kept, allowed = collision_answers(cfg, sources)
    if dry:
        tools.update_skills(log, dry, cfg.skills_cli, home=home, enabled=enabled, hold=kept)
        return
    # the updater writes to every agent it finds installed, not only the enabled ones
    with skills.guard_installs(home, tuple(TOOLS), sources, set(allowed.values()), work) as guard:
        guard.failed = not tools.update_skills(log, dry, cfg.skills_cli, home=home, enabled=enabled, hold=kept)
    settle_collisions(log, guard, {})        # an approval stays until a package install applies it


def log_duplicates(log: Log, acks: WarningAcks, lines, *, dry: bool = False) -> None:
    """An acknowledged duplicate is a note until a source is added or removed."""
    matched = []
    for line in lines:
        head, _, rest = line.partition("  ")
        if head in ("WARN", "skip", "info", "FAIL", "dry"):
            log(head, rest)
        elif acks.key(line) in acks.entries:
            log("info", line)
            matched.append(line)
        else:
            log("WARN", line)
    if matched and not dry:
        acks.save(matched)


def steps(cfg: Config, log: Log, work: Path, dry: bool, updates: tools.UpdateState, removals: pending.Run,
          stack: ExitStack, asks: list | None = None) -> None:
    """Every upkeep step, each in its own guard. Plugins update first, so the checks after them see one state."""
    home, enabled, acks = cfg.home, cfg.agents, WarningAcks(cfg.state_dir)
    if cfg.launcher and schedule.LAUNCHER:
        guarded(log, "Desktop launcher",
                lambda: log.lines(filter(None, [schedule.refresh_launcher(home, dry, tools.PATH)])))
    if system.SCHEDULER:
        guarded(log, "schedule", lambda: log.lines(filter(None, [
            schedule.refresh_task(home, dry, tools.PATH) if system.SCHEDULER == "task-scheduler"
            else schedule.refresh_unix(home, cfg.state_dir, dry, tools.PATH)])))
    if cfg.skills_cli:          # empty: no skills CLI release is known this run
        guarded(log, "skill packages", lambda: sync_packages(cfg, log, work, dry), "skill", "agent")
        guarded(log, "skills update", lambda: update_skills(cfg, log, work, dry))
    if cfg.update_plugins:
        guarded(log, "plugin updates", lambda: tools.update_plugins(log, dry, home, enabled=enabled))
        if ("codex" in enabled and system.which("codex", path=tools.PATH)
                and (not dry or tools.started("codex", home))):
            guarded(log, "Codex's own plugins",
                    lambda: plugins.own_versions(home, dry, log, enabled=enabled, state_dir=cfg.state_dir), "plugin")
    stack.enter_context(inventory.snapshot())

    if cfg.mirror_skills:
        def mirror_skills() -> None:
            log.lines(skills.mirror(home, cfg.source, cfg.skip_skills, dry, enabled=enabled))
            log("ok", "your own skills mirrored")
        guarded(log, "your own skills", mirror_skills, "skill-copy")

    guarded(log, "duplicate removal setting", lambda: ask_to_fix_duplicates(cfg, log, dry, stack, asks))
    fix = cfg.fix_duplicates is True

    def duplicate_skills() -> None:
        fixes = duplicates.removable(home, cfg.source, cfg.allow_duplicate_skills,
                                     enabled=enabled) if fix else []
        log.lines(duplicates.remove(fixes, dry))
        found = duplicates.report(home, cfg.allow_duplicate_skills, enabled=enabled, without=fixes if dry else ())
        log_duplicates(log, acks, found, dry=dry)
        if not found:
            log("ok", "no tool loads a skill twice")
    guarded(log, "duplicate skills check", duplicate_skills)
    guarded(log, "duplicate plugins check",
            lambda: log_duplicates(log, acks, plugins.twice(home, enabled=enabled), dry=dry))
    if cfg.mirror_roles:
        def mirror_roles() -> None:
            log.lines(roles.mirror(home, cfg.source, dry, enabled=enabled))
            log("ok", "model roles mirrored")
        guarded(log, "model roles", mirror_roles)
    if cfg.mirror_mcp:
        def mcp_versions() -> None:
            log.lines(mcp.pins(home, dry, enabled=enabled, keep=cfg.keep_mcp_versions,
                               latest=updates.npm.latest, released=updates.npm.released,
                               major=cfg.mcp_major_updates))

        failed = log.problems
        guarded(log, "MCP repair", lambda: log.lines(writes.repair_mcp(home, cfg, dry)))
        guarded(log, "MCP duplicates", lambda: log.lines(mcp.dedupe(home, dry, enabled=enabled, source=cfg.source)))
        guarded(log, "MCP versions", mcp_versions)
        guarded(log, "MCP servers", lambda: log.lines(mcp.mirror(home, cfg.source, dry, enabled=enabled)))
        if log.problems == failed:
            log("ok", "MCP servers mirrored")
    guarded(log, "duplicate MCP servers check", lambda: log.lines(mcp.same_server_twice(
        home, dry, enabled=enabled, source=cfg.source, fix=fix)))
    if cfg.mirror_instructions:
        def mirror_instructions() -> None:
            changes = instructions.mirror(home, cfg.source, dry, review.baseline_file(cfg), enabled=enabled)
            log.lines(changes)
            if not any(line.startswith("WARN  ") for line in changes):
                log("ok", "global instructions mirrored")
        guarded(log, "global instructions", mirror_instructions, "instructions", "instruction")
    if cfg.mirror_memory:
        guarded(log, "shared memory", lambda: log.lines(memory.mirror(
            home, dry, enabled=enabled, private_memory=cfg.private_memory, share_memory=cfg.share_memory)), "memory")
    elif cfg.mirror_memory is False:
        guarded(log, "shared memory", lambda: log.lines(memory.mirror(
            home, dry, enabled=TOOLS, sharing=False)), "memory")
    if cfg.status_line:
        guarded(log, "status line", lambda: log.lines(statuslines.apply(home, dry, cfg, removals)),
                *(f"statusline:{tool}" for tool in enabled if tool not in statuslines.SKIPPED))
    guarded(log, "settings review", lambda: log_review(cfg, log))
    guarded(log, "old agent-sync entry", lambda: tools.remove_old_tool(log, dry))
    if cfg.update_mcp_programs:
        guarded(log, "MCP programs", lambda: tools.update_mcp_programs(log, cfg, dry, state=updates))
    guarded(log, "global tools", lambda: tools.update_global_tools(log, cfg, dry, state=updates))
    if cfg.update_clis:
        guarded(log, "CLI updates", lambda: tools.update_clis(log, cfg, dry, state=updates))
        guarded(log, "Plannotator update", lambda: tools.update_plannotator(log, cfg, dry))
        guarded(log, "git and Node",
                lambda: tools.update_prerequisites(log, dry, state=updates, majors=cfg.global_major_updates))
    guarded(log, "extra steps", lambda: tools.extra_steps(log, cfg.extra_steps, dry))
    if cfg.update_self:
        def update_self() -> None:
            if tools.update_self(log, dry, state=updates) and cfg.launcher and schedule.LAUNCHER:
                # the new version writes its own launcher now, not at the next run
                exe = system.which("agent-sync", path=tools.PATH)
                if exe:
                    backups.save(schedule.launcher_path(home), follow=True)
                    tools.act(log, dry, "Desktop launcher from the new version", [exe, "launcher"])
        guarded(log, "agent-sync update", update_self)
    guarded(log, "model check", lambda: log.lines(checks.unwanted_models(home, cfg.warn_models, enabled=enabled),
                                                  "WARN"))


def sync_packages(cfg: Config, log: Log, work: Path, dry: bool) -> None:
    root = work / "packages"
    if system.is_link(root) or not cfg.skill_packages:
        pending.incomplete()
        return
    taken: set[str] = set()
    packages = []

    def safe_skill(name: str) -> bool:
        # One argv word, no shell: only option-like names, wildcards and control characters could misfire.
        if (name.strip() and not name.startswith("-") and name not in {"*", "."}
                and not re.search(r"[\x00-\x1f\\]", name)):
            return True
        log("WARN", f"invalid skill name {name!r}; skipped")
        return False

    for package in cfg.skill_packages:
        checkout = root / cleanup.checkout_name(package)
        if system.is_link(checkout):
            pending.incomplete()
            continue
        code, out = tools.checkout(package, checkout)
        label = f"fetch {package}"
        if code == 0:
            streaks.succeed(label)
            log("ok", label)
        else:
            log(streaks.fail(label), f"{label}: {out}")
        if code:
            pending.incomplete()
            continue
        names, gone = skills.package_choice(cfg.home, package, checkout, taken)
        packages.append((package, checkout, names))
        removals = {name: f"{package} ships it, but an earlier package has that name" for name in gone}
        if cfg.remove_dropped_skills:
            for name in skills.dropped(cfg.home, package, checkout):
                removals.setdefault(name, f"no longer in {package}")
        for name, reason in removals.items():
            if not safe_skill(name):
                continue
            what = f"skill {name} ({reason})"
            key = f"skill:{name}"
            if pending.due(key, what) and not dry:
                skills.backup_installs(cfg.home, cfg.agents, {name, skills.install_name(name)})
                if tools.act(log, dry, f"remove {what}", tools.remove_args(cfg.skills_cli, name, enabled=cfg.agents)):
                    pending.removed(key)

    installed = skills.locked(cfg.home)
    for package, checkout, names in packages:
        shipped = skills.shipped(checkout) if names is None else names
        blocked = {skills.installed_name(name, meta) for name, meta in installed.items()
                   if meta.get("source") in cfg.skill_packages and meta.get("source") != package}
        unsafe = {name for name in shipped if not safe_skill(name)}
        kept, allowed = collision_answers(cfg, {package}, shipped)
        if blocked.intersection(shipped) or unsafe or kept:
            names = [name for name in shipped
                     if name not in blocked and name not in unsafe and name.casefold() not in kept]
        if names != []:
            label = f"skills from {package} for {', '.join(tools.skill_agents(cfg.agents))}"
            args = tools.skill_args(cfg.skills_cli, package, names, enabled=cfg.agents)
            if dry:
                tools.act(log, dry, label, args)
            else:
                skills.backup_installs(cfg.home, cfg.agents,
                                       {*(shipped if names is None else names), *allowed.values()})
                with skills.guard_installs(cfg.home, cfg.agents, {package}, set(allowed.values()), work) as guard:
                    guard.failed = not tools.act(log, dry, label, args)
                settle_collisions(log, guard, allowed)
        if (checkout / "agents").is_dir():
            manifest = checkout / ".cursor-plugin/plugin.json"
            version = "0"
            if agents.package_file(checkout, manifest):
                version = json.loads(manifest.read_text(encoding="utf-8-sig")).get("version", "0")
            elif manifest.exists() or system.is_link(manifest):
                log("WARN", f".cursor-plugin/plugin.json in {package} is a link or leaves the package; skipped")
            try:
                log.lines(agents.mirror(checkout, package, cfg.home, cfg.agent_models, version, dry,
                                        cfg.agent_notes, enabled=cfg.agents))
                log("ok", f"agents from {package} mirrored")
            except (ValueError, OSError) as e:
                log("FAIL", f"agents from {package}: {e}")


def replace_skill(name: str, package: str) -> str:
    return f"replace skill {name} with the one from {package}"


def collision_answers(cfg: Config, packages: set[str], shipped=()) -> tuple[set[str], dict[str, str]]:
    """Skills of the same name as one of yours that an earlier install from `packages` replaced (upkeep put
    yours back and asked): the names still held (case folded), and the approved ones (pending key -> name).
    A name you chose to keep is held too."""
    kept, allowed = set(), {}
    keep = {key.casefold() for key in cfg.keep_installed}
    for package in packages:
        for key in pending.earlier("skill:", f"@{package}"):
            name = key.removeprefix("skill:").removesuffix(f"@{package}")
            if pending.due(key, replace_skill(name, package)):
                allowed[key] = name
            else:
                kept.add(name.casefold())
        kept |= {name.casefold() for name in shipped if f"skill:{name}@{package}".casefold() in keep}
        kept |= {key.removeprefix("skill:").rpartition("@")[0] for key in keep
                 if key.startswith("skill:") and key.endswith(f"@{package}".casefold())}
    return kept - {name.casefold() for name in allowed.values()}, allowed


def settle_collisions(log: Log, guard: skills.Guard, allowed: dict[str, str]) -> None:
    for name, package in guard.restored:
        log("info", f"put back skill {name}: installing from {package} replaced it, and {package} had not installed it")
        pending.due(f"skill:{name}@{package}", replace_skill(name, package))
    restored = {f"skill:{name}@{package}".casefold() for name, package in guard.restored}
    for key in allowed if not guard.failed else ():
        if key.casefold() not in restored:
            pending.removed(key)


def log_review(cfg: Config, log: Log) -> None:
    scan = review.scan(cfg.home, cfg)
    counts = Counter(group.status for group in scan.groups)
    log.lines(scan.problems)
    differ, check, missing = counts["differ"], counts["check"], counts["missing"]
    if differ or check or missing:
        different = "1 setting differs" if differ == 1 else f"{differ} settings differ"
        unseen = f", {check} to check once" if check else ""
        absent = "1 is" if missing == 1 else f"{missing} are"
        log("info", f'{different} between the tools{unseen} and {absent} only in one; '
            'run "agent-sync review" to choose')


def review_settings(list_only: bool, no_open: bool) -> int:
    cfg = load()
    if not list_only:
        from . import reviewpage
        return reviewpage.serve(cfg.home, cfg, open_browser=not no_open)
    scan = review.scan(cfg.home, cfg)
    for problem in scan.problems:
        print(problem, file=sys.stderr)
    groups = scan.groups
    counts = Counter(group.status for group in groups)
    print(f"{counts['differ']} differ, {counts['check']} to check once, "
          f"{counts['missing'] + counts['local']} only in one tool, "
          f"{counts['same'] + counts['tailored']} the same ({counts['tailored']} made for each tool)\n")
    order = ("differ", "check", "missing", "local", "tailored")
    for group in sorted((g for g in groups if g.status != "same"), key=lambda g: order.index(g.status)):
        winner, reasons = review.recommend(group, cfg.source)
        print(f"{group.name} ({group.kind}, {group.status})")
        if group.note:
            print(f"  {group.note}")
        if len({version.digest for version in group.versions}) > 1:
            print(f"  {review.difference(group, winner)}")
        for version in group.versions:
            names = ", ".join(TOOLS[tool].name for tool in version.tools)
            date = datetime.fromtimestamp(version.modified).strftime("%Y-%m-%d %H:%M:%S")
            location = review.shown(cfg.home, version.path)
            recommended = " [Recommended]" if version == winner and group.status != "local" else ""
            length = "1 line" if version.lines == 1 else f"{version.lines} lines"
            print(f"  {names} | {review.ORIGIN_LABELS[version.origin]} | {date} | {length} | {location}{recommended}")
        if group.status != "local":
            for reason in reasons:
                print(f"  - {reason}")
        print()
    same: dict[str, list[str]] = {}
    for group in groups:
        if group.status == "same":
            same.setdefault(group.kind, []).append(group.name)
    if same:
        print("The same in every tool that has them:")
        for kind, names in same.items():
            print(f"  {kind}: {', '.join(names)}")
    return 0


def install(launcher: bool) -> int:
    cfg = load()
    for line in schedule.install(cfg.home, cfg.state_dir, launcher):
        print(line)
    if launcher and schedule.LAUNCHER:
        save_setting(cfg.home, "launcher", True)
    print(f"A run only does the work once every {DUE_HOURS} hours. Log: {cfg.log_file}")
    return 0


def uninstall() -> int:
    cfg = load()
    for line in schedule.uninstall(cfg.home):
        print(line)
    if cfg.launcher:
        save_setting(cfg.home, "launcher", False)
    return 0


def put_launcher() -> int:
    cfg = load()
    if not schedule.LAUNCHER:
        print("The Desktop launcher is for macOS and Windows; run `agent-sync run --force --echo` instead.")
        return 1
    line = schedule.refresh_launcher(cfg.home, path=tools.PATH)
    if line and line.startswith("WARN"):
        print(line.removeprefix("WARN  "))
        return 1
    save_setting(cfg.home, "launcher", True)
    print(f"Launcher: {schedule.launcher_path(cfg.home)} (double-click to run the upkeep; every run keeps it "
          "up to date)" + ("" if line else ", already current"))
    return 0


def show(data: dict, as_json: bool, text: Callable[[dict], None]) -> int:
    """Print a command's one result as JSON or, through `text`, as lines for a person."""
    if as_json:
        print(json.dumps(data, indent=1))
    else:
        text(data)
    return 0


def local_time(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).astimezone().isoformat(timespec="seconds")


def show_inventory(as_json: bool = False) -> int:
    with inventory.snapshot():
        return show(inventory_data(load()), as_json, print_inventory)


def inventory_data(cfg: Config) -> dict:
    home, enabled = cfg.home, cfg.agents
    npm = mcp.NpmLookup()
    latest = npm.latest
    seen = duplicates.views(home, enabled=enabled)
    problems: list[str] = []
    settings = {tool: entries for _, readers, _, _, entries in mcp.settings_files(home, enabled, problems)
                for tool in readers}
    agents = []
    for tool, found in inventory.plugins(home, enabled, include_disabled=True).items():
        servers = [(name, server, "settings") for name, server in settings.get(tool, {}).items()]
        servers += [(name, server, f"plugin {plugin.id}") for plugin in found if plugin.loads
                    for name, server in plugin.servers]
        agents.append({
            "id": tool, "name": TOOLS[tool].name, "skills_loaded": len(seen[tool]),
            "plugins": [{"label": plugins.label(plugin), "made_for": plugin.made_for, "loads": plugin.loads}
                        for plugin in found],
            "mcp_servers": [{"name": name, "origin": origin, "pins": [
                {"package": package, "version": version, "latest": latest(package) or None,
                 "update": mcp.pin_update(version, latest(package))}
                for _, package, version in mcp.npm_pins(server)]} for name, server, origin in servers],
        })
    fix = cfg.fix_duplicates is not False       # unset: show what a yes to the question would remove
    with pending.during(cfg.state_dir, cfg.keep_installed, lambda _, text: problems.append(text), True):
        fixes = duplicates.removable(home, cfg.source, cfg.allow_duplicate_skills,
                                     enabled=enabled) if fix else []
        repeats = mcp.same_server_twice(home, enabled=enabled, source=cfg.source, fix=fix)
    if cfg.fix_duplicates is None and (fixes or any(line.startswith("would remove") for line in repeats)):
        problems.append("the removals below wait for your answer to whether upkeep may remove exact duplicates "
                        f"(`agent-sync pending --approve {duplicates.SETTING}` or --keep)")
    problems += [f"upkeep would remove {fix.what}" for fix in fixes]
    problems += (duplicates.report(home, cfg.allow_duplicate_skills, enabled=enabled, without=fixes)
                 + plugins.twice(home, enabled=enabled)
                 + [f"upkeep {line}" if line.startswith("would remove") else line.removeprefix("WARN  ")
                    for line in repeats]
                 + mcp.pins(home, True, enabled=enabled, keep=cfg.keep_mcp_versions, latest=latest,
                            released=npm.released, major=cfg.mcp_major_updates))
    with pending.during(cfg.state_dir, cfg.keep_installed, lambda _, text: problems.append(text), True) as removals:
        problems.extend(mcp.dedupe(home, True, enabled=enabled, source=cfg.source))
        problems.extend(f"approval required to {pending.change(what)}" for what in removals.questions().values())
    return {"agents": agents, "problems": list(dict.fromkeys(problems))}


def print_inventory(data: dict) -> None:
    for agent in data["agents"]:
        print(agent["name"])
        print(f"  Skills loaded: {agent['skills_loaded']}")
        for plugin in agent["plugins"]:
            fmt = ""
            if plugin["made_for"] == "claude" and agent["id"] != "claude":
                fmt = " (Claude Code format)"
            elif plugin["made_for"]:
                fmt = f" (made for {TOOLS[plugin['made_for']].name})"
            off = "" if plugin["loads"] else " (not loaded)"
            print(f"  Plugin {plugin['label']}{fmt}{off}")
        for server in agent["mcp_servers"]:
            details = [f"{pin['package']} {pin['version']}" + (f", {pin['latest']} is out" if pin["update"] else "")
                       for pin in server["pins"]]
            pins = f" ({'; '.join(details)})" if details else ""
            print(f"  MCP server {server['name']} from {server['origin']}{pins}")
        print()
    print("Problems found")
    for line in data["problems"] or ["None"]:
        print(f"  {line}")


def pending_command(approve: list[str], keep: list[str], ack: bool, as_json: bool = False) -> int:
    if as_json and (approve or keep or ack):
        print("--json only lists what is pending; approve, keep or acknowledge without --json.", file=sys.stderr)
        return 2
    cfg = load()
    with ExitStack() as stack:
        editing = bool(approve or keep or ack)
        if editing:
            if not stack.enter_context(run_lock(cfg.state_dir / "lock")):
                print("another agent-sync run is in progress. Try again when it finishes.", file=sys.stderr)
                return 1
            cfg = load()
        memory_prompt = memory.question(cfg)
        share, decline = memory.CHOICE in approve, memory.CHOICE in keep
        if share and decline:
            print("Choose either Share or Don't share for memory sharing.", file=sys.stderr)
            return 1
        if share or decline:
            if memory_prompt is None:
                print("There is no pending memory-sharing choice.", file=sys.stderr)
                return 1
            approve = [key for key in approve if key != memory.CHOICE]
            keep = [key for key in keep if key != memory.CHOICE]
        entries = pending.load(cfg.state_dir)
        answerable = {duplicates.SETTING} if cfg.fix_duplicates is None else set()
        unknown = sorted((set(approve) | set(keep)) - entries.keys() - answerable)
        if unknown:
            print(f"Unknown pending removal key(s): {', '.join(unknown)}", file=sys.stderr)
            return 1
        setting = duplicates.SETTING in approve, duplicates.SETTING in keep
        if all(setting):
            print(f"Choose either --approve or --keep for {duplicates.SETTING}.", file=sys.stderr)
            return 1
        if any(setting):
            approve = [key for key in approve if key != duplicates.SETTING]
            keep = [key for key in keep if key != duplicates.SETTING]
        if share or decline or keep or any(setting):
            stack.enter_context(backups.during(cfg.home, cfg.state_dir / "backups"))
        if any(setting):
            save_setting(cfg.home, "fix_duplicates", setting[0])
        if share or decline:
            save_setting(cfg.home, "mirror_memory", share)
        if approve or keep:
            for key in approve:
                entries[key]["approved"] = True
            if keep:
                save_setting(cfg.home, "keep_installed", list(dict.fromkeys([*cfg.keep_installed, *keep])))
                for key in set(keep):
                    del entries[key]
            system.write_private_json(cfg.state_dir / pending.FILENAME, entries)
        if ack or not editing:
            acknowledgements = WarningAcks(cfg.state_dir)
            warnings, notes = recent_warning_report(cfg)
            if ack:
                acknowledgements.save(warnings)
            else:
                show({"removals": [{"key": key, "what": item["what"], "since": local_time(item["first"]),
                                    "approved": item["approved"]} for key, item in sorted(entries.items())],
                      "memory_sharing": memory_prompt, "warnings": warnings,
                      "log": str(cfg.log_file), "log_missing": not cfg.log_file.exists(),
                      "run_recorded": run_recorded(cfg), "notes": notes}, as_json, print_pending)
    return 0


def print_pending(data: dict) -> None:
    print("Pending removals")
    for item in data["removals"]:
        since = datetime.fromisoformat(item["since"]).strftime("%Y-%m-%d %H:%M:%S")
        print(f"  {item['key']} | {item['what']} | since {since} | approved {'yes' if item['approved'] else 'no'}")
    if not data["removals"]:
        print("  None")
    if data["memory_sharing"]:
        print(f"Pending memory sharing\n  {data['memory_sharing']}\n"
              "  agent-sync pending --approve memory-sharing\n"
              "  agent-sync pending --keep memory-sharing")
    print("Unacknowledged recent warnings")
    lines = [*data["warnings"], *data["notes"]]
    for warning in lines or ["None"]:
        print(f"  {warning}")


def recent_warning_report(cfg: Config) -> tuple[list[str], list[str]]:
    notes = []
    if not cfg.log_file.exists():
        notes.append(f"log missing (expected at {cfg.log_file})")
    if not run_recorded(cfg):
        notes.append("no run has been recorded")
    log = Log(cfg.log_file, write=False)
    warnings = WarningAcks(cfg.state_dir).unseen(log.recent_warnings(cfg.log_days, cfg.state_dir / LAST_RUN))
    return warnings, notes


def run_recorded(cfg: Config) -> bool:
    stamp, record = cfg.state_dir / "last-run", cfg.state_dir / LAST_RUN
    return ((stamp.exists() and not system.is_link(stamp))
            or (record.is_file() and not system.is_link(record)))


def status(as_json: bool = False) -> int:
    cfg = load()
    stamp = cfg.state_dir / "last-run"
    warnings: list[str] = []
    entries = backups.folder_entries(cfg.state_dir / "backups", warnings.append)
    recent, notes = recent_warning_report(cfg)
    last_run = None
    if stamp.exists() and not system.is_link(stamp):
        last_run = local_time(stamp.stat().st_mtime)
    elif not system.is_link(record := cfg.state_dir / LAST_RUN):
        finished = system.read_json(record).get("finished")
        last_run = finished if isinstance(finished, str) else None
    return show({
        "version": __version__, "source": cfg.source, "skill_packages": list(cfg.skill_packages),
        "last_run": last_run,
        "log": str(cfg.log_file),
        "log_missing": not cfg.log_file.exists(),
        "run_recorded": run_recorded(cfg),
        "backups": {"mib": sum(size for _, _, size in entries) / backups.MIB,
                    "folders": sum(folder for _, folder, _ in entries),
                    "limit_mib": cfg.backup_max_mb, "limit_days": cfg.backup_days},
        "schedule_installed": schedule.installed(cfg.home),
        "agents": [{"id": agent, "command": TOOLS[agent].command,
                    "version": tools.version(TOOLS[agent].command, cfg.home)} for agent in cfg.agents],
        "warnings": warnings,
        "recent_warnings": recent,
        "notes": notes,
    }, as_json, print_status)


def print_status(data: dict) -> None:
    print(f"agent-sync {data['version']}  source of truth: {data['source']}  "
          f"packages: {', '.join(data['skill_packages'])}")
    if data["last_run"]:
        print(f"last run: {datetime.fromisoformat(data['last_run']).ctime()}")
    else:
        print("last run: no run has been recorded")
    print(f"log: {data['log']}")
    for note in data["notes"]:
        print(note)
    for warning in data["recent_warnings"]:
        print(f"WARN  {warning}")
    for warning in data["warnings"]:
        print(f"WARN  {warning}")
    count = data["backups"]["folders"]
    print(f"backups: {data['backups']['mib']:.2f} MiB in {count} {'folder' if count == 1 else 'folders'}"
          f" (limits: {data['backups']['limit_mib']} MiB and {data['backups']['limit_days']} days)")
    print(f"schedule: {'installed' if data['schedule_installed'] else 'not installed'}")
    for agent in data["agents"]:
        print(f"{agent['command']}: {agent['version']}")


def audit_command(as_json: bool) -> int:
    cfg = load()
    home, enabled = cfg.home, cfg.agents
    loaded: dict[str, tuple[str, list[str]]] = {}     # each skill's real folder: its name and the agents that load it
    for tool, seen in duplicates.views(home, enabled=enabled).items():
        for skill in seen:
            loaded.setdefault(os.path.realpath(skill.path), (skill.name, []))[1].append(TOOLS[tool].name)
    findings: list[audit.Finding] = []
    problems: list[str] = []
    for folder, (name, readers) in sorted(loaded.items(), key=lambda item: (item[1][0], item[0])):
        findings += audit.scan_skill(Path(folder), f"skill {name} ({', '.join(readers)})", home, problems)
    servers = 0
    for path, _, _, _, entries in mcp.settings_files(home, enabled, problems):
        where = review.shown(home, path)
        for name, server in entries.items():
            findings += audit.scan_server(server, f"MCP server {name} ({where})", where)
        servers += len(entries)
    for tool, found in inventory.plugins(home, enabled).items():
        for plugin in found:
            for (name, server), file in zip(plugin.servers, plugin.server_files, strict=True):
                findings += audit.scan_server(server, f"MCP server {name} ({TOOLS[tool].name} plugin {plugin.id})",
                                              review.shown(home, file))
            servers += len(plugin.servers)
    show({"findings": [asdict(finding) for finding in findings],
          "scanned": {"skills": len(loaded), "mcp_servers": servers}, "problems": problems}, as_json, print_audit)
    return 1 if findings else 0


def print_audit(data: dict) -> None:
    targets: dict[str, list[dict]] = {}
    for finding in data["findings"]:
        targets.setdefault(finding["target"], []).append(finding)
    for target, findings in targets.items():
        print(target)
        for finding in findings:
            where = finding["path"] + (f":{finding['line']}" if finding["line"] else "")
            print(f"  {finding['rule']:<15} {where}  {finding['detail']}")
        print()
    counts = Counter(finding["rule"] for finding in data["findings"])
    fired = [rule for rule in audit.RULES if counts[rule]]
    for rule in fired:
        print(f"{rule}: {audit.RULES[rule]}")

    def count(number: int, thing: str) -> str:
        return f"{number} {thing}{'' if number == 1 else 's'}"

    checked = f"{count(data['scanned']['skills'], 'skill')} and {count(data['scanned']['mcp_servers'], 'MCP server')}"
    if fired:
        print(f"{count(counts.total(), 'finding')} in {checked}: "
              + ", ".join(f"{counts[rule]} {rule}" for rule in fired))
    else:
        print(f"No findings in {checked}.")
    for problem in data["problems"]:
        print(problem, file=sys.stderr)


def restore_command(name: str | None, only: list[str], dry: bool, yes: bool) -> int:
    cfg = load()
    root = cfg.state_dir / "backups"
    found = backups.backup_folders(root)
    if not name:
        if not found:
            print(f"No backups in {root}")
            return 0
        print("Backups, newest first (agent-sync restore <name> to put one back):")
        for folder in found[:20]:
            files = backups.saved_files(folder)
            print(f"  {folder.name:<26} {len(files):>4} files, {backups.tree_size(folder) / backups.MIB:.1f} MiB")
        return 0
    folder = found[0] if name == "latest" and found else root / name
    if folder not in found:
        print(f"No backup named {name}. Run agent-sync restore to list them.")
        return 1
    with ExitStack() as stack:
        if not dry and not stack.enter_context(run_lock(cfg.state_dir / "lock")):
            print("Upkeep is running; try again when it's done.")
            return 1
        plan = backups.restore(folder, cfg.home, root, only, dry=True)
        if not plan:
            print(f"Nothing to restore: every file in {folder.name} matches what's there now.")
            return 0
        print("\n".join(plan))
        if dry:
            return 0
        if not yes:
            if not sys.stdin.isatty():
                print("Run it in a terminal to confirm, or add --yes.")
                return 1
            if input(f"Restore {len(plan)} file(s)? The current ones are backed up first. [y/N] ").strip().lower() \
                    not in ("y", "yes"):
                return 0
        lines = backups.restore(folder, cfg.home, root, only, dry=False)
        print("\n".join(lines))
        return 1 if any(line.startswith("WARN") for line in lines) else 0


def skill_command(a: argparse.Namespace) -> int:
    from . import catalog

    cfg = load()
    data = catalog.load()
    root = a.path.expanduser().resolve()
    if a.skill_action in ("list", "search"):
        found = catalog.search(data, " ".join(a.words))
        if a.json:
            print(json.dumps([skill_json(skill) for skill in found], indent=1))
            return 0
        for skill in sorted(found, key=lambda skill: skill.id):
            print(f"  {skill.id:<34} {skill.summary}  ({skill.source})")
        print(f"{len(found)} of {len(data.skills)} skills. Install one: agent-sync skill install <name>")
        return 0
    if a.skill_action == "install":
        chosen = []
        for name in a.names:
            skill = data.skills.get(name) or data.skills.get(name.lower()) or direct_skill(name)
            if skill is None:
                close = [s.id for s in catalog.search(data, name.replace("-", " "))][:5]
                print(f"No skill named {name} in the catalog." + (f" Did you mean: {', '.join(close)}?" if close else
                                                                   " Try: agent-sync skill list <words>"))
                return 1
            chosen.append(skill)
        return install_skills(cfg, chosen, None if a.everywhere else root)
    if not root.is_dir():
        print(f"{root} is not a folder")
        return 1
    found = catalog.detect(data, catalog.scan(root))
    suggestions = catalog.suggest(data, found)
    have = catalog.installed(None if a.everywhere else root, cfg.home, cfg.agents)
    if a.json and a.install:
        print("--json lists suggestions only; install them without --json.")
        return 2
    if a.json:
        print(json.dumps({"technologies": found, "skills": [
            {**skill_json(s.skill), "reasons": list(s.reasons), "installed": installed_skill(s.skill, have)}
            for s in suggestions]}, indent=1))
        return 0
    if not found:
        print(f"No technologies from the catalog spotted in {root}.")
        return 0
    names = {tech.id: tech.name for tech in data.technologies}
    print(f"Spotted in {root}: {', '.join(names[tech] for tech in found)}")
    todo = []
    for number, suggestion in enumerate(suggestions, 1):
        done = installed_skill(suggestion.skill, have)
        if not done:
            todo.append(suggestion.skill)
        print(f"  {number:>2}. {suggestion.skill.id:<32} {suggestion.skill.summary}"
              + ("  [installed]" if done else ""))
        print(f"      for {'; '.join(suggestion.reasons)}  ({suggestion.skill.source})")
    if not todo:
        print("Every suggested skill is installed.")
        return 0
    if not a.install:
        print("Install them: agent-sync skill suggest --install (asks which), or --install --all")
        return 0
    if not a.all:
        if not sys.stdin.isatty():
            print("Choose skills in a terminal, or add --all to install every suggestion.")
            return 1
        answer = input("Install which? Numbers (1 3 5), 'all', or Enter for none: ").strip().lower()
        if not answer:
            return 0
        if answer != "all":
            picked = {int(word) for word in re.findall(r"\d+", answer)}
            todo = [s.skill for n, s in enumerate(suggestions, 1) if n in picked and s.skill in todo]
    return install_skills(cfg, todo, None if a.everywhere else root)


def skill_json(skill) -> dict:
    return {"id": skill.id, "title": skill.title, "summary": skill.summary, "source": skill.source,
            "path": skill.path, "commit": skill.commit}


def installed_skill(skill, have: set[str]) -> bool:
    return (skill.name or skill.id).lower() in have


def direct_skill(name: str):
    """owner/repo/name, for a skill the catalog doesn't list: `name` is the one in its SKILL.md, which the `skills`
    CLI looks up in that repository's default branch (not pinned)."""
    from . import catalog

    parts = name.split("/")
    if len(parts) != 3 or not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", part) for part in parts):
        return None
    return catalog.Skill(parts[2], f"{parts[0]}/{parts[1]}", "", parts[2], "", "")


def same_source(skill, root: Path | None, home: Path) -> bool:
    """The skill of that name there now came from the same repository, by the `skills` CLI's lock file."""
    lock = skills.locked(home) if root is None else system.read_json(root / "skills-lock.json").get("skills") or {}
    entry = lock.get(skill.name or skill.id)
    return isinstance(entry, dict) and str(entry.get("source", "")).casefold() == skill.source.casefold()


def replace_ok(skill, there: list[Path]) -> bool:
    """Ask before a catalog skill replaces one of the same name; never replace without an answer."""
    if not sys.stdin.isatty():
        return False
    answer = input(f"  {there[0]} already exists. Replace it with {skill.id} from {skill.source}? "
                   "It is backed up first. [y/N] ")
    return answer.strip().lower() in ("y", "yes")


def install_skills(cfg: Config, chosen: list, root: Path | None) -> int:
    """Install through the `skills` CLI, each skill pinned to the commit the catalog checked, into the project
    (`root`) or, with root None, for your account."""
    with run_lock(cfg.state_dir / "lock") as held:
        if not held:
            print("another agent-sync run is in progress. Try again when it finishes.", file=sys.stderr)
            return 1
        cli = tools.skills_cli(cfg, lambda _kind, text: print(f"  {text}", file=sys.stderr))
        if cli is None:
            return 1
        return _install_skills(replace(cfg, skills_cli=cli), chosen, root)


def _install_skills(cfg: Config, chosen: list, root: Path | None) -> int:
    from . import catalog

    agents = tools.skill_agents(cfg.agents)
    where = "your account" if root is None else str(root)
    print(f"Installing for {', '.join(agents)} in {where}. Skills run with your agents' permissions: "
          "read one before you rely on it.")
    failed = 0
    roots = catalog.skill_roots(root, cfg.home, cfg.agents)
    for skill in chosen:
        if not tools.safe_id(skill.id):
            print(f"  skipped {skill.id!r}: not a usable skill name")
            failed += 1
            continue
        name = skill.name or skill.id
        there = [folder / name for folder in sorted(roots) if (folder / name).exists() or system.is_link(folder / name)]
        # an earlier install of this same skill is updated in place; anything else of that name needs a yes
        if there and not same_source(skill, root, cfg.home) and not replace_ok(skill, there):
            print(f"  kept your {name}: a skill of that name is already in {there[0].parent}")
            continue
        where_from = [skill.url] if skill.commit else [skill.source, "-s", skill.id]     # pinned, or newest
        args = ["npx", "-y", cfg.skills_cli, "add", *where_from, "-a", *agents, "-y", *(["-g"] if root is None else [])]
        # the backup run stays open through the install, so the copies it saved are kept once the files change
        with backups.during(cfg.home, cfg.state_dir / "backups", prefix="skill") as saved:
            for path in there:
                backups.save(path, follow=True)       # a link's target too: the skill body may live there
            code, out = tools.sh(args, timeout=600, cwd=root)
        if saved.folder:
            print(f"  backed up the {name} that was there to {saved.folder}")
        # the CLI can skip a skill and still exit 0 (a folder of that name holds other skills): check it landed
        landed = code == 0 and installed_skill(skill, catalog.installed(root, cfg.home, cfg.agents))
        print(f"  {'installed' if landed else 'FAILED'} {skill.id} from {skill.source}"
              + (f" at {skill.commit[:12]}" if skill.commit else "")
              + ("" if landed else f": {out or 'the skills CLI did not install it'}"))
        failed += not landed
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    system.utf8_stdio()
    ap = argparse.ArgumentParser(prog="agent-sync", description=__doc__.split("\n")[0])
    ap.add_argument("--version", action="version", version=f"agent-sync {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="do the upkeep")
    r.add_argument("--force", action="store_true", help="run even if the last run is recent")
    r.add_argument("--echo", action="store_true", help="also print each log line (the default in a terminal)")
    r.add_argument("--dry-run", action="store_true", help="show what would change; change nothing")
    r.add_argument("--scheduled", action="store_true", help=argparse.SUPPRESS)   # what the Task Scheduler task runs
    i = sub.add_parser("install", help="schedule the daily upkeep")
    i.add_argument("--launcher", action="store_true",
                   help="also put a double-click launcher on the Desktop (macOS, Windows)")
    sub.add_parser("launcher",
                   help="put the double-click launcher on the Desktop and keep it up to date (macOS, Windows)")
    sub.add_parser("uninstall", help="remove the schedule and the launcher")
    s = sub.add_parser("setup", help="discover agents and install missing prerequisites and enabled CLIs")
    s.add_argument("--dry-run", action="store_true", help="only list what is missing and how it would be installed")
    s.add_argument("--yes", action="store_true", help="don't ask before installing")
    sub.add_parser("config", aliases=["settings"], help="change the settings by answering questions")
    agent_parser = sub.add_parser("agents", help="list agents and choose which to keep in step")
    membership_commands = agent_parser.add_subparsers(dest="agent_action")
    for action in ("add", "remove"):
        command = membership_commands.add_parser(action, help=f"{action} agents")
        command.add_argument("ids", metavar="id", nargs="+")
    inventory_parser = sub.add_parser("inventory", help="show loaded plugins, MCP servers, skills, and upkeep findings")
    p = sub.add_parser("pending", help="list or act on pending removals, memory sharing and warnings")
    p.add_argument("--approve", metavar="KEY", nargs="+", default=[], action="extend")
    p.add_argument("--keep", metavar="KEY", nargs="+", default=[], action="extend")
    p.add_argument("--ack", action="store_true", help="acknowledge all recent warnings")
    status_parser = sub.add_parser("status", help="show the last run and versions")
    audit_parser = sub.add_parser("audit", help="check installed skills and MCP settings for credentials and risky "
                                  "commands")
    for command in (inventory_parser, p, status_parser, audit_parser):
        command.add_argument("--json", action="store_true", help="print JSON")
    review_parser = sub.add_parser("review", help="compare settings and choose which versions to keep")
    review_parser.add_argument("--list", action="store_true", help="print the comparison and recommendations")
    review_parser.add_argument("--no-open", action="store_true", help="print the page URL without opening the browser")
    restore_parser = sub.add_parser("restore", help="list backups, or put a backup's files back")
    restore_parser.add_argument("backup", nargs="?", help="a backup folder name from the list (newest: latest)")
    restore_parser.add_argument("--only", metavar="PATH", nargs="+", default=[], help="restore only these paths")
    restore_parser.add_argument("--dry-run", action="store_true", help="show what would be restored")
    restore_parser.add_argument("--yes", action="store_true", help="don't ask before restoring")
    skill_parser = sub.add_parser("skill", aliases=["skills"], help="suggest, find and install skills from the catalog")
    skill_commands = skill_parser.add_subparsers(dest="skill_action", required=True)
    suggest = skill_commands.add_parser("suggest", help="spot the project's technologies and suggest skills for them")
    suggest.add_argument("--install", action="store_true", help="install suggested skills (asks which)")
    suggest.add_argument("--all", action="store_true", help="with --install, install every suggestion without asking")
    install_skill = skill_commands.add_parser("install", help="install skills by name")
    install_skill.add_argument("names", metavar="name", nargs="+",
                               help="a catalog name, or owner/repo/name for any skill (the name in its SKILL.md)")
    find = skill_commands.add_parser("list", aliases=["search"], help="list catalog skills, or those matching words")
    find.add_argument("words", nargs="*")
    for command in (suggest, install_skill, find):
        command.add_argument("--path", type=Path, default=Path("."), help="the project folder (default: here)")
        command.add_argument("--global", dest="everywhere", action="store_true",
                             help="install for your account (every project) instead of this project")
        command.add_argument("--json", action="store_true", help="print JSON")
    a = ap.parse_args(argv)
    if a.cmd in ("skill", "skills"):
        return skill_command(a)
    if a.cmd == "restore":
        return restore_command(a.backup, a.only, a.dry_run, a.yes)
    if a.cmd == "agents":
        return membership.run(load(), a.agent_action, getattr(a, "ids", []))
    if a.cmd == "run":
        if a.scheduled:
            schedule.SCHEDULED = True
        return run(a.force, a.echo, a.dry_run)
    if a.cmd == "pending":
        return pending_command(a.approve, a.keep, a.ack, a.json)
    if a.cmd == "review":
        return review_settings(a.list, a.no_open)
    if a.cmd == "setup":
        from . import setup
        return setup.run(load(), a.dry_run, a.yes)
    if a.cmd in ("config", "settings"):
        from . import configure
        return configure.run(Path.home(), dry_run=lambda: run(force=False, echo=False, dry=True))
    if a.cmd == "install":
        return install(a.launcher)
    if a.cmd == "status":
        return status(a.json)
    if a.cmd == "audit":
        return audit_command(a.json)
    if a.cmd == "inventory":
        return show_inventory(a.json)
    return {"uninstall": uninstall, "launcher": put_launcher}[a.cmd]()
