# Configuration

agent-sync reads its settings from `~/.config/agent-sync/config.toml`. Every setting is optional, and a missing
file means every default.

## Change the settings

Run `agent-sync config` (or `agent-sync settings`). It explains each setting, asks what to change, and opens your
global instructions in your editor. Saving keeps your comments, leaves the old file as `config.toml.bak`, and
offers a dry run.

To edit the file yourself, start from [`config.example.toml`](../config.example.toml). After each change, run
`agent-sync run --dry-run`. [Make it yours](customizing.md) has examples.

- An unknown setting, or an unknown key in a fixed table such as `[agent_models]`, is an error.
- Put top-level settings above the first table.
- `log_days`, `backup_days`, and `backup_max_mb` take whole numbers of 0 or more.

## Agents

| Setting | Default | What it does |
| --- | --- | --- |
| `agents` | `["claude", "codex", "cursor"]` | The agents to keep in step. The others are `"grok"`, `"gemini"`, `"antigravity"`, and `"copilot"`. |
| `source` | `"claude"` | The agent the others mirror. It must be in `agents`. |

## Skills

| Setting | Default | What it does |
| --- | --- | --- |
| `skill_packages` | `["backnotprop/pstack"]` | GitHub skill packages (`owner/repo`) to install, with their `agents/` subagents. |
| `skills_cli` | `"skills"` | The `skills` CLI that `npx` runs: its newest release once it is 2 days old (`"skills@latest"` means the same). When npm can't be asked, the release used last. Pin a version, such as `"skills@1.2.3"`, to hold it. |
| `remove_dropped_skills` | `true` | Uninstall skills that a package no longer ships. |
| `mirror_skills` | `true` | Copy your own skills from the source agent to the others. |
| `skip_skills` | `[]` | Your own skills that stay in the source agent only. |
| `allow_duplicate_skills` | `[]` | Skills an agent may load from two places without a warning. Upkeep leaves them in place too. |
| `fix_duplicates` | unset | Remove exact duplicates after a backup: a loose skill folder with the same files as a plugin's skill, a package install or a built-in skill, and a repeated MCP entry identical to the first in one settings file. While unset, a run asks once: Turn on saves `true`, Leave it off saves `false`. With no answer it removes nothing, warns, and asks again next run. `true` or `false` never asks. |

## Subagents and model roles

| Setting | Default | What it does |
| --- | --- | --- |
| `[agent_notes]` | none | Text added to the end of a subagent's prompt in every agent. |
| `mirror_roles` | `true` | Copy pstack's model roles from the source agent's `pstack-models` file to the others. |

`[agent_models]` sets the model each agent's copy of a package subagent runs on.

| Key and default | Used by |
| --- | --- |
| `claude = "opus"` | Claude Code |
| `cursor = "claude-opus-5-5-high-fast"` | Cursor |
| `codex = "gpt-6.2-sol"` | Codex |
| `codex_effort = "high"` | Codex reasoning effort: `low`, `medium`, `high`, or `xhigh` |
| `grok = ""` | Grok Build. Empty means Grok Build's own model. |
| `gemini = ""` | Gemini CLI. Empty means Gemini CLI's own model. |
| `copilot = ""` | GitHub Copilot CLI. Empty means Copilot CLI's own model. |

Antigravity's subagents have no model setting. See
[examples](customizing.md#models-and-notes-for-subagents).

## MCP servers

| Setting | Default | What it does |
| --- | --- | --- |
| `mirror_mcp` | `true` | Copy the source agent's user-level MCP servers to the others and update pinned packages. |
| `keep_mcp_versions` | `[]` | MCP servers whose pinned package version stays as it is. |
| `mcp_major_updates` | `false` | Let a pinned MCP package move to a new major version. |
| `update_mcp_programs` | `true` | Upgrade the programs MCP servers run, when Homebrew, npm, pipx, or uv installed them. |
| `[program_updates]` | none | A program's own update command, for a program an MCP server runs. |

## Instructions and memory

| Setting | Default | What it does |
| --- | --- | --- |
| `mirror_instructions` | `false` | Share your global instructions across the enabled agents. |
| `mirror_memory` | unset | Share Claude Code's memory notes. While unset, a run asks once. |
| `private_memory` | `[]` | Memory notes that stay in Claude Code. |
| `share_memory` | `[]` | Notes flagged as sensitive that may be shared anyway. |

See [Memory and privacy](memory-and-privacy.md).

## Status line

`status_line` (default `true`) sets up one [status line](status-line.md) in Claude Code, Cursor CLI, Grok Build,
Antigravity, and Codex.

## Updates and installs

| Setting | Default | What it does |
| --- | --- | --- |
| `update_clis` | `true` | Update the enabled agents' CLIs, and Plannotator when it is installed. `false` means none, or a list such as `["claude", "codex", "plannotator"]`. |
| `[cli_commands]` | none | Your own update command for an agent's CLI or for `plannotator`. |
| `update_plugins` | `true` | Update plugins and extensions for the enabled agents. |
| `update_global_tools` | `false` | Update global npm, pipx, and uv tools. A list picks managers and may add `"homebrew"`. |
| `global_major_updates` | `false` | Install new major versions of MCP programs, global tools, git, Node, and npm without asking. |
| `update_self` | `true` | [Update agent-sync itself](install.md#update-agent-sync). |
| `[install_commands]` | none | Your own install command for `agent-sync setup`, by agent ID or for `homebrew`, `git`, or `node`. |

## Approvals and warnings

| Setting | Default | What it does |
| --- | --- | --- |
| `keep_installed` | `[]` | Items upkeep never removes or replaces. |
| `notify` | `true` | Ask, warn and report problems in a desktop dialog and the Plannotator Inbox. With `false`, only a run in a terminal asks. |
| `warn_models` | `[]` | Warn when a model name containing one of these appears, for example `["preview-"]`. |

A `keep_installed` entry matches an `agent-sync pending` key in whole, after its last `:`, or as its start, so
`"mcp:codex"` matches every `mcp:codex:` key. See [Approvals and backups](approvals-and-backups.md).

## Runs, logs, and backups

| Setting | Default | What it does |
| --- | --- | --- |
| `[[extra_steps]]` | none | Your own commands, run at the end of every upkeep. |
| `launcher` | `false` | Keep **Agent Upkeep** on the Desktop and up to date (macOS and Windows). |
| `log_days` | `7` | Days of log lines to keep. |
| `backup_days` | `30` | Days to keep backups of changed files. |
| `backup_max_mb` | `500` | Total backup size limit in MiB. A program keeps only its newest backup. Notes and settings keep each copy until the age or size limit. |

## Where agent-sync keeps its files

On Windows, `~` is your user folder (`%USERPROFILE%`).

| File | Path |
| --- | --- |
| Settings | `~/.config/agent-sync/config.toml` |
| Log | macOS: `~/Library/Logs/agent-sync.log`. Linux and Windows: `~/.local/state/agent-sync/agent-sync.log` |
| Backups and state | `~/.local/state/agent-sync` |

`XDG_CONFIG_HOME` and `XDG_STATE_HOME`, when set, move the settings and the state folder.
