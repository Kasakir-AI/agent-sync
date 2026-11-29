"""Check the skills and MCP servers your agents load for credentials, unread scripts and reaches outside a skill.

RULES names each check. The scan functions read text, folders and server settings and return findings. A finding
names the kind of credential it found, never its value. The catalog review (scripts/build_catalog.py) applies the
same rules through `risky`.
"""
from __future__ import annotations

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from . import system
from .catalog import SKIP
from .mcp import credential_arg, credential_url
from .privacy import ASSIGNMENT, secret_rows, secret_values
from .review import shown

RULES = {
    "credential": "a credential written out in full, not a reference such as ${TOKEN}",
    "pipe-to-shell": "runs a downloaded script without saving it first (curl ... | sh)",
    "outside-path": "reaches outside the skill: a link out of its folder, or keys and credentials in your home folder",
    "broad-shell": "pre-approves broad shell commands in allowed-tools",
    "runs-on-load": "runs a command when the skill loads (!`...`)",
    "unpinned-latest": "runs a tool at its unpinned newest version (npx ...@latest)",
    "skips-prompt": "skips a tool's own prompt with --yes",
    "runtime-fetch": "fetches more skill instructions at runtime",
}


@dataclass(frozen=True)
class Finding:
    rule: str            # a key of RULES
    target: str          # what an agent loads: "skill pdf (Claude Code, Codex)", "MCP server github (~/.claude.json)"
    path: str            # the file, with the home folder as ~
    line: int | None
    detail: str          # what matched, in words; never a credential's value


def compiled(table: dict[str, tuple[tuple[str, str], ...]]) -> dict[str, tuple[tuple[re.Pattern, str], ...]]:
    return {rule: tuple((re.compile(pattern), detail) for pattern, detail in rows) for rule, rows in table.items()}


GET = r"(?P<get>curl|wget)\b"
SHELL = r"(?P<shell>sh|bash|zsh)\b"
WEB = r"(?P<get>iwr|irm|Invoke-WebRequest|Invoke-RestMethod|curl|wget|New-Object\s+(?:System\.)?Net\.WebClient)\b"
# Not /root: in a skill that is nearly always inside a container, such as a Dockerfile's secret mount at /root/.npmrc
HOME_DIR = r"(?:~|\$HOME|\$\{HOME\}|%USERPROFILE%|\$env:USERPROFILE|/Users/[^/\s]+|/home/[^/\s]+)[/\\]"
SECRET_PLACES = (r"\.ssh|\.aws|\.gnupg|\.netrc|\.git-credentials|\.npmrc|\.pypirc|\.docker/config\.json|\.kube/config"
                 r"|\.config/(?:gh|gcloud)|\.azure|Library/Keychains")
