"""Shell-outs: skill packages (npx skills), the package checkout, and agent CLIs."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import tomllib
from functools import cache
from importlib import metadata
from pathlib import Path
from typing import NamedTuple

from . import DISTRIBUTION, __version__, backups, cleanup, mcp, pending, streaks, system, upgrades
from .registry import DEFAULT_AGENTS, TOOLS, Tool, inside
from .upgrades import UpdateState

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[─-◿]")


def copilot_launcher(folder: str) -> bool:
    """VS Code's copilot-shim folder: its copilot asks in the terminal to install GitHub Copilot CLI when that is
    missing. The mark is near the top of its shell script, where VS Code's own check reads it."""
    try:
        with open(Path(folder) / "copilot", "rb") as script:
            return b"vscode-copilot-launcher" in script.read(512)
    except OSError:
        return False


# Where the CLIs usually live, added after your own PATH (a schedule starts with a bare PATH). Without VS Code's
# copilot launcher, `copilot` is GitHub Copilot CLI itself or missing.
PATH = os.pathsep.join(d for d in dict.fromkeys(os.environ.get("PATH", "").split(os.pathsep) + system.EXTRA_PATH)
                       if d and not copilot_launcher(d))


def _command(args: list[str], timeout: int, cwd: Path | None) -> tuple[int | None, str, str]:
    env = {**os.environ, "PATH": PATH, "HOMEBREW_NO_ENV_HINTS": "1", "HOMEBREW_NO_AUTO_UPDATE": "1"}
    try:
        p = subprocess.run(system.command(args, PATH), capture_output=True, encoding="utf-8", errors="replace",
                           timeout=timeout, cwd=cwd, env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, str(e), ""
    out = ANSI.sub("", (p.stdout or "") + (getattr(p, "stderr", None) or ""))
    tail = " ".join(line.strip() for line in out.splitlines() if line.strip() and not line.startswith("npm notice"))
    return p.returncode, tail[-200:], p.stdout or ""


def _attempt(args: list[str], timeout: int, cwd: Path | None,
             ok_codes: tuple[int, ...] = (0,)) -> tuple[int | None, str, str]:
    code, tail, stdout = _command(args, timeout, cwd)
    if code not in ok_codes and streaks.networked(args):
        code, tail, stdout = _command(args, max(timeout, 60), cwd)
    return code, tail, stdout


def sh(args: list[str], timeout: int = 900, cwd: Path | None = None) -> tuple[int, str]:
    code, tail, _ = _attempt(args, timeout, cwd)
    return (code if code is not None else 1), tail


def raw(args: list[str], timeout: int = 120, *, ok_codes: tuple[int, ...] = (0,), failure: str = "") -> str:
    """Return stdout for accepted exit codes and `failure` otherwise."""
    code, _, stdout = _attempt(args, timeout, None, ok_codes)
    return stdout if code in ok_codes else failure


def capture(args: list[str], timeout: int = 120) -> tuple[int | None, str, str]:
    """Run a command once without retrying and return (exit code or None, error tail, stdout)."""
    return _command(args, timeout, None)


def checkout(package: str, dest: Path) -> tuple[int, str]:
    """A shallow clone of a GitHub skill package (owner/repo), refreshed every run."""
    if dest.exists() or system.is_link(dest):
        if dest.is_dir() and not system.is_link(dest) and cleanup.is_package_checkout(dest):
            code, out = sh(["git", "-C", str(dest), "fetch", "-q", "--depth", "1", "origin"])
            return (code, out) if code else sh(["git", "-C", str(dest), "reset", "-q", "--hard", "origin/HEAD"])
        if system.is_link(dest) or not dest.is_dir():
            return 1, f"{dest} is not a package checkout"
        system.remove_tree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    return sh(["git", "clone", "-q", "--depth", "1", f"https://github.com/{package}.git", str(dest)])


SKILLS_CLI_DEFAULTS = ("skills", "skills@latest")     # `skills_cli` values that mean "the newest settled release"
SKILLS_CLI_RECORD = "skills-cli-version"               # in the state folder: the release a run used last
RELEASE = re.compile(r"\d+\.\d+\.\d+")                  # not a pre-release


def skills_cli(cfg, log, state: UpdateState | None = None, *, dry: bool = False) -> str | None:
    """The `skills` CLI for npx to run. A version set in `skills_cli` runs as given. The default runs the newest
    release that is mcp.SETTLE_DAYS old, as every other update waits; when npm can't say, the release used last.
    None: neither is known, so nothing runs it."""
    if cfg.skills_cli not in SKILLS_CLI_DEFAULTS:
        return cfg.skills_cli
    from . import writes

    record = cfg.state_dir / SKILLS_CLI_RECORD
    try:
        last = "" if system.is_link(record) else record.read_text(encoding="utf-8-sig").strip()
    except OSError:
        last = ""
    now = time.time()
    try:
        released = (state or UpdateState()).npm.released("skills")
    except OSError:                     # no temporary npm cache: the lookup fails like an offline one
        released = {}
    settled = [version for version, stamp in released.items()
               if RELEASE.fullmatch(version) and mcp.settled(stamp, now)]
    if settled:
        version = max(settled, key=mcp.numbers)
        if not dry and version != last and not system.is_link(record):
            try:                        # agent-sync's own state: written in place, never into the user's backups
                temp = writes.stage(record, (version + "\n").encode(), 0o600)
                try:
                    system.replace(temp, record)
                finally:
                    temp.unlink(missing_ok=True)
            except OSError as error:                        # only the fallback is lost
                log("info", f"could not record the skills CLI release: {error}")
        return f"skills@{version}"
    if RELEASE.fullmatch(last):
        log("info", f"the skills CLI's releases could not be looked up; using skills@{last}, the one used last")
        return f"skills@{last}"
    log("skip", "the skills CLI's releases could not be looked up, and no earlier run used one; skills are not "
        "installed or updated this run")
    return None


def skills(cli: str, *args: str) -> tuple[int, str]:
    return sh(["npx", "-y", "--prefer-online", cli, *args])


def skill_args(cli: str, package: str, names: list[str] | None = None,
               *, enabled=DEFAULT_AGENTS) -> list[str]:
    """Install or update package skills for the enabled agents."""
    return ["npx", "-y", "--prefer-online", cli, "add", package, "-g", "-s", *(names or ["*"]),
            "-a", *skill_agents(enabled), "-y"]


def skill_agents(enabled) -> list[str]:
    return list(dict.fromkeys(agent for tool in TOOLS.values() if tool.id in enabled
                              for agent in tool.skills_agents))


def remove_args(cli: str, name: str, *, enabled=DEFAULT_AGENTS) -> list[str]:
    """Remove one package skill from the enabled agents."""
    return ["npx", "-y", "--prefer-online", cli, "remove", "-g", "-s", name, "-a", *skill_agents(enabled), "-y"]


# A CLI writes its own settings the first time it starts (Claude Code ~/.claude.json, Cursor Agent
# ~/.cursor/cli-config.json), so a dry run or `status` never starts one that has not run in this account yet.
def installed(tool: Tool, home: Path) -> bool:
    """True when the command is on PATH or the app is on disk. A settings folder is not an install."""
    if system.which(tool.command, path=PATH):
        return True
    return any((Path(path) if Path(path).is_absolute() else home / path).exists() for path in tool.detect)


def started(cmd: str, home: Path) -> bool:
    first_run = next((tool.first_run for tool in TOOLS.values() if tool.command == cmd), None)
    return first_run is None or (home / first_run).exists()


def version(cmd: str, home: Path | None = None) -> str:
    """The CLI's version; with `home`, without starting a CLI that never ran there."""
    if not system.which(cmd, path=PATH):
        return "not installed"
    if home is not None and not started(cmd, home):
        return "installed, never started in this account"
    return sh([cmd, "--version"], timeout=60)[1] or "?"


def homebrew_prefix(cmd: str, name: str, kind: str = "cask") -> Path | None:
    """The Homebrew prefix when it owns this copy of the command."""
    found = system.which(cmd, path=PATH)
    real = Path(os.path.realpath(found)) if found else None
    package = brew_package(real) if real else None
    return package[2] if package and package[:2] == (kind, name) else None


def brew_package(real: Path) -> tuple[str, str, Path] | None:
    """The Homebrew kind, package and prefix of a resolved executable."""
    for room, kind in (("Cellar", "formula"), ("Caskroom", "cask")):
        prefix, sep, tail = str(real).partition(f"/{room}/")
        if sep and "/" in tail:
            return kind, tail.split("/", 1)[0], Path(prefix or "/")
    return None


def brew_writable(prefix: Path) -> bool:
    """Homebrew can only update from the account that owns it."""
    return all(os.access(prefix / d, os.W_OK) for d in ("Caskroom", "Cellar", "bin") if (prefix / d).exists())


def safe_id(value: object) -> bool:
    """A plugin, extension or marketplace id that can go to a CLI as one argument and into a path as one name:
    nothing a CLI reads as a flag, no folder separators, drives or parent references, no spaces."""
    return (isinstance(value, str) and bool(value) and not value.startswith("-") and ".." not in value
            and not any(char in system.NOT_IN_NAME or char.isspace() for char in value))


# pipx 1.19.3 and later won't update a venv whose Python another account can change. Their advice, a plain
# `pipx reinstall`, builds the venv again on pipx's own Python, which is often that same Python.
PIPX_REFUSAL = re.compile(r"cannot trust the Python interpreter at (.+?)\. Run `pipx reinstall ([^`]+)`")


def act(log, dry: bool, label: str, args: list[str], timeout: int = 900, *, run=None) -> bool:
    """Run a command that changes something, or with dry=True only say what would run."""
    if dry:
        log("dry", f"would run: {' '.join(args)}  ({label})")
        return False
    code, out = sh(args, timeout) if run is None else run(args)
    if code and (refusal := PIPX_REFUSAL.search(out)):
        where, venv = refusal.groups()
        out = (f"pipx won't change {venv}: another account can change {where}, on the way to its Python. Reinstall "
               f"it with a Python no other account can change: pipx reinstall --python <that Python> {venv}")
    if code == 0:
        if streaks.networked(args):
            streaks.succeed(label)
        kind = "ran"
    else:
        kind = streaks.fail(label) if streaks.networked(args) else "FAIL"
    log(kind, f"{label}{': ' + out if code else ''}")
    return code == 0


def update_skills(log, dry: bool, cli: str, *, home: Path, enabled=DEFAULT_AGENTS, hold=frozenset()) -> bool:
    """Check for global skill updates and back up the installs the updater can change. `hold`: names (any
    case) to leave out. False when the update ran and failed."""
    from . import skills as installed_skills

    if not (locked := installed_skills.locked(home)):
        return True
    command = ["npx", "-y", "--prefer-online", cli]
    label = "skills from every source (skills update)"
    names = []
    if not dry:
        failure = "skills check did not complete"
        report = ANSI.sub("", raw([*command, "check", "-g"], timeout=900, ok_codes=(0, 1), failure=failure))
        reported = set(re.findall(r"^↑ (.+) has an update$", report, re.MULTILINE))
        legacy = re.findall(r"^  ↑ (.+)$", report, re.MULTILINE)
        names = sorted(name for name in reported if name in locked and safe_id(name))
        held = [name for name in names if name.casefold() in hold]
        names = [name for name in names if name not in held]
        reported -= set(held)
        failed = report == failure or any(message in report for message in (
            "Failed to check skills from", "Failed to update", "Could not check ",
        ))
        if failed or reported != set(names):
            kind = streaks.fail("skills check") if failed else "FAIL"
            log(kind, "skills check did not confirm all global updates")
        else:
            streaks.succeed("skills check")
        if legacy and hold:                     # it can't leave one out, and one is waiting for your answer
            log("info", "skills update skipped: this skills CLI updates every skill at once, and a skill is "
                "waiting for your answer (agent-sync pending)")
            return True
        if legacy:
            log("info", "this skills CLI updates all skills at once; backing up all locked skills")
            names = []
        elif not names:
            if held or failed or reported or any(line in report.splitlines() for line in (
                "✓ All global skills are up to date", "✓ All skills are up to date",
                "No global skills to check.", "No GitHub skills to check.",
                "No global skills tracked in lock file.", "No skills tracked in lock file.",
            )):
                return True
            if hold:
                log("info", "skills update skipped: its list could not be read, and a skill is waiting for your "
                    "answer (agent-sync pending)")
                return True
            log("info", "skills update list could not be read; backing up all locked skills before updating")
        installed_skills.backup_installs(home, enabled, names or locked)
    return act(log, dry, label, [*command, "update", "-g", "-y", *names])


GLOBAL_MANAGERS = ("npm", "pipx", "uv", "homebrew")


def global_managers(setting: bool | list[str]) -> tuple[str, ...]:
    if isinstance(setting, bool):
        return GLOBAL_MANAGERS[:-1] if setting else ()
    return tuple(manager for manager in GLOBAL_MANAGERS if manager in setting)


def update_global_tools(log, cfg, dry: bool, *, state: UpdateState) -> None:
    """Each package the selected managers installed, within the upgrade guard (see upgrades.py)."""
    for manager in global_managers(cfg.update_global_tools):
        cmd = "brew" if manager == "homebrew" else manager
        if not system.which(cmd, path=PATH):
            continue
        if manager == "homebrew":
            prefix = Path(os.path.realpath(system.which("brew", path=PATH))).parents[1]
            if not brew_writable(prefix):
                log("skip", f"Homebrew in {prefix} belongs to another account; update its tools from that account")
                continue
            refresh_brew(log, dry, state)
        for name in sorted(upgrades.installed(state, manager)):
            upgrades.upgrade(log, dry, state, manager, name, majors=cfg.global_major_updates, why="global tool")
        if upgrades.listed(state, manager):     # a question about a package not listed is over
            pending.complete(f"upgrade:{manager}")


def refresh_brew(log, dry: bool, state: UpdateState, *, quiet: bool = False) -> None:
    if dry or state.brew_updated:
        return
    state.brew_updated = True

    def report(kind: str, message: str) -> None:
        if kind in ("FAIL", "WARN") or not quiet:
            log("ok" if kind == "ran" else kind, message)

    act(report, dry, "brew update", ["brew", "update", "-q"])


def json_object(text: str) -> dict:
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def update_clis(log, cfg, dry: bool = False, *, state: UpdateState | None = None) -> None:
    """Each CLI: its Homebrew cask when installed that way, otherwise its own updater (`claude update`,
    `cursor-agent update`, `codex update`). `cli_commands` in the config replaces the command for a tool."""
    brew = system.which("brew", path=PATH)
    state = state or UpdateState()
    for agent in TOOLS.values():
        tool, cmd = agent.id, agent.command
        if not cfg.wants_cli(tool):
            continue
        if not system.which(cmd, path=PATH):
            log("skip", f"{cmd} not installed (`agent-sync setup` installs it)")
            continue
        kind, name = agent.brew or ("", "")
        prefix = homebrew_prefix(cmd, name, kind) if agent.brew else None
        if dry and not started(cmd, cfg.home):
            log("dry", f"{cmd} has never been started in this account; a real run would update it")
            continue
        before = version(cmd)
        if tool in cfg.cli_commands:
            act(log, dry, f"{cmd} (your command)", list(cfg.cli_commands[tool]))
        elif prefix and not brew_writable(prefix):
            log("skip", f"{cmd} comes from Homebrew in {prefix}, which another account owns; "
                        "update it from that account")
            continue
        elif prefix:
            if brew:
                refresh_brew(log, dry, state)
            greedy = ["--greedy"] if kind == "cask" else []
            outdated = raw(["brew", "outdated", f"--{kind}", *greedy, name], timeout=300, ok_codes=(0, 1))
            if name in outdated:
                act(log, dry, f"{cmd} upgrade", ["brew", "upgrade", f"--{kind}", name])
            else:
                log("ok", f"{cmd} is current (Homebrew)")
        else:
            act(log, dry, f"{cmd} update", list(agent.updater))
        if not dry:
            log("info", f"{cmd}: {before} -> {version(cmd)}")


def update_plannotator(log, cfg, dry: bool = False) -> None:
    """Plannotator through its own updater, `plannotator update`, when it is installed and `update_clis` is true or
    lists "plannotator". `cli_commands` can replace the command."""
    if not (cfg.update_clis is True or (isinstance(cfg.update_clis, list) and "plannotator" in cfg.update_clis)):
        return
    if not system.which("plannotator", path=PATH):
        log("skip", "plannotator not installed")
        return
    before = version("plannotator")
    if "plannotator" in cfg.cli_commands:
        act(log, dry, "plannotator (your command)", list(cfg.cli_commands["plannotator"]))
    else:
        act(log, dry, "plannotator update", ["plannotator", "update"])
    if not dry:
        log("info", f"plannotator: {before} -> {version('plannotator')}")


PREREQUISITES = ("git", "node")


def update_prerequisites(log, dry: bool = False, *, state: UpdateState | None = None, majors: bool = False) -> None:
    """Update Homebrew git and Node, and npm if installed as a global package, all within the upgrade guard: a new
    major version (Node 25 -> 26) waits for your approval."""
    state = state or UpdateState()
    brew = system.which("brew", path=PATH)
    if brew:
        prefix = Path(os.path.realpath(brew)).parents[1]
        if brew_writable(prefix):
            refresh_brew(log, dry, state, quiet=True)
            for formula in PREREQUISITES:
                upgrades.upgrade(log, dry, state, "homebrew", formula, majors=majors)
        else:
            log("skip", f"git and Node come from Homebrew in {prefix}, which another account owns; update them there")
    if system.which("npm", path=PATH):
        upgrades.upgrade(log, dry, state, "npm", "npm", majors=majors)


# Interpreters and runners an MCP server starts its code with: updating one (`brew upgrade python@3.13`) is not the
# server's update, so agent-sync never does it for a server.
INTERPRETERS = re.compile(r"python\d*(?:\.\d+)?|ruby|java|node|bash|zsh|sh|perl|php|go|deno|bun|bunx|docker|uv|uvx"
                          r"|npx|npm|pnpm|pnpx")


def runs_code(file_name: str, clis: set[str]) -> bool:
    """Whether a server's program is an agent's CLI or an interpreter (on Windows also as node.exe or claude.cmd)."""
    name = system.program_name(file_name)
    return name in clis or INTERPRETERS.fullmatch(name) is not None


def mcp_commands(cfg, log):
    """Yield the name, executable and resolved executable of each switched-on stdio server's own program."""
    clis = {tool.command for tool in TOOLS.values()}
    notices: list[str] = []
    settings = list(mcp.settings_files(cfg.home, cfg.agents, notices))
    for notice in notices:
        level, _, message = notice.partition("  ")
        log(level, message)
    for _, _, _, _, servers in settings:
        for name, server in servers.items():
            if server.get("enabled", True) is False or server.get("disabled") is True or server.get("url"):
                continue
            cmd = server.get("command")
            if not isinstance(cmd, str) or not cmd or runs_code(Path(cmd).name, clis):
                continue
            found = system.which(cmd, path=PATH)
            if not found:
                continue
            executable, real = Path(found), Path(system.program_file(found))
            if runs_code(real.name, clis) or any(
                    part.lower().endswith(".app") for part in (*executable.parts[:-1], *real.parts[:-1])):
                continue
            yield name, executable, real


def package_under(real: Path, root: Path | None, manager: str) -> tuple[str, str, None] | None:
    if root is None or not real.is_relative_to(root):
        return None
    parts = real.relative_to(root).parts
    size = 2 if manager == "npm" and parts and parts[0].startswith("@") else 1
    return (manager, "/".join(parts[:size]), None) if len(parts) > size else None


def standalone_folder(home: Path, executable: Path, real: Path) -> Path | None:
    opt = Path("/usr/local/opt")
    if executable.is_relative_to(opt):
        parts = executable.relative_to(opt).parts
        if len(parts) > 1 and real.is_relative_to(root := (opt / parts[0]).resolve()):
            return root
    local = (home / ".local").resolve()
    if real.is_relative_to(local):
        folder = real.parent
        if folder.name in {"bin", "sbin", "libexec"}:
            folder = folder.parent
        if folder != local and folder.is_relative_to(local) and folder != local / "share":
            return folder
    if real.is_relative_to(opt) and len(parts := real.relative_to(opt).parts) > 1:
        return opt / parts[0]
    cellar = opt.parent / "Cellar"
    if real.is_relative_to(cellar) and len(parts := real.relative_to(cellar).parts) > 2:
        root = (opt / parts[0]).resolve()
        if real.is_relative_to(root):
            return root
    return None


def update_mcp_programs(log, cfg, dry: bool, *, state: UpdateState | None = None) -> None:
    """Update the programs enabled agents' stdio servers run: a Homebrew, npm, pipx or uv package within the upgrade
    guard, or a program listed in `program_updates` with its own command. A dry run runs nothing."""
    state = state or UpdateState()
    pipx = (Path(os.environ.get("PIPX_HOME") or cfg.home / ".local/pipx") / "venvs").resolve()

    @cache
    def npm_root() -> Path | None:
        if not system.which("npm", path=PATH):
            return None
        root = raw(["npm", "root", "-g"]).strip()
        return Path(os.path.realpath(root)) if root else None

    def uv_tool(cmd: Path, real: Path) -> tuple[str, str, None] | None:
        """The uv tool that installed the program, by uv's own listing: a link into the tool's folder on macOS and
        Linux, a copy in ~/.local/bin on Windows, in the folders UV_TOOL_DIR and XDG_DATA_HOME choose."""
        if not system.which("uv", path=PATH):
            return None
        for package in upgrades.installed(state, "uv").values():
            folder = Path(os.path.realpath(package.uv_directory)) if package.uv_directory else None
            if (folder and real.is_relative_to(folder)
                    or any(system.same_file(str(program), str(cmd)) for program in package.uv_programs)):
                return "uv", package.name, None
        return None

    package_resolvers = (
        lambda cmd, real: brew_package(real),
        lambda cmd, real: package_under(real, npm_root(), "npm"),
        lambda cmd, real: package_under(real, pipx, "pipx"),
        uv_tool,
    )
    seen_paths: set[Path] = set()
    seen_packages: set[tuple[str, str]] = set()
    for name, cmd, real in mcp_commands(cfg, log):
        if real in seen_paths:
            continue
        seen_paths.add(real)
        own = (cfg.program_updates.get(system.program_name(cmd.name))         # standalone.cmd is standalone
               or cfg.program_updates.get(system.program_name(real.name)))
        if own:
            if not dry:
                if folder := standalone_folder(cfg.home, cmd, real):
                    backups.save(folder)
                backups.save(real)
            act(log, dry, f"{cmd.name} update (MCP server {name})", list(own))
            continue
        managed = next((match for resolve in package_resolvers if (match := resolve(cmd, real))), None)
        if managed is None:
            continue
        kind, package, prefix = managed
        key = (kind, package)
        if key in seen_packages:
            continue
        seen_packages.add(key)
        if prefix and not brew_writable(prefix):
            log("skip", f"{cmd.name} comes from Homebrew in {prefix}, which another account owns; "
                        "update it from that account")
            continue
        if prefix:
            refresh_brew(log, dry, state, quiet=True)
        upgrades.upgrade(log, dry, state, "homebrew" if prefix else kind, package,
                         majors=cfg.global_major_updates, why=f"for MCP server {name}")


def how_installed(prefix: str | None = None) -> tuple[str, str]:
    """How this copy of agent-sync was installed: ("homebrew", brew prefix), ("pipx" or "uv", repo URL when that
    tool installed it from git, else "" for PyPI), ("git", repo URL), or ("other", why it can't update itself).
    pipx and uv name the install after the package: kasakir-agent-sync, from PyPI or from git."""
    real = system.path_text(os.path.realpath(prefix or sys.prefix))
    if "/Cellar/agent-sync/" in real + "/":
        return "homebrew", real.split("/Cellar/")[0]
    # Only where agent_sync was imported from: a uv launcher puts itself on sys.path as a zip, and a lookup there
    # keeps agent-sync.exe open, so update_self could not set it aside on Windows.
    site = str(Path(__file__).resolve().parents[1])
    try:
        found = next(iter(metadata.distributions(name=DISTRIBUTION, path=[site])), None)
        direct = json.loads(found and found.read_text("direct_url.json") or "{}")
    except ValueError:
        direct = {}
    url = direct.get("url", "") if direct.get("vcs_info", {}).get("vcs") == "git" else ""
    if f"/pipx/venvs/{DISTRIBUTION}" in real:
        return "pipx", url
    if (Path(real) / "uv-receipt.toml").is_file():     # `uv tool install`, as install.ps1 does, in any UV_TOOL_DIR
        return "uv", url
    if url:
        return "git", url
    return "other", "it runs from a source checkout or a plain pip install"


REPOSITORY = "https://github.com/Kasakir-AI/agent-sync"
OLD_NAME = "agent-sync"         # the uv tool or pipx venv of a copy from git before 0.11
TRASH = ".old-agent-sync"       # where the old uv tool goes on its way out, inside this tool's own folder


class Source(NamedTuple):
    manager: str        # "uv" or "pipx"
    package: str
    git: str            # the git URL it was installed from, "" for any other source
    programs: tuple[Path, ...] = ()
    python: str = ""    # pipx: the Python it recorded for the venv


def recorded_source(folder: Path) -> Source | None:
    """What a uv tool's receipt or a pipx venv's metadata records about the package it installed. uv writes
    `git = "https://github.com/o/r?rev=v1"`, pipx `"package_or_url": "git+https://github.com/o/r@v1"`."""
    try:
        if (receipt := folder / "uv-receipt.toml").is_file():
            tool = tomllib.loads(receipt.read_text(encoding="utf-8-sig"))["tool"]
            first = tool["requirements"][0]
            programs = tuple(Path(entry["install-path"]) for entry in tool.get("entrypoints", []))
            source = Source("uv", first["name"], first.get("git", ""), programs)
        elif (meta := folder / "pipx_metadata.json").is_file():
            recorded = json.loads(meta.read_text(encoding="utf-8-sig"))
            main, python = recorded["main_package"], recorded.get("source_interpreter")
            python = python.get("__Path__") if isinstance(python, dict) else None
            spec = main["package_or_url"]
            source = Source("pipx", main["package"], spec.removeprefix("git+") if spec.startswith("git+") else "",
                            python=python if isinstance(python, str) else "")
        else:
            return None
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None
    return source if isinstance(source.package, str) and isinstance(source.git, str) else None


def repository(url: str) -> str:
    """A git URL without its ref, query or .git, so a uv receipt's and a pipx spec's name one repository alike."""
    url = url.split("#")[0].split("?")[0]
    head, at, ref = url.rpartition("@")
    if at and "/" not in ref:                       # git+https://host/o/r@v1, not ssh://git@host/o/r
        url = head
    return url.rstrip("/").removesuffix(".git").casefold()


def starts_from(program: Path, folder: Path) -> bool:
    """The program runs the Python in `folder`: a link into it (macOS, Linux), or a uv launcher or script that
    names it (Windows copies the launcher, which names its Python inside)."""
    real = Path(os.path.realpath(program))
    if real.is_relative_to(os.path.realpath(folder)):
        return True
    try:
        data = real.read_bytes().lower()
    except OSError:
        return False
    return any(str(path).encode().lower() in data for path in (folder, folder.as_posix()))


def remove_old_tool(log, dry: bool = False, prefix: str | None = None) -> None:
    """A copy from git that updates to 0.11 lands under the package's name, kasakir-agent-sync, and its old entry,
    agent-sync, stays beside it. Remove that entry when it came from git, from this copy's repository or
    Kasakir-AI/agent-sync (`agent-sync` on PyPI is another project): uv's by deleting its folder, since
    `uv tool uninstall` would delete the programs the two share, and pipx's with `pipx uninstall`, which keeps them.
    A folder in use stays until the next run."""
    here = Path(os.path.realpath(prefix or sys.prefix))
    if here.name != DISTRIBUTION or (mine := recorded_source(here)) is None:
        return              # not the uv or pipx tool kasakir-agent-sync
    old = here.parent / OLD_NAME
    if not dry:
        system.remove_tree(here / TRASH, ignore_errors=True)
    theirs = recorded_source(old)
    if theirs is None or (theirs.manager, theirs.package) != (mine.manager, OLD_NAME) or not theirs.git:
        return
    if repository(theirs.git) not in {repository(url) for url in (REPOSITORY, mine.git) if url}:
        return
    entry = f"the old {theirs.manager} entry {OLD_NAME} ({old})"
    if dry:
        log("dry", f"would remove {entry}, left behind by the update to {DISTRIBUTION}")
        return
    if theirs.manager == "pipx":
        code, out = sh(["pipx", "uninstall", OLD_NAME], timeout=300)
        if code:
            log("info", f"{entry} stays until the next run: {out}")
            return
    else:
        if still := next((p for p in theirs.programs if p.exists() and starts_from(p, old)), None):
            log("skip", f"{entry} stays: {still} still runs it")
            return
        try:
            old.rename(here / TRASH)        # all at once: uv never sees a tool half deleted
        except OSError as error:
            log("info", f"{entry} stays until the next run: {error.strerror or error}")
            return
        system.remove_tree(here / TRASH, ignore_errors=True)
    log("ok", f"removed {entry}, left behind by the update to {DISTRIBUTION}")


def release_number(version: str) -> tuple[int, ...] | None:
    """A release's version as numbers to compare, without trailing zeros (0.10 is 0.10.0); None for anything else,
    such as a development build."""
    if not re.fullmatch(r"\d+(?:\.\d+)*", version):
        return None
    parts = [int(part) for part in version.split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def latest_release(url: str) -> str | None:
    """The newest vX.Y.Z tag of a git repository: a copy installed from git updates to releases, never to main."""
    found = []
    for line in raw(["git", "ls-remote", "--tags", "--refs", url, "v*"], timeout=60).splitlines():
        tag = line.rsplit("refs/tags/", 1)[-1]
        if tag.startswith("v") and (number := release_number(tag[1:])) is not None:
            found.append((number, tag))
    return max(found)[1] if found else None


def update_self(log, dry: bool = False, *, state: UpdateState | None = None) -> bool:
    """Update agent-sync the way it was installed. Returns True when a new version was installed."""
    kind, where = how_installed()
    before = __version__
    if kind == "homebrew":
        if not brew_writable(Path(where)):
            log("skip", f"agent-sync comes from Homebrew in {where}, which another account owns; update it there")
            return False
        refresh_brew(log, dry, state or UpdateState())
        if "agent-sync" not in raw(["brew", "outdated", "--formula", "agent-sync"], timeout=300, ok_codes=(0, 1)):
            log("ok", f"agent-sync {before} is current (Homebrew)")
            return False
        args = ["brew", "upgrade", "--formula", "agent-sync"]
    elif kind == "pipx" and not where:
        args = ["pipx", "upgrade", DISTRIBUTION]          # from PyPI
    elif kind == "uv" and not where:
        args = ["uv", "tool", "upgrade", DISTRIBUTION]
    elif kind in ("pipx", "uv", "git"):        # from a git repository: to its newest release, never to main
        tag = latest_release(where)
        if tag is None:
            log("skip", f"agent-sync found no release in {where}; it only updates to a release")
            return False
        # never down to an older release: a copy from main, or a development build, can be newer than every tag
        running = release_number(before)
        if running is not None and running >= release_number(tag[1:]):
            log("ok", f"agent-sync {before} is the latest release" if running == release_number(tag[1:])
                else f"agent-sync {before} is newer than the newest release, {tag}; it stays")
            return False
        # pipx --force without --python builds the venv again on pipx's own Python, maybe one it then refuses
        mine = recorded_source(Path(os.path.realpath(sys.prefix)))
        python = [f"--python={mine.python}"] if mine and mine.python and Path(mine.python).exists() else []
        args = {"pipx": ["pipx", "install", "--force", *python, f"git+{where}@{tag}"],
                "uv": ["uv", "tool", "install", "--upgrade", f"git+{where}@{tag}"],
                "git": [sys.executable, "-m", "pip", "install", "--quiet", "--upgrade", f"git+{where}@{tag}"]}[kind]
    else:
        log("skip", f"agent-sync can't update itself: {where}")
        return False
    # On Windows the running agent-sync.exe (and a status line Claude Code is running) can't be overwritten
    found = [Path(p) for name in ("agent-sync", "agent-sync-statusline") if (p := system.which(name, path=PATH))]
    moved = system.set_aside([Path(system.disk_name(str(p))) for p in found]) if not dry else []
    act(log, dry, "agent-sync upgrade", args)
    # what the installer didn't replace: a failed install, or one with nothing to do (`uv tool upgrade` of a pin)
    system.put_back(moved)
    if dry:
        return False
    after = sh([system.which("agent-sync", path=PATH) or "agent-sync", "--version"], timeout=60)[1]
    if after and after.split()[-1] != before:
        log("info", f"agent-sync: {before} -> {after.split()[-1]}")
        return True
    return False


TRIPLET = re.compile(r"\d+\.\d+\.\d+")
BUILD = "-agy."   # Antigravity's rebuilds of one release: 1.2.3-agy.1, 1.2.3-agy.2


def catalog_newer(installed: object, available: object) -> bool:
    """The catalog's version is newer than the installed one: a higher X.Y.Z; for equal numbers, the release of an
    installed prerelease or another Antigravity build of it. Never a move from a release to a prerelease."""
    if not isinstance(installed, str) or not isinstance(available, str) or installed == available:
        return False
    old_match, new_match = TRIPLET.match(installed), TRIPLET.match(available)
    if not old_match or not new_match:
        return False
    old, new = mcp.numbers(old_match[0]), mcp.numbers(new_match[0])
    old_suffix, new_suffix = installed[old_match.end():], available[new_match.end():]

    def prerelease(suffix: str) -> bool:
        return bool(suffix) and not suffix.startswith(BUILD)

    if prerelease(new_suffix) and not prerelease(old_suffix):
        return False
    if new != old:
        return new > old
    return (prerelease(old_suffix) and not new_suffix) or (
        old_suffix.startswith(BUILD) and new_suffix.startswith(BUILD))


def update_antigravity_plugins(log, dry: bool, home: Path) -> None:
    """Install newer versions from Antigravity's cached marketplaces."""
    config = system.read_json(home / ".gemini/config/config.json")
    installed = config.get("plugins")
    if not isinstance(installed, dict):
        return

    cache_root = home / ".gemini/antigravity-cli/cache/marketplaces"

    @cache
    def catalog(marketplace: str) -> dict:
        path = cache_root / marketplace / "marketplace.json"
        if not inside(cache_root, path):
            return {}
        entries = system.read_json(path).get("plugins")
        if not isinstance(entries, list):
            return {}
        return {entry["name"]: entry.get("version") for entry in entries
                if isinstance(entry, dict) and isinstance(entry.get("name"), str)}

    current = 0
    for name, plugin in installed.items():
        source = plugin.get("installedFrom") if isinstance(plugin, dict) else None
        if not isinstance(source, dict):
            continue
        marketplace, version = source.get("marketplace"), source.get("version")
        if not safe_id(marketplace) or not safe_id(name):
            continue
        latest = catalog(marketplace).get(name)
        if latest == version and isinstance(version, str) and TRIPLET.match(version):
            current += 1
        elif catalog_newer(version, latest):
            backup_plugins(home, "antigravity", dry, (home / ".gemini/config/plugins" / name,))
            act(log, dry, f"Antigravity plugin {name}", ["agy", "plugin", "install", f"{name}@{marketplace}"])
    if current:
        log("ok", f"Antigravity plugins are current ({current})")


PLUGIN_STATE = {   # the files each tool's plugin commands rewrite
    "claude": (".claude/plugins/installed_plugins.json", ".claude/plugins/known_marketplaces.json",
               ".claude/settings.json", ".claude.json"),
    "codex": (".codex/config.toml",),
    "cursor": (".cursor/cli-config.json",),
    "grok": (".grok/config.toml", ".grok/plugins/known_marketplaces.json"),
    "gemini": (".gemini/settings.json", ".gemini/extensions/extension-enablement.json"),
    "antigravity": (".gemini/config/config.json",),
}


def backup_plugins(home: Path, tool: str, dry: bool, folders: tuple[Path, ...] = ()) -> None:
    """Save the state files the tool's plugin commands rewrite, and the folders a command replaces or removes."""
    if not dry:
        for relative in PLUGIN_STATE[tool]:
            backups.save(home / relative, follow=True)
        for folder in folders:
            backups.save(folder)


def gemini_update_folders(home: Path) -> tuple[Path, ...]:
    root = home / ".gemini/extensions"
    return tuple(
        manifest.parent for manifest in sorted(root.glob("*/gemini-extension.json"))
        if isinstance(system.read_json(manifest).get("name"), str)
        and system.read_json(manifest.parent / ".gemini-extension-install.json").get("type")
        in ("git", "github-release", "local")
    )


def update_plugins(log, dry: bool = False, home: Path | None = None, *, enabled=DEFAULT_AGENTS) -> None:
    """Claude Code: refresh every marketplace, then update each user-installed plugin.
    Codex: refresh the Git plugin marketplaces you added; its installed plugins follow them.
    Cursor: refresh the plugin marketplaces you added (Cursor manages its built-in ones itself).
    Grok Build: refresh marketplaces, then update installed plugins.
    A dry run skips a CLI that never started in this account (it has no plugins yet)."""
    from . import skills as installed_skills

    home = home or Path.home()

    def usable(tool: str) -> bool:
        cmd = TOOLS[tool].command
        return tool in enabled and bool(system.which(cmd, path=PATH)) and (started(cmd, home) or not dry)

    if usable("claude"):
        backup_plugins(home, "claude", dry)
        act(log, dry, "Claude Code plugin marketplaces", ["claude", "plugin", "marketplace", "update"])
        try:
            plugins = json.loads(raw(["claude", "plugin", "list", "--json"]) or "[]")
        except ValueError:
            plugins = []
        installs = {pid: root for pid, (root, _, _) in installed_skills.plugin_installs(home).items()}
        for plugin in plugins if isinstance(plugins, list) else ():
            pid = plugin.get("id") if isinstance(plugin, dict) else None
            # a project-scope plugin can only be updated inside its project
            if safe_id(pid) and "@" in pid and not pid.endswith("@builtin") and plugin.get("scope") == "user":
                backup_plugins(home, "claude", dry, tuple(filter(None, [installs.get(pid)])))
                act(log, dry, f"Claude Code plugin {pid}", ["claude", "plugin", "update", pid])
    if usable("codex"):
        backup_plugins(home, "codex", dry)
        act(log, dry, "Codex plugin marketplaces", ["codex", "plugin", "marketplace", "upgrade"])
    if usable("cursor"):
        for line in raw(["cursor-agent", "plugin", "marketplace", "list"]).splitlines():
            parts = line.split()
            if (len(parts) >= 3 and parts[1] == "user" and parts[2].startswith(("https://", "git@"))
                    and safe_id(parts[0])):
                backup_plugins(home, "cursor", dry)
                act(log, dry, f"Cursor plugin marketplace {parts[0]}",
                    ["cursor-agent", "plugin", "marketplace", "update", parts[0]])
    if usable("grok"):
        backup_plugins(home, "grok", dry)
        act(log, dry, "Grok Build plugin marketplaces", ["grok", "plugin", "marketplace", "update"])
        act(log, dry, "Grok Build plugins", ["grok", "plugin", "update"])
    if usable("gemini"):
        backup_plugins(home, "gemini", dry, () if dry else gemini_update_folders(home))
        act(log, dry, f'{TOOLS["gemini"].name} extensions', [TOOLS["gemini"].command, "extensions", "update", "--all"])
    if "antigravity" in enabled and system.which(TOOLS["antigravity"].command, path=PATH):
        update_antigravity_plugins(log, dry, home)


def extra_steps(log, steps: list[dict], dry: bool = False) -> None:
    """Your own commands from the config, run in order at the end."""
    for step in steps:
        act(log, dry, step.get("name") or step["command"][0], list(step["command"]),
            timeout=int(step.get("timeout", 900)))
