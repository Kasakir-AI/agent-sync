"""Report duplicate plugins and prefer Codex's own plugin when it covers the same skills."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import backups, inventory, mcp, pending, system, tools
from .registry import DEFAULT_AGENTS, TOOLS

MARKETPLACE = re.compile(r"^\s*Marketplace\s+`([^`]+)`")
CATALOG_ROW = re.compile(r"^\s*(\S+)\s+(installed,\s*enabled|installed,\s*disabled|installed|not installed)"
                         r"(?=\s|$)\s*(\S+)?(?:\s+(.*))?$")
DOTTED = re.compile(r"\d+(?:\.\d+)*")


@dataclass(frozen=True)
class CatalogEntry:
    id: str
    name: str
    marketplace: str
    version: str
    installed: bool
    claude_format: bool = field(default=False, compare=False)


def parse_catalog(text: str) -> list[CatalogEntry]:
    entries = []
    market, claude_markets = "", set()
    for line in text.splitlines():
        if header := MARKETPLACE.match(line):
            market = header[1]
        if market and ".claude-plugin/marketplace.json" in line:
            claude_markets.add(market)
        if market and (row := CATALOG_ROW.match(line)):
            pid, status, version, _ = row.groups()
            name, _, marketplace = pid.partition("@")
            entries.append(CatalogEntry(
                pid if marketplace else f"{name}@{market}", name, marketplace or market,
                "" if version in (None, "-", "—") else version, status != "not installed",
            ))
    return [CatalogEntry(e.id, e.name, e.marketplace, e.version, e.installed, e.marketplace in claude_markets)
            for e in entries]


CATALOG_TIMEOUT = 10


def parse_marketplaces(text: str) -> list[str]:
    names: list[str] = []
    in_table = False
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "MARKETPLACE":
            in_table = True
            continue
        if in_table and tools.safe_id(parts[0]) and parts[0] not in names:
            names.append(parts[0])
    return names


def codex_catalog(home: Path | None = None, log=None, *,
                  installed: list[inventory.Plugin] | None = None,
                  timeout: int = CATALOG_TIMEOUT) -> list[CatalogEntry]:
    code, detail, stdout = tools.capture(["codex", "plugin", "marketplace", "list"], timeout=timeout)
    if code == 0:
        marketplaces = parse_marketplaces(stdout)
    else:
        pending.incomplete()
        marketplaces = []
        if log is not None:
            log("info", f"Codex plugin marketplace list failed, so only the marketplaces of installed plugins "
                        f"were checked for Codex's own plugins{': ' + detail if detail else ''}")
    if installed is None and home is not None:
        installed = inventory.plugins(home, ("codex",))["codex"]
    for plugin in installed or ():
        if plugin.marketplace and tools.safe_id(plugin.marketplace) and plugin.marketplace not in marketplaces:
            marketplaces.append(plugin.marketplace)
    entries: list[CatalogEntry] = []
    for market in marketplaces:
        code, detail, stdout = tools.capture(["codex", "plugin", "list", "-m", market], timeout=timeout)
        if code == 0:
            entries.extend(parse_catalog(stdout))
        else:
            pending.incomplete()
            if log is not None:
                log("info", f"Codex's {market} marketplace did not answer, so its plugins were not checked as "
                            f"replacements this run{': ' + detail if detail else ''}")
    return entries


def twice(home: Path, *, enabled=DEFAULT_AGENTS) -> list[str]:
    """A line per plugin a tool loads from two marketplaces. A pair whose removal already waits for approval gets
    an info line instead of a second warning."""
    lines = []
    for tool, found in inventory.plugins(home, enabled).items():
        families: dict[str, list[inventory.Plugin]] = {}
        for plugin in found:
            families.setdefault(plugin.family, []).append(plugin)
        for family, group in families.items():
            if len({p.marketplace for p in group}) > 1:
                copies = ", ".join(f"{p.id} {p.version}".rstrip() for p in group)
                waiting = [p.id for p in group if pending.asked(f"plugin:{tool}:{p.id}")]
                if waiting:
                    lines.append(f"info  {TOOLS[tool].name} loads plugin {family} twice until you approve removing "
                                 f"{', '.join(waiting)}: waiting for your approval")
                else:
                    lines.append(f"{TOOLS[tool].name} loads plugin {family} twice: {copies}")
    return lines


def numbers(version: str) -> tuple[int, ...]:
    """A plain dotted release's numbers; () for anything else, such as a prerelease."""
    return mcp.numbers(version) if DOTTED.fullmatch(version) else ()


def version_problem(current: str, candidate: str) -> str:
    if candidate == current:
        return ""
    old, new = numbers(current), numbers(candidate)
    if not old or not new:
        return "its version could not be compared"
    if new < old:
        return f"it is older ({candidate} < {current})"
    return ""


def label(plugin: inventory.Plugin | CatalogEntry) -> str:
    return f"{plugin.id} {plugin.version}".rstrip()


def skill_problem(old: inventory.Plugin, candidate: inventory.Plugin) -> str:
    missing = sorted(old.skill_names - candidate.skill_names)
    if not missing:
        return ""
    names = ", ".join(missing[:8]) + (", ..." if len(missing) > 8 else "")
    if len(missing) == 1:
        return f"it lacks one of its skills ({names})"
    return f"it lacks {len(missing)} of its skills ({names})"