RUNNER = r"(?:npx|bunx|pnpm dlx|uvx)(?:\s+(?:-y|--yes|-p|--package)\b)*\s+"
PINNED = r"[\"']?(?:@[\w.-]+/)?[\w.-]+@\d+\.\d+\.\d+"
PATTERNS = compiled({   # rule -> (pattern, detail) pairs searched in every text file of a skill; groups fill the detail
    "pipe-to-shell": (
        (rf"\b{GET}[^\n|]*\|\s*(?:sudo\s+(?:-\S+\s+)*)?{SHELL}", "{get} output run by {shell}"),
        (rf"\b{SHELL}\s+(?:-c\s+[\"']?\$\(|<\()\s*{GET}", "{get} output run by {shell}"),
        (rf"(?i)\b{WEB}[^\n|]*\|\s*(?P<shell>iex|Invoke-Expression)\b", "{get} output run by {shell}"),
        (rf"(?i)\b(?P<shell>iex|Invoke-Expression)\s*\(+\s*{WEB}", "{get} output run by {shell}"),
    ),
    "outside-path": (
        (rf"{HOME_DIR}(?P<place>{SECRET_PLACES})\b(?![/\\][\w.-]*\.pub\b)", "names ~/{place}"),   # not a .pub
        (r"(?<![\w.-])(?P<place>id_(?:rsa|dsa|ecdsa|ed25519))\b(?!\.pub)", "names {place}"),
        (r"(?P<place>/etc/(?:shadow|gshadow|sudoers|master\.passwd))\b", "names {place}"),
        (r"\bsecurity\s+(?P<place>dump-keychain|find-generic-password|find-internet-password)\b",
         "reads the keychain (security {place})"),
    ),
    "unpinned-latest": (   # scaffolders that start a new project (create-*, `new`, `init`) are left out
        (rf"\b{RUNNER}(?!create-)(?P<package>[\w@/.-]+@latest)\b(?!\s+(?:new|init)\b)", "{package}"),
        (r'"(?:npx|bunx|uvx)"\s*,\s*"args"\s*:\s*\[[^\]]*?"(?P<package>[^"\]]*@latest)"', "{package}"),   # MCP JSON
    ),
    "skips-prompt": (   # npx --yes before an exact version only accepts downloading that version
        (rf"(?m)^.*\b(?P<tool>npx|bunx|pnpm|npm|yarn|uvx|skills|remotion)\b.*\s--yes\b(?!\s+{PINNED})",
         "{tool} ... --yes"),
    ),
    "runtime-fetch": (
        (r"(?i)\.well-known/skills|fetch[^\n]{0,40}skill[^\n]{0,40}https?://", "fetches skill instructions"),
    ),
})
SKILL_MD = compiled({   # only in a SKILL.md: `!` and a one-line backquoted command, at a line start or after a space
    "runs-on-load": ((r"(?m)(?:^|(?<=\s))!`[^`\n]+`", "a !`command` line"),),
})
ALLOWED_TOOLS = re.compile(r"(?m)^allowed-tools:(.*(?:\n[ \t-].*)*)")
BROAD_SHELL = re.compile(r"Bash\((?:\*|npx|npm|curl|sh|bash|python|node|uvx|pip)[:)*][^)\s]*\)?")
ENV_FORM = re.compile(r"\{env:([A-Za-z_]\w*)\}")      # opencode's reference, rewritten as privacy.py skips it: ${VAR}
# A `token = ...` assignment in a skill counts only when the value looks like a token: 16+ characters with a letter
# and a digit, no code punctuation, not an ENV_NAME and no example word. Code such as `token = req.body[...]` or
# `secret: env.SECRET_KEY`, and examples such as `password: 'secretPassword123'`, are not credentials.
TOKEN = re.compile(r"(?![A-Z][A-Z0-9_]*$)(?=\D*\d)(?=[^A-Za-z]*[A-Za-z])"
                   r"(?!(?i:.*(?:password|secret|example|sample|test|your|dummy|fake|placeholder|changeme|demo)))"
                   r"[^\s()\[\]{}<>$.,;:\"'`]{16,}")
FRONT_MATTER = re.compile(r"^---\r?\n(.*?)\r?\n---", re.S)
MAX_BYTES = 1_000_000


def env_references(text: str) -> str:
    return ENV_FORM.sub(r"${\1}", text)


def scan_text(text: str, head: str | None = None) -> list[tuple[str, int, str]]:
    """(rule, line, detail) for each finding in one file, one per rule and line. `head` is a SKILL.md's front matter,
    and None for any other file: allowed-tools and !`command` lines only take effect in a SKILL.md."""
    lines = env_references(text).split("\n")
    rows = secret_rows(lines)
    found = []
    for index, kinds in rows.items():
        tokens = {f"{key.lower()} assignment" for key, value in ASSIGNMENT.findall(lines[index])
                  if TOKEN.fullmatch(value.strip("`.,;)]}"))}
        found += [("credential", index + 1, kind) for kind in kinds
                  if (kind in tokens or not kind.endswith(" assignment"))
                  and (kind != "private key" or kind not in rows.get(index - 1, ()))]   # a key block once, at its start
    for rule, patterns in {**PATTERNS, **(SKILL_MD if head is not None else {})}.items():
        found += [(rule, text.count("\n", 0, match.start()) + 1, detail.format_map(match.groupdict()))
                  for pattern, detail in patterns for match in pattern.finditer(text)]
    if tools := ALLOWED_TOOLS.search(head or ""):
        found += [("broad-shell", head.count("\n", 0, tools.start(1) + match.start()) + 2, match[0])
                  for match in BROAD_SHELL.finditer(tools[1])]
    first = {(rule, line): detail for rule, line, detail in reversed(found)}
    order = list(RULES)
    return sorted(((rule, line, detail) for (rule, line), detail in first.items()),
                  key=lambda row: (row[1], order.index(row[0])))


