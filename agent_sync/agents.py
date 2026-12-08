"""Mirror a skill package's agents/*.md into each enabled agent.

- Claude Code: ~/.claude/agents/<name>.md with the configured Claude model.
- Codex: ~/.codex/agents/<name>.toml (name, description, model, model_reasoning_effort, developer_instructions).
- Cursor: a local plugin, ~/.cursor/plugins/local/<package>-agents/. Cursor reads custom agents from a project's
  .cursor/agents and from plugins, not from ~/.cursor/agents, so a small agents-only plugin makes them global.
- Gemini CLI: ~/.gemini/agents/<name>.md. Antigravity: ~/.gemini/config/agents/<name>.md.
- GitHub Copilot CLI: ~/.copilot/agents/<name>.agent.md.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from . import backups, pending, system, writes
from .config import AgentModels
from .registry import DEFAULT_AGENTS, TOOLS, grouped_paths, inside
from .tomledit import basic_string


def description(front: str) -> tuple[str, str]:
    """Return the description as text for TOML and as written for YAML."""
    found = re.search(r"^description:[ \t]*(.*)$", front, re.M)
    if not found:
        return "", ""
    head = found.group(1).strip()
    if not re.fullmatch(r"[>|](?:[1-9][+-]?|[+-][1-9]?)?(?:[ \t]+#.*)?", head):
        return head, head
    block = []
    for line in front[found.end():].split("\n")[1:]:
        if line.strip() and not line[:1].isspace():
            break
        block.append(line)
    text = "\n".join(line.strip() for line in block)
    text = (text if head[0] == "|" else re.sub(r"[ \t]*\n(?!\n)[ \t]*", " ", text)).strip()
    return text, "\n".join([head, *block])


@dataclass
class Agent:
    name: str
    description: str
    description_yaml: str   # the description as written after `description:` in front matter
    front: list[str]        # front-matter lines without `model:`
    pins_model: bool
    body: str

    @classmethod
    def parse(cls, text: str) -> Agent:
        m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
        if not m:
            raise ValueError("no YAML front matter")
        front, body = m.group(1), m.group(2)
        name = re.search(r"^name:\s*(.+)$", front, re.M)
        desc, desc_yaml = description(front)
        if not name or not desc:
            raise ValueError("front matter needs name and description")
        value = name.group(1).strip()
        if not value or value in (".", "..") or "/" in value or "\\" in value:
            raise ValueError(f"invalid agent name: {value!r}")
        lines = [l for l in front.splitlines() if not l.startswith("model:")]
        return cls(value, desc, desc_yaml, lines,
                   re.search(r"^model:", front, re.M) is not None, body.rstrip() + "\n")

    def markdown(self, model: str) -> str:
        front = self.front + ([f"model: {model}"] if self.pins_model else [])
        return "---\n" + "\n".join(front) + "\n---\n" + self.body

    def codex_toml(self, model: str, effort: str) -> str:
        return (f"name = {basic_string(self.name)}\ndescription = {basic_string(self.description)}\n"
                f"model = {basic_string(model)}\nmodel_reasoning_effort = {basic_string(effort)}\n"
                f"developer_instructions = {basic_string(self.body.strip())}\n")


def write_if_changed(path: Path, text: str, dry: bool = False) -> bool:
    if dry:
        return not path.exists() or path.read_text(encoding="utf-8-sig") != text
    return writes.update_text(path, lambda _: text)


def grok_markdown(agent: Agent, models: AgentModels) -> str:
    front = agent.front + ([f"model: {models.grok}"] if models.grok else [])
    return "---\n" + "\n".join(front) + "\n---\n" + agent.body


def plain_markdown(agent: Agent, model: str) -> str:
    """Name, description and the configured model: the other fields name Claude Code's tools."""
    front = [f"name: {agent.name}", f"description: {agent.description_yaml}"]
    if model:
        front.append(f"model: {model}")
    return "---\n" + "\n".join(front) + "\n---\n" + agent.body


def antigravity_markdown(agent: Agent, models: AgentModels) -> str:
    return (f"---\nname: {agent.name}\ndescription: {agent.description_yaml}\nsubagent: true\nmainAgent: false\n"
            "tools: [read_file, edit_file, write_file, run_command, manage_task, search_web]\n---\n" + agent.body)


FORMATS = {
    "claude-md": (".md", lambda a, models: a.markdown(models.claude)),
    "codex-toml": (".toml", lambda a, models: a.codex_toml(models.codex, models.codex_effort)),
    "cursor-plugin": (".md", lambda a, models: a.markdown(models.cursor)),
    "grok-md": (".md", grok_markdown),
    "gemini-md": (".md", lambda a, models: plain_markdown(a, models.gemini)),
    "antigravity-md": (".md", antigravity_markdown),
    "copilot-md": (".agent.md", lambda a, models: plain_markdown(a, models.copilot)),
}


def ownership(content: bytes, package: str) -> tuple[bytes, bytes] | None:
    opening = b"---\n" if content.startswith(b"---\n") else b""
    marker, _, rest = content[len(opening):].partition(b"\n")
    prefix = f"# agent-sync: {package} ".encode()
    digest = marker.removeprefix(prefix)
    if marker.startswith(prefix) and re.fullmatch(rb"[0-9a-f]{64}", digest):
        return digest, opening + rest
    return None


