"""Check the Markdown documents against the code: every `agent-sync` command and flag they show exists, every
setting they name is one agent-sync reads, every link into the repository leads to a file, and the README's status
line is the current version.

  python scripts/check_docs.py        prints each problem; exits 1 when there is one

CHANGELOG.md is a record of past releases and is not checked.
"""
from __future__ import annotations

import argparse
import dataclasses
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent_sync import __version__, cli, config  # noqa: E402

REPO_URL = "https://github.com/Kasakir-AI/agent-sync/blob/main/"
SKIPPED = {"CHANGELOG.md", "THIRD_PARTY_LICENSES.md"}
# snake_case names in backticks that are not settings: files, functions and other programs' keys
NOT_SETTINGS = {"skill_catalog", "pending_removals", "last_run", "node_repl"}
RETIRED = {"plugin_skills"}       # read only to warn that it is no longer used


def commands() -> dict[tuple[str, ...], set[str]]:
    """Each command path (("skill", "install")) and the flags it takes, read from the real parser."""
    found: dict[tuple[str, ...], set[str]] = {(): {"--version", "--help"}}
    parse = argparse.ArgumentParser.parse_args

    def grab(parser, *args, **kwargs):
        raise LookupError(parser)

    argparse.ArgumentParser.parse_args = grab
    try:
        cli.main([])
    except LookupError as caught:
        top = caught.args[0]
    finally:
        argparse.ArgumentParser.parse_args = parse

    def walk(parser: argparse.ArgumentParser, path: tuple[str, ...]) -> None:
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for name, sub in action.choices.items():
                    found[(*path, name)] = {o for a in sub._actions for o in a.option_strings} | {"--help"}
                    walk(sub, (*path, name))

    walk(top, ())
    return found


def settings() -> set[str]:
    top = {field.name for field in dataclasses.fields(config.Config)} - {"home"} - RETIRED
    return top | {field.name for field in dataclasses.fields(config.AgentModels)}     # [agent_models] keys


def documents() -> list[Path]:
    listed = subprocess.run(["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True, encoding="utf-8",
                            check=True).stdout.split()
    return [ROOT / name for name in listed if Path(name).name not in SKIPPED]


def check_command(words: list[str], known: dict[tuple[str, ...], set[str]]) -> str | None:
    """What is wrong with `agent-sync <words>`, or None."""
    path: tuple[str, ...] = ()
    for word in words:
        if word.startswith("-") or (*path, word) not in known:
            break
        path = (*path, word)
    if not path and words and not words[0].startswith("-"):
        return f"no command {words[0]!r}"
    for word in words:
        flag = word.split("=", 1)[0]
        if flag.startswith("--") and flag not in known[path]:
            return f"`agent-sync {' '.join(path)}` has no {flag}"
    return None


def anchors(doc: Path) -> set[str]:
    """The #fragments GitHub gives the headings of `doc`."""
    headings = re.findall(r"^#+ (.+)$", doc.read_text(encoding="utf-8-sig"), re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-") for heading in headings}


def problems() -> list[str]:
    known, keys, found = commands(), settings(), []
    for doc in documents():
        text = doc.read_text(encoding="utf-8-sig")
        name = doc.relative_to(ROOT).as_posix() if doc.is_relative_to(ROOT) else doc.name
        code = re.findall(r"```[^\n]*\n(.*?)```", text, re.DOTALL) + re.findall(r"`([^`\n]+)`", text)
        for snippet in code:
            for line in snippet.splitlines():
                for match in re.finditer(r"(?<![\w/.-])agent-sync((?: +[\w=./:@*-]+)*)", line.split("#", 1)[0]):
                    words = [w for w in match.group(1).split() if not w.startswith(("<", "["))]
                    if problem := check_command(words, known):
                        found.append(f"{name}: {problem} (in `{match.group(0).strip()}`)")
        for word in set(re.findall(r"`([a-z]+(?:_[a-z]+)+)`", text)) - keys - NOT_SETTINGS:
            found.append(f"{name}: `{word}` is not a setting agent-sync reads")
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if target.startswith(REPO_URL):
                path = ROOT / target[len(REPO_URL):].split("#", 1)[0]
            elif target.startswith("#"):
                if target[1:] not in anchors(doc):
                    found.append(f"{name}: the link {target} leads to no heading")
                continue
            elif not re.match(r"[a-z]+:", target):
                path = doc.parent / target.split("#", 1)[0]
            else:
                continue
            if not path.exists():
                found.append(f"{name}: the link {target} leads to no file")
            elif "#" in target and path.suffix == ".md" and target.split("#", 1)[1] not in anchors(path):
                found.append(f"{name}: the link {target} leads to no heading")
    status = re.search(r"Status: (\d+\.\d+\.\d+)", (ROOT / "README.md").read_text(encoding="utf-8-sig"))
    if not status or status.group(1) != __version__:
        found.append(f"README.md: the status line is not {__version__}")
    example = tomllib.loads((ROOT / "config.example.toml").read_text(encoding="utf-8-sig"))
    commented = set(re.findall(r"^#?\s*\[*([a-z_]+)\]*\s*=?", (ROOT / "config.example.toml").read_text(
        encoding="utf-8-sig"), re.MULTILINE))
    found += [f"config.example.toml: `{key}` is not a setting" for key in set(example) - keys]
    top = {field.name for field in dataclasses.fields(config.Config)} - {"home"} - RETIRED
    found += [f"config.example.toml: no `{key}`" for key in sorted(top - set(example) - commented)]
    return found


if __name__ == "__main__":
    for problem in (listed := problems()):
        print(problem)
    sys.exit(1 if listed else 0)
