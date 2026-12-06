# Status line

agent-sync sets up one status line in each agent CLI that supports a custom one. `status_line` turns it on and off
(on by default).

## What it shows

`agent-sync-statusline <tool>` draws the line from the data the CLI passes it, so each agent shows the parts in
the table below. Limits show the 5-hour and weekly use with their reset times. On a narrow terminal the line
shortens its labels, then wraps between parts, so it stays visible.

## Where it is set up

| Agent | How | Settings file | Shows |
| --- | --- | --- | --- |
| Claude Code | `agent-sync-statusline claude` | `~/.claude/settings.json` | Model, limits, context, cost |
| Cursor CLI | `agent-sync-statusline cursor` | `~/.cursor/cli-config.json` | Model, mode, context |
| Grok Build | `agent-sync-statusline grok` | `~/.grok/config.toml` | Model, effort, context, cost |
| Antigravity | `agent-sync-statusline antigravity` | `~/.gemini/antigravity-cli/settings.json` | Model, mode, limits, context, cost, subagents, tasks |
| Codex | Codex's built-in status items | `~/.codex/config.toml` | Model with reasoning level, 5-hour and weekly limits, context left, tokens used, estimated cost |
| Gemini CLI | Not set up | | Gemini CLI has no custom status line |
| GitHub Copilot CLI | Not set up | | Copilot CLI's status line is an experimental feature |

If an agent already has a status line of yours, upkeep asks before it replaces it. See
[Approvals and backups](approvals-and-backups.md).
