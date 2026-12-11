"""Maintain user-level MCP servers in the enabled tools.

- Claude Code: ~/.claude.json, top-level "mcpServers" (user scope)
- Cursor:      ~/.cursor/mcp.json, "mcpServers"
- Codex:       ~/.codex/config.toml, [mcp_servers.<name>] tables
- GitHub Copilot CLI: ~/.copilot/mcp-config.json, "mcpServers" with a type and a tool list in each entry
Servers are added when missing. A server that already exists in a target is left alone (it may carry local
approvals or tool settings).
"""
from __future__ import annotations

import functools
import json
import os
import re
import tempfile
import time
import tomllib
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from . import inventory, pending, system, tools
from .privacy import secret_values
from .registry import DEFAULT_AGENTS, TOOLS, grouped_paths, paths
from .tomledit import PART, basic_string, key_text


class InvalidSettings(ValueError):
    pass


def server_table(data: dict, key: str) -> dict:
    servers = data.get(key, {})
    if not isinstance(servers, dict):
        raise InvalidSettings(f"{key} must be an object")
    return servers


def json_settings(text: str) -> dict:
    data = json.loads(text) if text.strip() else {}
    if not isinstance(data, dict):
        raise InvalidSettings("settings must be a JSON object")
    return data


def json_servers(text: str) -> dict[str, dict]:
    return server_table(json_settings(text), "mcpServers")


def codex_entries(text: str) -> dict:
    return server_table(tomllib.loads(text), "mcp_servers")


def codex_servers(text: str) -> dict[str, dict]:
    return {name: {key: value for key, value in entry.items() if key in ("command", "args", "env", "url")}
            for name, entry in codex_entries(text).items() if isinstance(entry, dict)}


def read_gemini(text: str) -> dict[str, dict]:
    # Gemini's `url` is SSE. Only `httpUrl` is portable to every target.
    return {name: {**{key: value for key, value in server.items() if key not in ("url", "httpUrl")},
                   **({"url": server["httpUrl"]} if server.get("httpUrl") else {})}
            for name, server in json_servers(text).items() if isinstance(server, dict)}


def read_antigravity(text: str) -> dict[str, dict]:
    return {name: {**{key: value for key, value in server.items() if key != "serverUrl"},
                   **({"url": url} if (url := server.get("url") or server.get("serverUrl")) else {})}
            for name, server in json_servers(text).items() if isinstance(server, dict)}


READERS = {
    "claude-json": json_servers,
    "codex-toml": codex_servers,
    "cursor-json": json_servers,
    "grok-toml": codex_servers,
    "gemini-json": read_gemini,
    "antigravity-json": read_antigravity,
    "copilot-json": json_servers,
}


def read(home: Path, tool: str) -> dict[str, dict]:
    agent = TOOLS[tool]
    if agent.mcp is None:
        return {}
    path = home / agent.mcp
    return READERS[agent.mcp_format](path.read_text(encoding="utf-8-sig")) if path.exists() else {}


def settings_problem(path: Path, error: Exception) -> str:
    level = "WARN" if isinstance(error, InvalidSettings) else "FAIL"
    return f"{level}  MCP servers in {path}: {error}"


def portable(server: dict) -> dict | None:
    """The part every tool understands: a stdio command (command/args/env) or a remote url."""
    if not isinstance(server, dict):
        return None
    if command := server.get("command"):
        args, env = server.get("args"), server.get("env")
        args = [] if args is None else args
        if not isinstance(command, str) or not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
            return None
        if env is not None and not isinstance(env, dict):
            return None
        out = {"command": command, "args": args.copy()}
        if env:
            out["env"] = env.copy()
        return out
    for key in ("url", "httpUrl", "serverUrl"):
        if isinstance(url := server.get(key), str) and url:
            return {"url": url}
    return None


def toml_value(v) -> str:
    if isinstance(v, str):
        return basic_string(v)
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    raise TypeError(type(v))


def codex_block(name: str, s: dict) -> str:
    name = key_text(name)
    lines = [f"\n[mcp_servers.{name}]"]
    for key in ("command", "args", "url"):
        if key in s:
            lines.append(f"{key} = {toml_value(s[key])}")
    if s.get("env"):
        lines.append(f"\n[mcp_servers.{name}.env]")
        lines += [f"{basic_string(k)} = {toml_value(str(v))}" for k, v in s["env"].items()]
    return "\n".join(lines) + "\n"


