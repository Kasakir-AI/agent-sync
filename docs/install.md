# Install

Requires Python 3.11+, git, and Node (for `npx`). agent-sync is on PyPI as `kasakir-agent-sync` (`agent-sync`
there is another project); the commands are `agent-sync` and `agent-sync-statusline`. Install it with
[uv](https://docs.astral.sh/uv/) or [pipx](https://pipx.pypa.io), or with Homebrew, and it updates itself the same
way. Without any of them, give it a virtual environment of its own:
`python3 -m venv ~/.local/share/agent-sync/venv && ~/.local/share/agent-sync/venv/bin/pip install
kasakir-agent-sync`, then link `~/.local/share/agent-sync/venv/bin/agent-sync` into a folder on your PATH.

A copy installed from git, as these pages said before 0.11 (`pipx install git+https://github.com/Kasakir-AI/agent-sync.git`,
`uv tool install git+...` or `pip install git+...`), keeps working and keeps updating to the newest release's
git tag. A uv copy takes the package's new name once by hand: run `install.ps1` again on Windows, or
`uv tool install --force kasakir-agent-sync` on macOS and Linux (see the [changelog](../CHANGELOG.md)).

```sh
uv tool install kasakir-agent-sync      # or: pipx install kasakir-agent-sync, or: brew install kasakir-ai/tap/agent-sync
agent-sync setup                  # discover agents and install missing prerequisites and enabled CLIs
agent-sync config                 # change the settings by answering questions (optional)
agent-sync review                 # compare settings across the tools and choose which versions to keep
agent-sync run --dry-run          # see what it would change first
agent-sync run --force            # first run, with every step on screen
agent-sync install --launcher     # schedule it (hourly + at login, works once a day); --launcher adds
                                  # a double-click "Agent Upkeep" to the Desktop (macOS)
agent-sync launcher               # just the Desktop launcher, if you want it without reinstalling
agent-sync inventory              # what each agent loads, and any duplicates or outdated pins
agent-sync pending                # removals and memory sharing waiting for a choice, plus warnings
```

In a terminal, `agent-sync setup` first offers to add installed agents you haven't enabled. It then offers to
install missing prerequisites and CLIs for all enabled agents. With `--dry-run` it lists the installation plan.
With `--yes` it installs from the current list without prompting.

On macOS, installing Homebrew requires an administrator. Once Homebrew is available, setup uses its
`claude-code`, `codex`, and `cursor-cli` casks. Gemini CLI uses the `gemini-cli` formula. Setup uses each CLI's
official installer when Homebrew is unavailable to your account. Antigravity always uses its official installer.

On Linux, `agent-sync install` sets up a systemd user timer. Run `loginctl enable-linger` if it should also run
while you are logged out.

## Windows

In PowerShell, run `irm https://raw.githubusercontent.com/Kasakir-AI/agent-sync/main/install.ps1 | iex`. The script
installs git with winget when it is missing, then uv with winget (or uv's own installer without winget), then agent-sync from PyPI with
`uv tool install kasakir-agent-sync`. Then it runs `agent-sync setup`. Setup installs Node with winget and each agent with its
vendor's PowerShell installer. Run the script again to reinstall. Set `AGENT_SYNC_SOURCE` to install from a checkout's
folder or from git, and `AGENT_SYNC_NO_SETUP=1` to skip setup.

`agent-sync install` registers the Task Scheduler task `agent-sync`. It runs two minutes after you log in, then
hourly, without a window. A run's questions come up in a dialog. `agent-sync uninstall` removes the task.

agent-sync updates itself with uv. Windows won't overwrite a running program, so agent-sync renames its running
`agent-sync.exe` to `agent-sync.exe.old.1` first (`.old.2` when an earlier one still runs), and the next update
deletes each one nothing runs any more. When the script can't install
because a program still runs agent-sync, close that program and run the script again. Claude Code runs agent-sync's
status line, for example.

`agent-sync run --dry-run` previews file changes, commands, cleanup, and questions.
`agent-sync status` shows the last run, log location, backup totals and limits, and enabled CLI versions.
`agent-sync uninstall` removes the schedule and the launcher and turns off the launcher setting.

## Choose your agents

`agent-sync agents` shows which agents are installed, which are in step, and which is the source. In a terminal,
it offers to add installed agents that are outside sync. The **Agents** section in `agent-sync config` also lets
you change the list.

```sh
agent-sync agents add gemini antigravity
agent-sync agents remove cursor
```

Claude Code, Codex, and Cursor are enabled by default. You can add an agent before installing it and then run
`agent-sync setup`. Removing an agent stops upkeep of its own files and leaves them in place. A shared file
continues to receive updates while an enabled agent uses it.

Choose a new source under **Source tool** in `agent-sync config` before removing the current source. Any
enabled agent can be the source, and Cursor skips the optional global instructions mirror when it is the source.

## Check what each agent loads

`agent-sync inventory` lists, for each enabled agent, the plugins it loads (with the version and the tool each was
made for), its MCP servers (from its settings or from a plugin, with pinned package versions and newer ones), and
the number of skills it loads. It reports duplicates, outdated pins, and settings files it could not read. A
duplicate skill from two plugins awaiting a replacement approval appears as an informational message.
