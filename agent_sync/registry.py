"""The commands and user settings paths for supported agents."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from . import system


def powershell(script: str) -> tuple[str, ...]:
    """A PowerShell one-liner as a vendor's Windows install page gives it, whatever the account's script policy."""
    return ("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script)


@dataclass(frozen=True)
class Tool:
    id: str
    name: str
    command: str
    skills_agents: tuple[str, ...]
    skills_dir: str
    mcp: str | None
    mcp_format: str
    instructions: str | None
    roles: str | None
    agents_dir: str | None
    agent_format: str
    first_run: str | None
    detect: tuple[str, ...]
    brew: tuple[str, str] | None
    installer: tuple[str, ...]
    updater: tuple[str, ...]
    windows_installer: tuple[str, ...] = ()     # the vendor's own Windows installer; empty: `installer` is the same

    @property
    def install_command(self) -> tuple[str, ...]:
        """The official installer for this system."""
        return self.windows_installer or self.installer if system.WINDOWS else self.installer

    @property
    def agent_glob(self) -> str | None:
        if self.agents_dir is None:
            return None
        suffix = "toml" if self.agent_format == "codex-toml" else "md"
        return f"{self.agents_dir.format(pkg='*')}/*.{suffix}"


TOOLS: dict[str, Tool] = {
    "claude": Tool(
        id="claude", name="Claude Code", command="claude", skills_agents=("claude-code",),
        skills_dir=".claude/skills", mcp=".claude.json", mcp_format="claude-json",
        instructions=".claude/CLAUDE.md", roles=".claude/rules/pstack-models.md",
        agents_dir=".claude/agents", agent_format="claude-md", first_run=".claude.json",
        detect=(".claude",), brew=("cask", "claude-code"),
        installer=("/bin/bash", "-c", "curl -fsSL https://claude.ai/install.sh | bash"),
        updater=("claude", "update"),
        windows_installer=powershell("irm https://claude.ai/install.ps1 | iex"),
    ),
    "codex": Tool(
        id="codex", name="Codex", command="codex", skills_agents=("codex",),
        skills_dir=".agents/skills", mcp=".codex/config.toml", mcp_format="codex-toml",
        instructions=".codex/AGENTS.md", roles=".agents/pstack-models.md",
        agents_dir=".codex/agents", agent_format="codex-toml", first_run=".codex",
        detect=(".codex",), brew=("cask", "codex"),
        installer=("/bin/sh", "-c", "curl -fsSL https://chatgpt.com/codex/install.sh | sh"),
        updater=("codex", "update"),
        windows_installer=powershell("irm https://chatgpt.com/codex/install.ps1 | iex"),
    ),
    "cursor": Tool(
        id="cursor", name="Cursor", command="cursor-agent", skills_agents=("cursor",),
        skills_dir=".agents/skills", mcp=".cursor/mcp.json", mcp_format="cursor-json",
        instructions=".cursor/rules/agent-sync-instructions.mdc", roles=".cursor/rules/pstack-models.mdc",
        agents_dir=".cursor/plugins/local/{pkg}-agents/agents", agent_format="cursor-plugin",
        first_run=".cursor/cli-config.json", detect=(".cursor",), brew=("cask", "cursor-cli"),
        installer=("/bin/bash", "-c", "curl -fsS https://cursor.com/install | bash"),
        updater=("cursor-agent", "update"),
        windows_installer=powershell("irm 'https://cursor.com/install?win32=true' | iex"),
    ),
    "grok": Tool(
        id="grok", name="Grok Build", command="grok", skills_agents=("grok",),
        skills_dir=".agents/skills", mcp=".grok/config.toml", mcp_format="grok-toml",
        instructions=".grok/AGENTS.md", roles=".grok/rules/pstack-models.md",
        agents_dir=".grok/agents", agent_format="grok-md", first_run=".grok",
        detect=(".grok",), brew=("cask", "grok-build"),
        installer=("/bin/bash", "-c", "curl -fsSL https://x.ai/cli/install.sh | bash"),
        updater=("grok", "update"),
        windows_installer=powershell("irm https://x.ai/cli/install.ps1 | iex"),
    ),
    "gemini": Tool(
        id="gemini", name="Gemini CLI", command="gemini", skills_agents=("gemini-cli",),
        skills_dir=".agents/skills", mcp=".gemini/settings.json", mcp_format="gemini-json",
        instructions=".gemini/GEMINI.md", roles=".agents/pstack-models.md",
        agents_dir=".gemini/agents", agent_format="gemini-md", first_run=".gemini/settings.json",
        detect=(".gemini/settings.json",), brew=("formula", "gemini-cli"),
        installer=("npm", "install", "-g", "@google/gemini-cli"),
        updater=("npm", "install", "-g", "@google/gemini-cli@latest"),
    ),
    "antigravity": Tool(
        id="antigravity", name="Antigravity", command="agy", skills_agents=("antigravity",),
        skills_dir=".gemini/config/skills", mcp=".gemini/config/mcp_config.json", mcp_format="antigravity-json",
        instructions=".gemini/GEMINI.md", roles=".agents/pstack-models.md",
        agents_dir=".gemini/config/agents", agent_format="antigravity-md", first_run=".gemini/antigravity-cli",
        detect=(".gemini/antigravity", ".gemini/antigravity-cli",
                "/Applications/Antigravity.app", "AppData/Local/Programs/antigravity"),    # the app: macOS, Windows
        brew=None, installer=("/bin/bash", "-c", "curl -fsSL https://antigravity.google/cli/install.sh | bash"),
        updater=("agy", "update"),
        windows_installer=powershell("irm https://antigravity.google/cli/install.ps1 | iex"),
    ),
    "copilot": Tool(
        id="copilot", name="GitHub Copilot CLI", command="copilot", skills_agents=("github-copilot",),
        skills_dir=".agents/skills", mcp=".copilot/mcp-config.json", mcp_format="copilot-json",
        instructions=".copilot/copilot-instructions.md", roles=".agents/pstack-models.md",
        agents_dir=".copilot/agents", agent_format="copilot-md", first_run=".copilot/config.json",
        detect=(".copilot",), brew=("cask", "copilot-cli"),
        installer=("/bin/bash", "-c", "curl -fsSL https://gh.io/copilot-install | bash"),
        updater=("copilot", "update"),
        windows_installer=("winget", "install", "--id", "GitHub.Copilot", "--exact", "--source", "winget",
                           "--accept-package-agreements", "--accept-source-agreements"),
    ),
}
DEFAULT_AGENTS = ("claude", "codex", "cursor")


def paths(home: Path, agents: Iterable[str], field: str) -> dict[str, Path]:
    enabled = set(agents)
    return {tool.id: home / path for tool in TOOLS.values()
            if tool.id in enabled and (path := getattr(tool, field)) is not None}


def grouped_paths(mapping: dict[str, Path]) -> dict[Path, tuple[str, ...]]:
    groups: dict[Path, tuple[str, ...]] = {}
    for tool, path in mapping.items():
        groups[path] = (*groups.get(path, ()), tool)
    return groups


def inside(root: Path, path: Path) -> bool:
    """`path` resolves to a place within `root` (links followed): a path a manifest names can't leave its plugin."""
    try:
        return path.resolve().is_relative_to(root.resolve())
    except (OSError, RuntimeError):
        return False