def add_codex(text: str, missing: dict[str, dict]) -> str:
    updated = text + "".join(codex_block(name, server) for name, server in missing.items())
    tomllib.loads(updated)
    return updated


def add_json(text: str, missing: dict[str, dict]) -> str:
    data = json_settings(text)
    data["mcpServers"] = {**server_table(data, "mcpServers"), **missing}
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def gemini_entry(server: dict) -> dict:
    return {"httpUrl" if key == "url" else key: value for key, value in server.items()}


def add_gemini(text: str, missing: dict[str, dict]) -> str:
    return add_json(text, {name: gemini_entry(server) for name, server in missing.items()})


def copilot_entry(server: dict) -> dict:
    """A server as GitHub Copilot CLI's settings write it: a type, and every tool unless the entry names some."""
    return {"type": "local" if "command" in server else "http", **server, "tools": server.get("tools", ["*"])}


def add_copilot(text: str, missing: dict[str, dict]) -> str:
    return add_json(text, {name: copilot_entry(server) for name, server in missing.items()})


# How an added server reads back, where that differs from the portable server: Copilot gives each entry a type
STORED = {"copilot-json": copilot_entry}


ADDERS = {
    "claude-json": add_json,
    "codex-toml": add_codex,
    "cursor-json": add_json,
    "grok-toml": add_codex,
    "gemini-json": add_gemini,
    "antigravity-json": add_json,
    "copilot-json": add_copilot,
}


# An authorization header or API key given on the command line, such as `--header "Authorization: Bearer x"`.
AUTH_ARG = re.compile(r"(?i)\b(?:(?:proxy-)?authorization|x-api-key|api-key|cookie)\s*:\s*"
                      r"(?:(?:bearer|basic|token)\s+)?(\S+)"
                      r"|\bbearer\s+(\S{8,})")
