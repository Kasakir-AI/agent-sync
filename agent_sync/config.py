"""Settings, read from ~/.config/agent-sync/config.toml (every key is optional)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import registry, system

INSTALL_ITEMS = ("homebrew", "git", "node", *registry.TOOLS)


@dataclass
class AgentModels:
    """The model each tool's copy of a mirrored agent runs on. Codex can only run its own models natively."""
    claude: str = "opus"
    cursor: str = "claude-opus-5-5-high-fast"
    codex: str = "gpt-6.2-sol"
    codex_effort: str = "high"
    grok: str = ""
    gemini: str = ""
    copilot: str = ""


@dataclass
class Config:
    source: str = "claude"                                   # the tool whose setup the others mirror
    agents: list[str] = field(default_factory=lambda: list(registry.DEFAULT_AGENTS))
    skill_packages: list[str] = field(default_factory=lambda: ["backnotprop/pstack"])
    skills_cli: str = "skills"          # https://www.npmjs.com/package/skills; "skills": its newest settled release
    remove_dropped_skills: bool = True                       # uninstall package skills the package no longer ships
    agent_models: AgentModels = field(default_factory=AgentModels)
    agent_notes: dict[str, str] = field(default_factory=dict)  # agent name -> text added to the end of its prompt
    mirror_roles: bool = True                                # pstack model roles (pstack-models files)
    mirror_mcp: bool = True                                  # user-level MCP servers
    mirror_skills: bool = True                               # your own skills (not from a package) in the source tool
    skip_skills: list[str] = field(default_factory=list)     # skill names never mirrored
    allow_duplicate_skills: list[str] = field(default_factory=list)  # skill names a tool may load more than once
    fix_duplicates: bool | None = None                       # remove identical loose skill copies and MCP entries;
                                                             # unset: upkeep asks once
    keep_installed: list[str] = field(default_factory=list)
    keep_mcp_versions: list[str] = field(default_factory=list)  # MCP servers whose pinned package version stays
    mcp_major_updates: bool = False                          # let a pinned MCP package move to a new major version
    mirror_instructions: bool = False                        # global instructions across enabled tools
    mirror_memory: bool | None = None
    private_memory: list[str] = field(default_factory=list)   # memory notes kept in Claude Code
    share_memory: list[str] = field(default_factory=list)     # sensitive notes allowed to be shared
    status_line: bool = True                                 # one status line in every CLI that supports it
    warn_models: list[str] = field(default_factory=list)     # warn when a model name containing one of these appears
    update_clis: bool | list[str] = True                     # true, false, or a list like ["claude", "codex"]
    update_global_tools: bool | list[str] = False
    global_major_updates: bool = False                       # install a new major version of a tool without asking
    update_plugins: bool = True                              # plugins and extensions for enabled agents
    update_mcp_programs: bool = True                          # executables used by enabled agents' MCP servers
    program_updates: dict[str, list[str]] = field(default_factory=dict)  # MCP program -> its own update command
    cli_commands: dict[str, list[str]] = field(default_factory=dict)   # your own update command per CLI
    install_commands: dict[str, list[str]] = field(default_factory=dict)  # your own install command for setup
    extra_steps: list[dict] = field(default_factory=list)    # [{name = "...", command = ["..."]}] run at the end
    launcher: bool = False                                   # keep "Agent Upkeep" on the Desktop (macOS, Windows)
    update_self: bool = True                                 # update agent-sync itself (Homebrew, pipx, git)
    notify: bool = True
    log_days: int = 7
    backup_days: int = 30
    backup_max_mb: int = 500
    home: Path = field(default_factory=Path.home)

    def wants_cli(self, tool: str) -> bool:
        return tool in self.agents and (
            self.update_clis if isinstance(self.update_clis, bool) else tool in self.update_clis)

    @property
    def macos(self) -> bool:
        return system.MACOS

    @property
    def log_file(self) -> Path:
        if self.macos:
            return self.home / "Library/Logs/agent-sync.log"
        return self.state_dir / "agent-sync.log"

    @property
    def state_dir(self) -> Path:
        xdg = os.environ.get("XDG_STATE_HOME") if self.home == Path.home() else None
        if xdg and Path(xdg).is_absolute():
            return Path(xdg) / "agent-sync"
        return self.home / ".local/state/agent-sync"


KEYS = ("source", "agents", "skill_packages", "skills_cli", "remove_dropped_skills", "agent_notes", "mirror_roles",
        "mirror_mcp",
        "mcp_major_updates", "program_updates", "mirror_skills", "skip_skills",
        "allow_duplicate_skills", "fix_duplicates",
        "mirror_instructions", "mirror_memory", "private_memory", "share_memory", "warn_models", "keep_mcp_versions",
        "status_line", "keep_installed",
        "update_clis", "update_global_tools", "global_major_updates", "update_plugins", "update_mcp_programs",
        "cli_commands",
        "install_commands", "extra_steps", "launcher", "update_self", "notify", "log_days", "backup_days",
        "backup_max_mb")