def parts_problem(old: inventory.Plugin, candidate: inventory.Plugin) -> str:
    missing = sorted((old.parts - candidate.parts).elements())
    if not missing:
        return ""
    names = ", ".join(" ".join(part.split(":", 2)[:2]) for part in missing[:8])
    if len(missing) > 8:
        names += ", ..."
    return f"it lacks {'one' if len(missing) == 1 else len(missing)} of its commands, agents or hooks ({names})"


def counterpart(old: inventory.Plugin, candidate: inventory.Plugin) -> bool:
    """`candidate` is Codex's own version of `old`: the same family, or (a Codex app with another display name)
    at least half of `old`'s skills by name."""
    if candidate.made_for != "codex" or candidate.id == old.id:
        return False
    shared = len(old.skill_names & candidate.skill_names)
    return candidate.family == old.family or (bool(old.skill_names) and shared * 2 >= len(old.skill_names))


def replacement_problem(old: inventory.Plugin, candidate: inventory.Plugin) -> str:
    if reason := (version_problem(old.version, candidate.version) or skill_problem(old, candidate)
                  or parts_problem(old, candidate)):
        return reason
    endpoints = {inventory.endpoint(server) for _, server in candidate.servers}
    for name, server in old.servers:
        if (endpoint := inventory.endpoint(server)) and endpoint not in endpoints:
            return f"it lacks one of its MCP servers ({name})"
    return ""


def own_versions(home: Path, dry: bool, log, *, enabled=DEFAULT_AGENTS, state_dir: Path,
                 catalog=None, run=None) -> None:
    if "codex" not in enabled:
        return
    loaded = inventory.plugins(home, ("codex",))["codex"]
    rejected = state_dir / "plugin-choices.json"
    choices = system.read_json(rejected)
    available = None

    def command(action: str, pid: str) -> bool:
        if not all(tools.safe_id(part) for part in pid.partition("@")[::2]):
            log("WARN", f"skipped Codex {action} of plugin {pid!r}: not a plugin id agent-sync passes to a command")
            return False
        args = ["codex", "plugin", action, pid]
        backups.save(home / ".codex/config.toml", follow=True)
        name, _, marketplace = pid.partition("@")
        backups.save(home / ".codex/plugins/cache" / marketplace / name)
        return tools.act(log, False, f"Codex {action} {pid}", args, run=run)

    def switch(old: inventory.Plugin, candidate: inventory.Plugin) -> None:
        key = f"plugin:codex:{old.id}"
        if pending.due(key, f"Codex plugin {old.id}") and not dry:
            if command("remove", old.id):
                pending.removed(key)
                log("ok", f"switched Codex from {label(old)} to its own {label(candidate)}")
        elif not pending.keeps(key):
            if pending.asked(key):
                pending.plugin_replacement("codex", old.id, candidate.id)
            log("info", f"Codex has both {label(old)} and {label(candidate)} installed")

    for old in loaded:
        if old.made_for != "claude" or pending.keeps(f"plugin:codex:{old.id}"):
            continue
        skipped = choices.get(old.id, {})
        own = [p for p in loaded if counterpart(old, p)]
        if own:
            own.sort(key=lambda p: numbers(p.version), reverse=True)
            options = [(p, replacement_problem(old, p)) for p in own]
            candidate, reason = next(((p, why) for p, why in options if not why), options[0])
            if reason:
                log("info", f"Codex keeps {old.id} next to its own {candidate.id}: {reason}")
            else:
                switch(old, candidate)
            continue

        if available is None:
            available = codex_catalog(home, log, installed=loaded) if catalog is None else catalog()
        options = [entry for entry in available if not entry.installed and not entry.claude_format
                   and entry.marketplace != old.marketplace and inventory.family(entry.name) == old.family
                   and (not isinstance(skipped, dict) or skipped.get(entry.id) != entry.version)]
        if not options:
            continue
        entry = max(options, key=lambda e: (not version_problem(old.version, e.version), numbers(e.version)))
        if reason := version_problem(old.version, entry.version):
            log("info", f"Codex keeps {old.id} over its own {entry.id}: {reason}")
            continue
        if dry:
            log("dry", f"would try Codex's own {label(entry)} in place of {label(old)}")
            continue
        # a plugin from another marketplace can bring hooks and MCP servers: install it only once approved
        add = f"plugin:codex:{old.id}@{entry.id}"
        if not pending.due(add, f"install Codex's own {label(entry)} from the {entry.marketplace} marketplace "
                                f"to try in place of {label(old)}") or not command("add", entry.id):
            continue
        pending.removed(add)
        refreshed = inventory.plugins(home, ("codex",))["codex"]
        candidate = next((p for p in refreshed if p.id == entry.id and p.made_for == "codex"), None)
        reason = (replacement_problem(old, candidate) if candidate
                  else "the Codex-format install could not be verified")
        if reason:
            choices[old.id] = {**(skipped if isinstance(skipped, dict) else {}), entry.id: entry.version}
            system.write_private_json(rejected, choices)
            if not command("remove", entry.id):
                log("WARN", f"Codex's own {entry.id} failed its check ({reason}) and could not be removed; it is "
                            f"still installed next to {old.id}")
            log("info", f"Codex keeps {old.id} over its own {entry.id}: {reason}")
        elif candidate:
            loaded.append(candidate)
            switch(old, candidate)