def mirror_agent(path: Path, text: str, package: str, key: str, dry: bool, changes: list[str]) -> None:
    content = text.encode()
    digest = sha256(content).hexdigest()
    marker = f"# agent-sync: {package} {digest}\n"
    marked = ("---\n" + marker + text[4:] if text.startswith("---\n") else marker + text).encode()
    if system.is_link(path) or (path.exists() and not path.is_file()):
        changes.append(f"WARN  {path} is not an agent owned by {package}; left alone")
        return

    approval = None

    def plan(before: bytes | None) -> bytes | None:
        nonlocal approval
        approval = None
        if before is not None and before != marked:
            record = ownership(before, package)
            if record is None:
                if before == content:           # written before agent-sync marked its agents: adopt it as is
                    return marked
                approval = f"{key}@unmarked-{sha256(before).hexdigest()[:12]}-{digest[:12]}"   # a later edit asks again
                if pending.keeps(key) or not pending.due(
                        approval, f"replace the agent {path} with the version from {package} (it has no agent-sync "
                                  "mark, so it may be your own)"):
                    return None
                return marked
            old_digest, old_content = record
            actual = sha256(old_content).hexdigest()
            if old_digest != actual.encode():
                approval = f"{key}@{actual[:12]}-{digest[:12]}"
                if pending.keeps(key) or not pending.due(
                        approval, f"replace the edited agent {path} with the version from {package}"):
                    return None
        return marked

    if dry:
        before = writes.read_bytes(path)
        if (after := plan(before)) is not None and after != before:
            changes.append(f"would update {path}")
    elif writes.update(path, plan, follow_symlinks=False):
        if approval is not None:
            pending.removed(approval)
        changes.append(f"updated {path}")


def package_file(checkout: Path, path: Path) -> bool:
    """A real file of the package's checkout: not a link, and not resolving to a place outside it."""
    return not system.is_link(path) and path.is_file() and inside(checkout, path)


def mirror(package_dir: Path, package: str, home: Path, models: AgentModels, version: str = "0",
           dry: bool = False, notes: dict[str, str] | None = None, *, enabled=DEFAULT_AGENTS) -> list[str]:
    """Write every agent of `package_dir/agents` for the enabled tools. Returns one line per changed file.
    `notes` adds your own text to the end of an agent's prompt, by agent name.
    With dry=True nothing is written and the lines say "would ..."."""
    changes: list[str] = []
    verb = "would update" if dry else "updated"
    agents = []
    for f in sorted((package_dir / "agents").glob("*.md")):
        if package_file(package_dir, f):
            agents.append(Agent.parse(f.read_text(encoding="utf-8-sig")))
        else:
            changes.append(f"WARN  {f.name} in {package} is a link or leaves the package; skipped")
    slug = package.split("/")[-1]
    targets = grouped_paths({tool.id: home / tool.agents_dir.format(pkg=slug)
                             for tool in TOOLS.values() if tool.id in enabled and tool.agents_dir})
    for a in agents:
        if (notes or {}).get(a.name):
            a.body = a.body.rstrip() + "\n\n" + notes[a.name].strip() + "\n"
        for folder, readers in targets.items():
            fmt = TOOLS[readers[0]].agent_format
            if fmt == "gemini-md" and not re.fullmatch(r"[a-z0-9_-]+", a.name):
                changes.append(f"WARN  {a.name!r} is not a valid Gemini CLI agent name; skipped")
                continue
            suffix, render = FORMATS[fmt]
            path = folder / (a.name + suffix)
            key = f"agent:{folder.relative_to(home).as_posix()}:{a.name}"
            mirror_agent(path, render(a, models), package, key, dry, changes)
    for folder, readers in targets.items():
        if not agents or TOOLS[readers[0]].agent_format != "cursor-plugin":
            continue
        plugin = folder.parent
        manifest = {"name": f"{slug}-agents", "displayName": f"{package} agents", "version": version,
                    "description": f"The agents of {package}, mirrored by agent-sync (skills come from the skills "
                                   "folder; this plugin only adds agents).", "agents": "./agents/"}
        if write_if_changed(plugin / ".cursor-plugin/plugin.json", json.dumps(manifest, indent=2) + "\n", dry):
            changes.append(f"{verb} {plugin}/.cursor-plugin/plugin.json")
        names = {f"{a.name}.md" for a in agents}
        for old in folder.glob("*.md"):
            if old.name in names:
                continue
            if system.is_link(old) or not old.is_file() or ownership(old.read_bytes(), package) is None:
                changes.append(f"WARN  {old} is not an agent owned by {package}; left alone")
                continue
            key = f"agent:{folder.relative_to(home).as_posix()}:{old.stem}"
            what = f"Cursor agent {old} (no longer in {package})"
            if pending.due(key, what) and not dry:
                backups.save(old)
                old.unlink()
                pending.removed(key)
                changes.append(f"removed {what}")
    return changes