def config_path(home: Path) -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME") if home == Path.home() else None
    return (Path(xdg) if xdg else home / ".config") / "agent-sync/config.toml"


def load(path: Path | None = None, home: Path | None = None) -> Config:
    home = home or Path.home()
    path = path or config_path(home)
    return parse(path.read_text(encoding="utf-8-sig") if path.exists() else "", path, home)


def save_setting(home: Path, key: str, value) -> None:
    """Write one top-level setting into the config file, keeping everything else in it."""
    from . import tomledit, writes

    writes.update_text(config_path(home), lambda text: tomledit.set_value(text, None, key, value))


def parse(text: str, path: Path, home: Path) -> Config:
    """The settings in `text` (the contents of `path`). Raises ValueError (tomllib's errors are ValueErrors too)."""
    cfg = Config(home=home)
    data = tomllib.loads(text)
    unknown = set(data) - set(KEYS) - {"agent_models"}
    if unknown:
        raise ValueError(f"unknown setting(s) in {path}: {', '.join(sorted(unknown))}")
    for key in KEYS:
        if key in data:
            setattr(cfg, key, data[key])
    if not isinstance(cfg.agents, list) or any(
            not isinstance(agent, str) or agent not in registry.TOOLS for agent in cfg.agents):
        raise ValueError(f"agents must be a list of agent ids: {', '.join(registry.TOOLS)}")
    cfg.agents = [agent for agent in registry.TOOLS if agent in cfg.agents]
    if not isinstance(cfg.source, str) or cfg.source not in registry.TOOLS:
        raise ValueError(f"source must be one of {', '.join(registry.TOOLS)}, not {cfg.source!r}")
    if cfg.source not in cfg.agents:
        raise ValueError(f"source {cfg.source!r} must be enabled in agents")
    if not isinstance(cfg.notify, bool):
        raise ValueError("notify must be true or false")
    for key in ("mirror_memory", "fix_duplicates"):
        if getattr(cfg, key) is not None and not isinstance(getattr(cfg, key), bool):
            raise ValueError(f"{key} must be true or false")
    for key in ("log_days", "backup_days", "backup_max_mb"):
        value = getattr(cfg, key)
        if type(value) is not int or value < 0:
            raise ValueError(f"{key} must be a nonnegative whole number")
    if not isinstance(cfg.status_line, bool):
        raise ValueError("status_line must be true or false")
    if not isinstance(cfg.keep_installed, list) or any(not isinstance(key, str) for key in cfg.keep_installed):
        raise ValueError("keep_installed must be a list of removal keys or names")
    for key in ("private_memory", "share_memory"):
        names = getattr(cfg, key)
        if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
            raise ValueError(f"{key} must be a list of memory note names")
    for key in ("mcp_major_updates", "global_major_updates"):
        if not isinstance(getattr(cfg, key), bool):
            raise ValueError(f"{key} must be true or false")
    for section, allowed in (("cli_commands", (*registry.TOOLS, "plannotator")), ("install_commands", INSTALL_ITEMS),
                             ("program_updates", None), ("agent_notes", None)):
        entries = table(getattr(cfg, section), section, allowed)
        valid = (lambda value: isinstance(value, str)) if section == "agent_notes" else command
        if not all(valid(value) for value in entries.values()):
            expected = "text" if section == "agent_notes" else 'a command like ["program", "arg"]'
            raise ValueError(f"{section} values must be {expected}")
    if not isinstance(cfg.extra_steps, list):
        raise ValueError("extra_steps must be an array of tables")
    for index, step in enumerate(cfg.extra_steps, 1):
        label = f"extra_steps entry {index}"
        table(step, label, ("name", "command", "timeout"))
        if not command(step.get("command")):
            raise ValueError(f'{label} needs command = ["program", "arg", ...]')
        if "name" in step and not isinstance(step["name"], str):
            raise ValueError(f"{label} name must be text")
        if "timeout" in step and (type(step["timeout"]) is not int or step["timeout"] < 0):
            raise ValueError(f"{label} timeout must be a nonnegative whole number")
    for key, value in table(data.get("agent_models", {}), "agent_models", vars(cfg.agent_models)).items():
        if not isinstance(value, str):
            raise ValueError(f"agent_models.{key} must be text")
        setattr(cfg.agent_models, key, value)
    return cfg


def table(value, label: str, allowed=None) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be a table")
    if allowed is not None and (unknown := value.keys() - allowed):
        raise ValueError(f"unknown {label} key(s): {', '.join(sorted(unknown))}")
    return value


def command(value) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(arg, str) for arg in value)
