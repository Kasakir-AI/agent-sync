# Make it yours

Each section shows an example for `~/.config/agent-sync/config.toml`. [Configuration](configuration.md) lists every
setting and its default.

## Skill packages and source agent

Add your own skill package next to pstack, and mirror from Codex:

```toml
source = "codex"
skill_packages = ["you/your-skills", "backnotprop/pstack"]
```

The source must be one of the enabled `agents`.

## Models and notes for subagents

`[agent_models]` sets the model each agent's copy of a package subagent runs on. Leave out a key to keep its
default.

```toml
[agent_models]
claude = "sonnet"
codex_effort = "medium"     # low, medium, high, or xhigh
gemini = ""                 # empty: Gemini CLI's own model
```

`[agent_notes]` adds your text to the end of a subagent's prompt in every agent. The key is the subagent's name.

```toml
[agent_notes]
poteto-agent = "On this machine pstack lives in ~/.agents/skills."
```

## Your own update commands

`[cli_commands]` replaces the update command for an agent's CLI. The key is the agent ID: `claude`, `codex`,
`cursor`, `grok`, `gemini`, `antigravity`, or `copilot`. `plannotator` replaces Plannotator's.

```toml
[cli_commands]
codex = ["npm", "install", "-g", "@openai/codex@latest"]
```

`[program_updates]` gives the update command for a program an MCP server runs. The key is the program's name.
It runs only when an enabled agent's MCP server uses the program.

```toml
[program_updates]
plannotator = ["plannotator", "update"]
```

## Your own install commands

`[install_commands]` replaces the command `agent-sync setup` uses to install an item. The key is an agent ID, or
`homebrew`, `git`, or `node`.

```toml
[install_commands]
codex = ["npm", "install", "-g", "@openai/codex"]
```

## Extra steps

Each `[[extra_steps]]` entry runs a command at the end of every upkeep, in order. A dry run only prints it.

```toml
[[extra_steps]]
name = "refresh my dotfiles"
command = ["git", "-C", "/path/to/dotfiles", "pull", "--ff-only"]
timeout = 300
```

| Key | Required | Meaning |
| --- | --- | --- |
| `command` | Yes | The program and its arguments, as a list |
| `name` | No | The label in the log. Defaults to the program's name. |
| `timeout` | No | Seconds before upkeep stops the command. Defaults to 900. |

Commands in these settings run without a shell, so a pipe, `~`, or `$VARIABLE` stays as written. For shell
features, use `["sh", "-c", "..."]`.

## Warnings and things to keep

Warn about a model you don't want, and keep an item upkeep would otherwise remove or replace:

```toml
warn_models = ["preview-"]
keep_installed = ["cloudflare"]
```

Find the keys for `keep_installed` with `agent-sync pending`.

## Move from your own upkeep scripts

Put your subagent notes in `[agent_notes]`, your own commands in `[[extra_steps]]`, and models you never want in
`warn_models`. Then follow these steps:

1. Run `agent-sync run --dry-run` until it lists only changes you expect.
2. Remove your old scheduled job, so two jobs never write the same files.
3. Run `agent-sync run --force`.
4. Run `agent-sync install` to schedule upkeep.

## Change the code

The supported agents and their paths are in `agent_sync/registry.py`. The upkeep steps run in order from `run()`
in `agent_sync/cli.py`.

A step is a function that takes `log` and `dry`. It writes nothing when `dry` is true, and it writes files through
`writes.update`. `tests/` shows how to test a step against a throwaway home folder. Run the tests with
`python -m pytest`.
