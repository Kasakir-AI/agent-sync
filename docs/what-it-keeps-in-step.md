# What agent-sync keeps in step

Each upkeep run copies your setup from the source agent (`source`, Claude Code by default) to the other agents you
enable (`agents`), and updates what they use. A run does the work once a day. See
[Schedule upkeep](install.md#schedule-upkeep). Settings are in [Configuration](configuration.md).

## At a glance

| Item | Kept in step | Setting (default) |
| --- | --- | --- |
| Skill packages | Installed and updated in every enabled agent | `skill_packages` (pstack) |
| Your own skills | Copied from the source agent to the others | `mirror_skills` (on) |
| Package subagents | Written in each agent's format | `agent_models`, `agent_notes` |
| Model roles | Copied from the source agent's `pstack-models` file | `mirror_roles` (on) |
| MCP servers | Added where missing, pinned versions moved, broken copies repaired | `mirror_mcp` (on) |
| Global instructions | Lines shared by every enabled agent | `mirror_instructions` (off) |
| Memory | Claude Code's notes shared with the others, if you choose | `mirror_memory` (asks) |
| Status line | One status line in each CLI that supports it | `status_line` (on) |
| Plugins and extensions | Updated | `update_plugins` (on) |
| CLIs and programs | Updated. git, Node, npm and MCP programs stay in their major version. Agent CLIs use their own updaters. | `update_clis`, `update_mcp_programs` (on) |
| agent-sync | [Updated the way you installed it](install.md#update-agent-sync) | `update_self` (on) |

A run asks before it removes or replaces something you or another program installed.
[Approvals and backups](approvals-and-backups.md) lists those cases and how to undo a change.

## Where each agent keeps its files

Paths are in your home folder (`%USERPROFILE%` on Windows). Agents that share a path share one copy.

| Agent | Skills | MCP servers | Global instructions | Model roles | Subagents |
| --- | --- | --- | --- | --- | --- |
| Claude Code | `~/.claude/skills` | `~/.claude.json` | `~/.claude/CLAUDE.md` | `~/.claude/rules/pstack-models.md` | `~/.claude/agents` |
| Codex | `~/.agents/skills` | `~/.codex/config.toml` | `~/.codex/AGENTS.md` | `~/.agents/pstack-models.md` | `~/.codex/agents` |
| Cursor | `~/.agents/skills` | `~/.cursor/mcp.json` | `~/.cursor/rules/agent-sync-instructions.mdc` | `~/.cursor/rules/pstack-models.mdc` | a local plugin in `~/.cursor/plugins/local` |
| Grok Build | `~/.agents/skills` | `~/.grok/config.toml` | `~/.grok/AGENTS.md` | `~/.grok/rules/pstack-models.md` | `~/.grok/agents` |
| Gemini CLI | `~/.agents/skills` | `~/.gemini/settings.json` | `~/.gemini/GEMINI.md` | `~/.agents/pstack-models.md` | `~/.gemini/agents` |
| Antigravity | `~/.gemini/config/skills` | `~/.gemini/config/mcp_config.json` | `~/.gemini/GEMINI.md` | `~/.agents/pstack-models.md` | `~/.gemini/config/agents` |
| GitHub Copilot CLI | `~/.agents/skills` | `~/.copilot/mcp-config.json` | `~/.copilot/copilot-instructions.md` | `~/.agents/pstack-models.md` | `~/.copilot/agents` |

agent-sync uses `~/.copilot` even when `COPILOT_HOME` moves GitHub Copilot CLI's settings elsewhere.

## Skill packages

Each package in `skill_packages`, such as [pstack](https://github.com/backnotprop/pstack), is installed in every
enabled agent with the [`skills` CLI](https://www.npmjs.com/package/skills). When two packages ship a skill of the
same name, the package listed first keeps it.

- With `remove_dropped_skills` on, a skill the package no longer ships is removed after you approve.
- An install never replaces a skill the package didn't install, such as one you wrote. Upkeep puts yours back and
  asks whether the package's version should replace it.
- Every run also updates skills from every other source (`skills update`).

## Your own skills

A skill you made in the source agent is copied to the other agents' skills folders, except those in `skip_skills`.

- Each copy follows its source. When the source is gone, the copy is removed after you approve.
- A copy you edited is replaced only after you approve.
- A folder of the same name that you made by hand stays, and the run warns about it.
- With Gemini CLI, Grok Build or GitHub Copilot CLI as the source, a skill only in its own folder
  (`~/.gemini/skills`, `~/.grok/skills` or `~/.copilot/skills`) doesn't reach the agents that read `~/.agents/skills`, such as Codex and Cursor. Put it in
  `~/.agents/skills` to share it with them.

## Package subagents

A package's subagents (`agents/*.md`) are written for each enabled agent in its own format. Cursor gets a small
local plugin, because it reads global subagents only from plugins.

- `agent_models` sets the model for each agent except Antigravity, which chooses its own.
- `agent_notes` adds your text to the end of a subagent's prompt.
- A file you edited, or one of the same name that agent-sync didn't write, is replaced only after you approve.

## Model roles

The pstack role lines (`feature, refactoring: <model>` and the rest) are copied from the source agent's
`pstack-models` file to the others. The rest of each file stays as it is.

## MCP servers

User-level MCP servers in the source agent are added to the agents that don't have them. A server an agent already
has stays as it is.

- A server that a plugin already brings to an agent is not added again. An exact copy of it in the agent's settings
  is removed after you approve.
- Environment values that look like credentials are not copied. The run names the variable you need to set.
- A server with a credential in its command line or URL is not copied at all.
- A pinned npm package (`npx -y name@1.2.3`) moves to the newest release in its major version once that release is
  2 days old. `keep_mcp_versions` holds a pin. `mcp_major_updates` lets it cross a major version.
- Copies that differ only in version numbers move to the newest working version. Copies that name a folder you
  moved are pointed at the new place. Other differences wait for [review](review.md).

## Global instructions

With `mirror_instructions` on, every enabled agent's instruction file holds the same shared lines.

- A line you add in any agent's file reaches the others.
- A deletion in the source file waits for your approval. See
  [Deletions from your instructions](approvals-and-backups.md#deletions-from-your-instructions).
- A line that another agent drops or rewords stays in the other files until you choose in `agent-sync review`.
- Private and local sections, lines with secret values, and installer blocks stay in their own file. See
  [Memory and privacy](memory-and-privacy.md).

## Memory

agent-sync asks once whether to share Claude Code's memory notes with the other agents. Private notes stay in
Claude Code. See [Memory and privacy](memory-and-privacy.md).

## Status line

See [Status line](status-line.md).

## Plugins and extensions

With `update_plugins` on, each enabled agent's plugins are updated.

| Agent | What is updated |
| --- | --- |
| Claude Code | Every marketplace, then each plugin installed for your user. Plugins that ship with the app are left for the app to update. |
| Codex | The Git plugin marketplaces you added |
| Cursor | The plugin marketplaces you added |
| Grok Build | Every marketplace, then every installed plugin |
| Gemini CLI | Every extension (`gemini extensions update --all`) |
| Antigravity | Each plugin with a newer version in its marketplace |
| GitHub Copilot CLI | None. Copilot CLI updates its own plugins when a session starts. |

When Codex has a plugin in Claude Code's format and a version made for Codex that is not older and has everything
the other has, upkeep asks to remove the Claude Code-format copy. Otherwise both stay and the log says why.

## CLIs and programs

| What | How it is updated | Setting (default) |
| --- | --- | --- |
| Agent CLIs | Homebrew when Homebrew installed them. Otherwise `claude update`, `codex update`, `cursor-agent update`, `grok update`, `agy update`, `copilot update`, and npm for Gemini CLI. | `update_clis` (on). `cli_commands` replaces a command. |
| Plannotator | `plannotator update`, when it is installed. agent-sync does not install it. | `update_clis` (on), or a list with `"plannotator"`. `cli_commands` replaces the command. |
| git, Node and npm | git and Node through Homebrew when it installed them, npm when it is installed globally | `update_clis` (on) |
| MCP server programs | The package manager that installed them: Homebrew, npm, pipx or uv | `update_mcp_programs` (on). `program_updates` runs a program's own updater. |
| Other global tools | npm, pipx and uv tools. Homebrew packages only when you list `"homebrew"`. | `update_global_tools` (off) |

- git, Node, npm, MCP server programs and global tools move to the newest release in your major version once that
  release is 2 days old. Homebrew releases don't wait.
- Agent CLIs, Plannotator, and commands you set in `cli_commands` or `program_updates`, update through their own
  updaters. Those choose the version: no 2-day wait, and no question about a major version.
- A new major version waits for your approval. With `global_major_updates`, it installs without asking, still after
  2 days.
- A tool installed from a folder or a git URL is left for you to upgrade. The log says so.
- A step that has to reach the network tries once more, with a longer wait when the run sets one. If it still
  fails, the log warns. The same step is a problem only after it fails on three runs in a row, and a success
  clears that count. A failure that is not the network is a problem the first time.

## Checks and the log

- Every run checks each agent for a skill loaded from two places, a plugin installed from two marketplaces, and an
  MCP server loaded from both its settings and a plugin. The log names both places. List skills you keep twice on
  purpose in `allow_duplicate_skills`. A duplicate skill or plugin you have acknowledged is a note, not a warning,
  until a source is added or removed. A new version of the same sources does not bring the warning back. `agent-sync inventory`
  still lists it.
- Exact duplicates go without asking, after a backup, once you turn that on (`fix_duplicates`; while it is unset, a
  run asks once and removes nothing until you say yes):
  - A loose skill folder, one no plugin, package or agent-sync put there, goes when a plugin's skill, a package
    install or a built-in skill has the same files, and every agent that loads it still loads an identical copy.
    It stays when Cursor or Grok would load a different copy in its place, and when its skills folder is a link
    (to a dotfiles checkout, say).
    Copies in the source agent's skills folder stay, since the mirror reads them.
  - A repeated MCP entry in one settings file goes when its whole entry equals the first one's. The source agent's
    settings stay as they are.
  - Copies that differ stay and the log warns about them. `agent-sync inventory` lists what the next run would
    remove. Keep one with its key in `keep_installed`, such as `skill-duplicate:.codex/skills:<name>` or
    `mcp:cursor:<name>`.
- `warn_models` warns when a model you list appears in an agent's settings.
- The log keeps `log_days` days. Its path is in
  [Where agent-sync keeps its files](configuration.md#where-agent-sync-keeps-its-files).