ENV_REFERENCE = re.compile(r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?")   # ${TOKEN} names a value each tool sets itself


def credential_arg(arg: str) -> bool:
    if (match := AUTH_ARG.search(arg)) and not ENV_REFERENCE.fullmatch(match[1] or match[2]):
        return True
    value = arg.split("=", 1)[1] if arg.startswith("-") and "=" in arg else arg      # --url=https://...
    return value.lower().startswith(("http://", "https://")) and credential_url(value)


CREDENTIAL_PARAM = re.compile(r"(?i)^(?:key|api[-_]?key|apikey|token|access[-_]?token|auth|secret|password|pass|"
                              r"sig|signature|client[-_]?secret|session)$")


def credential_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        userinfo = parts.username is not None
    except ValueError:
        return True
    named = any(CREDENTIAL_PARAM.match(name) and not ENV_REFERENCE.fullmatch(value)
                for name, value in parse_qsl(parts.query))
    return userinfo or named or bool(secret_values(unquote(url)))


def without_secrets(server: dict) -> tuple[dict, list[str]]:
    """Redact credential-bearing fields and give the names that need local values."""
    redacted = server.copy()
    env = server.get("env") or {}
    secret = [var for var, value in env.items()
              if secret_values(str(value)) or secret_values(f"{var}={value}")]
    if secret:
        redacted["env"] = {var: "[redacted]" if var in secret else value for var, value in env.items()}
    args = server.get("args", [])
    if any(secret_values(arg) or credential_arg(arg) for arg in args) or any(
        flag.startswith("--") and "=" not in flag and not value.startswith("--") and secret_values(f"{flag}={value}")
        for flag, value in zip(args, args[1:], strict=False)
    ):
        redacted["args"] = ["[redacted]"]
        secret.append("args")
    if (url := server.get("url")) and credential_url(url):
        redacted["url"] = "[redacted]"
        secret.append("url")
    return redacted, secret


def mirror(home: Path, source: str, dry: bool = False, *, enabled=DEFAULT_AGENTS) -> list[str]:
    from . import writes  # writes builds on this module

    enabled = tuple(enabled)
    try:
        wanted = {k: p for k, v in read(home, source).items() if (p := portable(v))}
    except (OSError, ValueError) as error:
        return [settings_problem(home / TOOLS[source].mcp, error)]
    locations = paths(home, enabled, "mcp")
    loaded = inventory.plugins(home, enabled)
    changes = []
    for path, readers in grouped_paths(locations).items():
        if path == locations.get(source):
            continue
        tool = readers[0]
        servers = [entry for plugin in reader_plugins(loaded, readers) for entry in plugin.servers]
        brought: dict[str, set[inventory.Endpoint | None]] = {}
        for name, server in servers:
            brought.setdefault(name, set()).add(inventory.endpoint(server))
        endpoints = {endpoint for choices in brought.values() for endpoint in choices if endpoint is not None}
        found: list[str] = []

        def add(text: str, tool=tool, readers=readers, brought=brought, endpoints=endpoints, found=found) -> str:
            have = READERS[TOOLS[tool].mcp_format](text)
            stored = STORED.get(TOOLS[tool].mcp_format, lambda server: server)
            found.clear()
            missing = {}
            for name, server in wanted.items():
                if name in have:
                    continue
                endpoint = inventory.endpoint(server)
                if any(other != endpoint for other in brought.get(name, ())):
                    found.append(f"WARN  MCP server {name} not added to {tool_names(readers)}: a plugin there brings "
                                 "a different server of that name. Rename one of them to load both.")
                    continue
                if endpoint in endpoints:
                    continue
                _, unset = without_secrets(server)
                copied = server
                if unset:                       # copied without the credential env values, which each tool sets itself
                    kept = {var: value for var, value in server.get("env", {}).items() if var not in unset}
                    copied = {**{key: value for key, value in server.items() if key != "env"},
                              **({"env": kept} if kept else {})}
                if stored(server) in have.values() or stored(copied) in have.values() or copied in missing.values():
                    continue                    # there under another name: a second name would be removed again
                found += [f"WARN  MCP server {name} in {tool_names(readers)} needs {var} set: agent-sync does not "
                          "copy values that look like credentials" for var in unset]
                if "args" in unset or "url" in unset:
                    continue                    # a credential inside the command line or address can't be left out
                missing[name] = copied
            found += [f"{'would add' if dry else 'added'} MCP server {name} to {tool}" for name in missing]
            return ADDERS[TOOLS[tool].mcp_format](text, missing) if missing else text

        try:
            writes.update_text(path, add, new_mode=0o600, dry=dry)
        except writes.Raced as raced:
            changes.append(f"WARN  {raced}")
            continue
        except (OSError, ValueError) as error:
            changes.append(settings_problem(path, error))
            continue
        changes += found
    return changes


def reader_plugins(loaded: dict[str, list[inventory.Plugin]], readers: tuple[str, ...]):
    return (plugin for tool in readers for plugin in loaded.get(tool, []))


def tool_names(readers: tuple[str, ...]) -> str:
    return ", ".join(TOOLS[tool].name for tool in readers)


def groups(home: Path, enabled) -> dict[Path, tuple[str, ...]]:
    return grouped_paths(paths(home, enabled, "mcp"))


def settings_files(home: Path, enabled, failed: list[str] | None = None):
    """The original text and raw server entries in each settings file. A file that can't be read is skipped (and
    named in `failed`, when given)."""
    for path, readers in groups(home, enabled).items():
        try:
            text, codex = path.read_bytes().decode("utf-8-sig"), TOOLS[readers[0]].mcp_format.endswith("-toml")
            entries = codex_entries(text) if codex else json_servers(text)
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as error:
            if failed is not None:
                failed.append(settings_problem(path, error))
            continue
        yield path, readers, codex, text, {k: v for k, v in entries.items() if isinstance(v, dict)}


COPY_KEYS = {"command", "args", "env", "url", "httpUrl", "serverUrl", "type", "enabled"}


def dedupe(home: Path, dry: bool, *, enabled=DEFAULT_AGENTS, source: str | None = None) -> list[str]:
    """Remove a settings entry a loaded plugin brings exactly, after approval. The source tool's settings are never
    touched: the mirror reads them, so other tools (and ones added later) depend on them."""
    from . import writes

    enabled = tuple(enabled)
    loaded = inventory.plugins(home, enabled)
    lines: list[str] = []
    for path, readers in groups(home, enabled).items():
        if source in readers:
            continue
        codex = TOOLS[readers[0]].mcp_format.endswith("-toml")
        owner = f"mcp:{readers[0]}"
        providers = {}
        for plugin in reader_plugins(loaded, readers):
            for server_name, server in plugin.servers:
                if identity := inventory.endpoint(server):
                    providers.setdefault(identity, []).append((plugin.id, server))
                providers.setdefault(("name", server_name), []).append((plugin.id, server))
        found: list[str] = []
        removed: list[str] = []

        def remove(text: str, path=path, readers=readers, codex=codex, owner=owner, providers=providers,
                   found=found, removed=removed) -> str:
            found.clear()
            removed.clear()
            entries = codex_entries(text) if codex else json_servers(text)
            updated = text
            for name, server in entries.items():
                key = f"{owner}:{name}"
                if not isinstance(server, dict) or pending.keeps(key):
                    continue
                matches = [*providers.get(inventory.endpoint(server), ()), *providers.get(("name", name), ())]
                if not matches:
                    continue
                own = portable(server)
                exact = next((pid for pid, other in matches if own is not None and own == portable(other)), None)
                if (not exact or set(server) - COPY_KEYS or server.get("enabled", True) is not True
                        or (server.get("env") and "env" not in (own or {}))):
                    found.append(f'WARN  {tool_names(readers)} load MCP server {name} twice '
                                 f'(settings and plugin {matches[0][0]}); remove one, or add "{key}" '
                                 'to keep_installed to stop this warning')
                    continue
                what = f"MCP server {name} from {tool_names(readers)} settings: plugin {exact} brings the same server"
                if not pending.due(key, what) or dry:
                    continue
                try:
                    updated = (writes.codex_mcp_text if codex else writes.json_mcp_text)(updated, name, None)
                except ValueError:
                    found.append(f"WARN  could not remove MCP server {name} from {path}: its entry is written in a "
                                 "form agent-sync does not edit (remove it by hand)")
                    continue
                found.append(f"removed {what}")
                removed.append(key)
            return updated

        try:
            writes.update_text(path, remove, dry=dry)
        except writes.Raced as raced:
            lines.append(f"WARN  {raced}")
            continue
        except (OSError, ValueError) as error:
            lines.append(settings_problem(path, error))
            continue
        pending.complete(owner)
        lines += found
        for key in removed:
            pending.removed(key)
    return lines


def same_server_twice(home: Path, dry: bool = True, *, enabled=DEFAULT_AGENTS, source: str | None = None,
                      fix: bool = False) -> list[str]:
    """One settings file listing one server under several names. With `fix`, a later entry whose whole config equals
    the first one's is backed up and removed (dry: "would remove"); the source tool's settings are never touched.
    The rest are warnings."""
    from . import writes

    lines = []
    for path, readers, codex, _, entries in settings_files(home, enabled, lines):
        names: dict[inventory.Endpoint, list[str]] = {}
        for name, server in entries.items():
            if identity := inventory.endpoint(server):
                names.setdefault(identity, []).append(name)
        repeats = []
        for first, *later in (group for group in names.values() if len(group) > 1):
            same = [name for name in later if fix and source not in readers and entries[name] == entries[first]
                    and not pending.keeps(f"mcp:{readers[0]}:{name}")]
            repeats += [(name, first) for name in same]
            if differ := [name for name in later if name not in same]:
                lines.append(f"WARN  {tool_names(readers)} settings list the same MCP server more than once: "
                             + ", ".join([first, *differ]))
        if not repeats:
            continue

        def drop(text: str, codex=codex, repeats=repeats) -> str:
            for name, _ in repeats:
                text = (writes.codex_mcp_text if codex else writes.json_mcp_text)(text, name, None)
            return text

        try:
            if not dry:
                writes.update_text(path, drop)
        except (OSError, ValueError) as error:
            lines.append(f"WARN  could not remove repeated MCP servers from {path}: {error}")
            continue
        lines += [f"{'would remove' if dry else 'removed'} MCP server {name} from {tool_names(readers)} settings: "
                  f"the same as {first}" for name, first in repeats]
    return lines


def npm_latest(package: str) -> str:
    return tools.raw(["npm", "view", package, "version"]).strip()


def npm_released(package: str) -> dict[str, str]:
    """When each version of `package` was published (ISO 8601 times)."""
    try:
        times = json.loads(tools.raw(["npm", "view", package, "time", "--json"]) or "{}")
    except ValueError:
        return {}
    if isinstance(times, list) and len(times) == 1:     # npm 12 wraps a single answer in a list
        times = times[0]
    return {key: value for key, value in times.items() if isinstance(value, str)} if isinstance(times, dict) else {}


NUMBERS = re.compile(r"v?(\d+(?:\.\d+)*)")


def numbers(version: str) -> tuple[int, ...]:
    """The leading dotted numbers of a version (`v1.2.3-rc.1` -> (1, 2, 3)); () when there are none. Trailing zeros
    go, so `1.2` and `1.2.0` are the same release and compare as equal."""
    match = NUMBERS.match(version)
    if not match:
        return ()
    found = tuple(map(int, match[1].split(".")))
    while len(found) > 1 and found[-1] == 0:
        found = found[:-1]
    return found


def npm_newest(package: str, major: int) -> str:
    """The newest release of `package` in one major version ("" when unknown). On Windows the range ^major is
    written `{major}.x`, which npm reads the same: npm runs through cmd.exe there, which would read the ^."""
    spec = f"{package}@{major}.x" if system.WINDOWS else f"{package}@^{major}"
    try:
        found = json.loads(tools.raw(["npm", "view", spec, "version", "--json"]) or "null")
    except ValueError:
        return ""
    found = [found] if isinstance(found, str) else found if isinstance(found, list) else []
    return max((version for version in found if isinstance(version, str)), key=numbers, default="")


RUNNERS = {"npx": (), "bunx": (), "pnpm": ("dlx",), "npm": ("exec", "x")}
PACKAGE_FLAGS = ("-p", "--package")
NPM_SPEC = re.compile(r"(?P<package>(?:@[\w.-]+/)?[\w][\w.-]*)@(?P<version>\d+\.\d+\.\d+"
                      r"(?:-[\w.-]+)?)")


def npm_pins(server: dict):
    """(argument index, package, version) of each pinned package the runner runs: the operands of -p/--package and
    the first argument that is not a flag. Arguments after that belong to the server."""
    command, args = server.get("command"), server.get("args")
    if not isinstance(command, str) or not isinstance(args, list):
        return
    runner = system.program_name(Path(command).name)      # npx.cmd on Windows is npx
    if runner not in RUNNERS:
        return
    index, subcommand = 0, RUNNERS[runner]
    if subcommand:
        while index < len(args) and isinstance(args[index], str) and args[index].startswith("-"):
            index += 1
        if index >= len(args) or args[index] not in subcommand:
            return
        index += 1
    while index < len(args):
        arg = args[index]
        if not isinstance(arg, str) or arg == "--":
            return
        operand = None
        if arg in PACKAGE_FLAGS and index + 1 < len(args):
            index += 1
            operand = args[index]
        elif arg.startswith("--package="):
            operand = arg.partition("=")[2]
        elif not arg.startswith("-"):
            operand = arg
        if isinstance(operand, str) and (spec := NPM_SPEC.fullmatch(operand)):
            yield index, spec["package"], spec["version"]
        if not arg.startswith("-"):
            return
        index += 1


PLAIN_VERSION = re.compile(r"\d+\.\d+\.\d+")
JSON_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
TOML_STRING = re.compile(PART)


def pin_update(current: str, latest: str) -> bool:
    if not PLAIN_VERSION.fullmatch(latest or ""):
        return False
    base, sep, _ = current.partition("-")
    old, new = (tuple(map(int, version.split("."))) for version in (base, latest))
    return new > old or (new == old and bool(sep))


def pin_text(text: str, codex: bool, name: str, index: int, old: str, new: str) -> str:
    """Replace the string whose parsed value is the selected server argument."""
    parse = tomllib.loads if codex else json.loads
    expected = parse(text)
    expected["mcp_servers" if codex else "mcpServers"][name]["args"][index] = new
    for match in (TOML_STRING if codex else JSON_STRING).finditer(text):
        token = match.group()
        if token.startswith("'") and codex:
            value, replacement = token[1:-1], f"'{new}'"
        elif token.startswith('"'):
            try:
                value = tomllib.loads(f"arg = {token}")["arg"] if codex else json.loads(token)
            except ValueError:
                continue
            replacement = basic_string(new) if codex else json.dumps(new)
        else:
            continue
        if value == old:
            updated = text[:match.start()] + replacement + text[match.end():]
            try:
                if parse(updated) == expected:
                    return updated
            except ValueError:
                continue
    raise ValueError(f"could not update the pinned MCP argument for {name!r}")


SETTLE_DAYS = 2   # a release this new may still be pulled; wait before every tool runs it


def settled(released: str | None, now: float) -> bool:
    try:
        stamp = datetime.fromisoformat(released.replace("Z", "+00:00")).timestamp() if released else None
    except ValueError:
        stamp = None
    return stamp is not None and now - stamp >= SETTLE_DAYS * 86400


def pin_server(server: dict) -> dict | None:
    endpoint = inventory.endpoint({key: server[key] for key in ("command", "args") if key in server})
    if not isinstance(endpoint, tuple):
        return None
    normalized = {**server, "args": endpoint[1]}
    if normalized.get("env") in (None, {}):
        normalized.pop("env", None)
    if normalized.get("type") == "stdio":
        normalized.pop("type")
    if normalized.get("enabled") is True:
        normalized.pop("enabled")
    return normalized


def pins(home: Path, dry: bool, *, enabled=DEFAULT_AGENTS, keep: list[str], latest=npm_latest,
         released=npm_released, major: bool = False, now: float | None = None) -> list[str]:
    """Move each pinned npm package of a stdio server to its newest release: not across a major version (unless
    `major`), not to a release under two days old, and not for a server a plugin of that tool brings too."""
    from . import writes

    now = time.time() if now is None else now
    lines: list[str] = []
    loaded = inventory.plugins(home, enabled)
    files = list(settings_files(home, enabled, lines))
    pinned: dict[str, set[str]] = {}
    for _, _, _, _, entries in files:                # every lookup first, before reading a file to change it
        for name, server in entries.items():
            for _, package, version in npm_pins(server):
                if name not in keep:
                    pinned.setdefault(package, set()).add(version)
    wanted: dict[str, tuple[str, set[str]]] = {}     # package -> (the release to move to, the versions that move)
    notes = []
    for package, versions in pinned.items():
        available = latest(package)
        movable = {version for version in versions if pin_update(version, available)}
        same_major = {version for version in movable if version.split(".")[0] == available.split(".")[0]}
        if movable - same_major and not major:
            notes.append(f"info  {package} {available} is a new major version; MCP servers keep "
                         f"{', '.join(sorted(movable - same_major))} (set mcp_major_updates = true to move them)")
        movable = movable if major else same_major
        if movable and not settled(released(package).get(available), now):
            notes.append(f"info  {package} {available} is under {SETTLE_DAYS} days old; MCP servers move to it later")
            continue
        if movable:
            wanted[package] = (available, movable)
    for path, readers, codex, _, _ in files:
        brought = [normalized for plugin in reader_plugins(loaded, readers)
                   for _, server in plugin.servers if (normalized := pin_server(server)) is not None]
        found: list[str] = []

        def bump(text: str, path=path, readers=readers, codex=codex, brought=brought, found=found) -> str:
            found.clear()
            entries = codex_entries(text) if codex else json_servers(text)
            updated = text
            for name, server in entries.items():
                if name in keep or not isinstance(server, dict) or pin_server(server) in brought:
                    continue
                for index, package, version in npm_pins(server):
                    available, movable = wanted.get(package, ("", ()))
                    if version not in movable:
                        continue
                    try:
                        arg = server["args"][index]
                        updated = pin_text(updated, codex, name, index, arg, arg.removesuffix(version) + available)
                    except (ValueError, KeyError, TypeError):
                        found.append(f"WARN  could not update MCP server {name} in {path}: its entry is written in a "
                                     "form agent-sync does not edit")
                        continue
                    found.append(f"{'would update' if dry else 'updated'} MCP server {name} in "
                                 f"{tool_names(readers)} settings: {package} {version} -> {available}")
            return updated

        try:
            writes.update_text(path, bump, dry=dry)
        except writes.Raced as raced:
            lines.append(f"WARN  {raced}")
            continue
        except (OSError, ValueError) as error:
            lines.append(settings_problem(path, error))
            continue
        lines += found
    return lines + list(dict.fromkeys(notes))


class NpmLookup:
    """Cached npm lookups for one run, sharing one temporary npm cache (its logs and downloads stay out of yours)."""

    def __init__(self):
        self.folder = tempfile.TemporaryDirectory(prefix="agent-sync-npm.")
        self.latest = functools.cache(lambda package: self.view(npm_latest, package))
        self.released = functools.cache(lambda package: self.view(npm_released, package))
        self.newest = functools.cache(lambda package, major: self.view(lambda name: npm_newest(name, major), package))

    def view(self, lookup, package: str):
        previous = os.environ.get("npm_config_cache")
        os.environ["npm_config_cache"] = self.folder.name
        try:
            return lookup(package)
        finally:
            if previous is None:
                os.environ.pop("npm_config_cache", None)
            else:
                os.environ["npm_config_cache"] = previous
