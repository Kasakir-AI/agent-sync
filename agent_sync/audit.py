"""Rules for what a skill may do without asking. The catalog review (scripts/build_catalog.py) applies them through
`risky`.
"""
from __future__ import annotations

import re

RULES = {
    "broad-shell": "pre-approves broad shell commands in allowed-tools",
    "runs-on-load": "runs a command when the skill loads (!`...`)",
    "unpinned-latest": "runs a tool at its unpinned newest version (npx ...@latest)",
    "skips-prompt": "skips a tool's own prompt with --yes",
    "runtime-fetch": "fetches more skill instructions at runtime",
}


def compiled(table: dict[str, tuple[tuple[str, str], ...]]) -> dict[str, tuple[tuple[re.Pattern, str], ...]]:
    return {rule: tuple((re.compile(pattern), detail) for pattern, detail in rows) for rule, rows in table.items()}


RUNNER = r"(?:npx|bunx|pnpm dlx|uvx)(?:\s+(?:-y|--yes|-p|--package)\b)*\s+"
PATTERNS = compiled({   # rule -> (pattern, detail) pairs searched in every text file of a skill; detail shows groups
    "unpinned-latest": (   # scaffolders that start a new project (create-*, `new`, `init`) are left out
        (rf"\b{RUNNER}(?!create-)(?P<package>[\w@/.-]+@latest)\b(?!\s+(?:new|init)\b)", "{package}"),
        (r'"(?:npx|bunx|uvx)"\s*,\s*"args"\s*:\s*\[[^\]]*?"(?P<package>[^"\]]*@latest)"', "{package}"),   # MCP JSON
    ),
    "skips-prompt": (
        (r"(?m)^.*\b(?P<tool>npx|bunx|pnpm|npm|yarn|uvx|skills|remotion)\b.*\s--yes\b", "{tool} ... --yes"),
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


def scan_text(text: str, head: str | None = None) -> list[tuple[str, int, str]]:
    """(rule, line, detail) for each finding in one file, one per rule and line. `head` is a SKILL.md's front matter,
    and None for any other file: allowed-tools and !`command` lines only take effect in a SKILL.md."""
    found = []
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