def risky(fields: dict[str, str]) -> list[str]:
    """The catalog review of a SKILL.md (`_text`, with its front matter in `_head`): the explanation of each rule
    that fires, in RULES order."""
    fired = {rule for rule, _, _ in scan_text(fields.get("_text", ""), fields.get("_head", ""))}
    return [explanation for rule, explanation in RULES.items() if rule in fired]


def files(root: Path) -> Iterator[tuple[Path, Path | None]]:
    """Each file in `root`, and each link with the place it leads to. Links are never followed, and folders named
    in the catalog's SKIP (node_modules, .git and the like) are left out."""
    todo = [root]
    while todo:
        try:
            entries = sorted(os.scandir(todo.pop()), key=lambda entry: entry.name)
        except OSError:
            continue
        for entry in entries:
            if system.is_link(entry):
                yield Path(entry.path), Path(os.path.realpath(entry.path))
            elif entry.is_dir():
                if entry.name not in SKIP:
                    todo.append(Path(entry.path))
            elif entry.is_file():
                yield Path(entry.path), None


def scan_skill(folder: Path, target: str, home: Path, problems: list[str]) -> list[Finding]:
    """Every finding in one skill's text files (binary files and those over MAX_BYTES are skipped). The folder itself
    may be a link, as the skills CLI links each agent's copy to ~/.agents/skills: only a link inside it that leads
    out of it is a finding."""
    root = Path(os.path.realpath(folder))
    found = []
    for path, link in files(root):
        where = shown(home, path)
        if link is not None:
            if not link.is_relative_to(root):
                found.append(Finding("outside-path", target, where, None, f"links to {shown(home, link)}"))
            continue
        try:
            if path.stat().st_size > MAX_BYTES:
                continue
            data = path.read_bytes()
        except OSError as error:
            problems.append(f"could not read {where}: {error.strerror or error}")
            continue
        if b"\0" in data[:8192]:
            continue
        text = data.decode("utf-8-sig", errors="replace")
        head = None
        if path == root / "SKILL.md":
            head = match[1] if (match := FRONT_MATTER.match(text)) else ""
        found += [Finding(rule, target, where, line, detail) for rule, line, detail in scan_text(text, head)]
    return found


def scan_server(server: dict, target: str, path: str) -> list[Finding]:
    """Credentials written into one MCP server's settings, and a command line that runs a downloaded script."""
    details = []
    env = server.get("env")
    for var, value in env.items() if isinstance(env, dict) else ():
        value = env_references(str(value))
        details += [f"{kind} in env {var}" for kind in secret_values(value) or secret_values(f"{var}={value}")]
    for key in ("headers", "http_headers"):
        headers = server.get(key)
        for name, value in headers.items() if isinstance(headers, dict) else ():
            value = env_references(str(value))
            kinds = secret_values(value) or (["a credential"] if credential_arg(f"{name}: {value}") else [])
            details += [f"{kind} in header {name}" for kind in kinds]
    args = server.get("args")
    args = [env_references(arg) for arg in args if isinstance(arg, str)] if isinstance(args, list) else []
    for flag, arg in zip(["", *args], args, strict=False):
        kinds = secret_values(arg) or (["a credential"] if credential_arg(arg) else [])
        if not kinds and flag.startswith("--") and "=" not in flag and not arg.startswith("-"):    # --token VALUE
            kinds = secret_values(f"{flag}={arg}")
        details += [f"{kind} in args" for kind in kinds]
    for key in ("url", "httpUrl", "serverUrl"):
        if isinstance(url := server.get(key), str) and credential_url(env_references(url)):
            details.append(f"a credential in {key}")
    found = [Finding("credential", target, path, None, detail) for detail in dict.fromkeys(details)]
    command = " ".join([str(server.get("command") or ""), *args])
    found += [Finding("pipe-to-shell", target, path, None, detail.format_map(match.groupdict()))
              for pattern, detail in PATTERNS["pipe-to-shell"] for match in pattern.finditer(command)]
    return list(dict.fromkeys(found))
