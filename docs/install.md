# Install

agent-sync needs Python 3.11 or later, git, and Node (for `npx`). It runs on macOS, Linux, and Windows 10 and 11.
The PyPI package is `kasakir-agent-sync`. It installs the `agent-sync` and `agent-sync-statusline` commands.

Pick one way to install. agent-sync then updates itself the same way.

## Homebrew

```sh
brew install kasakir-ai/tap/agent-sync
```

That command adds the tap and trusts the formula. After it, the short name works: `brew upgrade agent-sync`.

## uv or pipx (macOS, Linux, and Windows)

```sh
uv tool install kasakir-agent-sync     # or: pipx install kasakir-agent-sync
```

## Windows installer script

In PowerShell, run:

```powershell
irm https://raw.githubusercontent.com/Kasakir-AI/agent-sync/main/install.ps1 | iex
```

The script installs git and uv when they are missing, installs agent-sync with `uv tool install`, and runs
`agent-sync setup`. uv finds a Python 3.11 or later, or downloads one.

To reinstall, run the script again. If it fails because a program such as Claude Code's status line runs
agent-sync, close that program and try again.

| Variable | Effect |
| --- | --- |
| `AGENT_SYNC_SOURCE` | Install from another place: a checkout's folder, or `git+https://github.com/Kasakir-AI/agent-sync.git` for the newest commit |
| `AGENT_SYNC_NO_SETUP=1` | Skip `agent-sync setup` |

## From git

```sh
pipx install git+https://github.com/Kasakir-AI/agent-sync.git
```

`uv tool install` and `pip install` into a virtual environment take the same URL. A copy from git updates itself to
the newest release's tag, never to unreleased commits.

## Without uv, pipx, or Homebrew (macOS and Linux)

```sh
python3 -m venv ~/.local/share/agent-sync/venv
~/.local/share/agent-sync/venv/bin/pip install kasakir-agent-sync
```

Then link `~/.local/share/agent-sync/venv/bin/agent-sync` into a folder on your PATH. This copy can't update
itself. To update it, run `~/.local/share/agent-sync/venv/bin/pip install --upgrade kasakir-agent-sync`.

## Set up your agents

Run `agent-sync setup` after you install. It offers to add installed agents that agent-sync doesn't keep in step
yet, lists the missing git, Node, and agent CLIs, and asks before it installs them. An agent counts as installed
when its program is on your PATH or its app is on the computer. A leftover settings folder does not. `--dry-run`
only lists the plan. `--yes` installs without asking.

Setup uses Homebrew when your account can write to it. On macOS, an administrator account gets Homebrew first,
in a terminal only, because it asks for your password.

| Item | With Homebrew | Without Homebrew |
| --- | --- | --- |
| git | `git` formula | macOS: `xcode-select --install`. Windows: winget. Linux: use your package manager. |
| Node | `node` formula | Windows: winget. macOS and Linux: install it yourself. |
| Claude Code, Codex, Cursor, Grok Build | macOS: the `claude-code`, `codex`, `cursor-cli`, and `grok-build` casks. Linux: the official installer. | The official installer. On Windows, the vendor's PowerShell installer. |
| Gemini CLI | `gemini-cli` formula | `npm install -g @google/gemini-cli` |
| Antigravity | The official installer | The official installer |
| GitHub Copilot CLI | macOS: the `copilot-cli` cask. Linux: the official installer. | The official installer. On Windows, winget (`GitHub.Copilot`). |

To use your own command for an item, set [`install_commands`](customizing.md#your-own-install-commands). On
Windows, open a new terminal afterward to use the installed tools by name.

The `copilot` command VS Code adds only offers to install GitHub Copilot CLI, so agent-sync doesn't count it as
the CLI. Setup installs the CLI itself.

### Choose your agents

Claude Code, Codex, and Cursor are enabled by default. `agent-sync agents` shows each agent, whether it is
installed and in step, and which one is the source.

```sh
agent-sync agents add gemini antigravity
agent-sync agents remove cursor
```

You can add an agent before you install it. Removing an agent leaves its files in place.
To remove the source agent, first pick another source with `agent-sync config`.

### First run

```sh
agent-sync config            # optional: change the settings
agent-sync review            # choose which version of each setting to keep
agent-sync run --dry-run     # see what the first run would change
agent-sync run --force       # run now, with every step on screen
```

## Schedule upkeep

`agent-sync install` schedules upkeep. The schedule starts agent-sync hourly and soon after you log in. A run does
the work only when the last run is 20 or more hours old, so a day the computer was off is caught up soon after it
starts. `agent-sync run --force` runs now.

| System | What `agent-sync install` adds |
| --- | --- |
| macOS | A launchd agent, `~/Library/LaunchAgents/io.github.agent-sync.plist` |
| Linux | A systemd user timer, `~/.config/systemd/user/agent-sync.timer` and `.service`. It runs only while you are logged in, unless you run `loginctl enable-linger`. |
| Windows | A Task Scheduler task named `agent-sync`, which runs without a window |

A scheduled run asks for approvals in a dialog. See
[How you are asked](approvals-and-backups.md#how-you-are-asked). `agent-sync status` shows the last run, the
log's location, backup totals, and the version of each enabled CLI.

### Desktop launcher (macOS and Windows)

`agent-sync install --launcher`, or `agent-sync launcher` alone, puts **Agent Upkeep** on the Desktop and turns on
the [`launcher`](configuration.md#runs-logs-and-backups) setting. Double-click it to run the upkeep with every step
on screen, then press `r` to review differences, `s` to change the settings, and on macOS `l` to open the log or
`p` to list what is waiting for your choice. On Windows it is `Agent Upkeep.cmd`,
on the Desktop even where OneDrive has moved it, and `x` closes it. On Linux, run `agent-sync run --force --echo`
instead.

## Update agent-sync

Each run updates agent-sync the way you installed it. Set `update_self = false` to stop this.

| Installed with | Update command a run uses |
| --- | --- |
| Homebrew | `brew upgrade --formula agent-sync`, when your account can write to Homebrew |
| uv from PyPI | `uv tool upgrade kasakir-agent-sync` |
| pipx from PyPI | `pipx upgrade kasakir-agent-sync` |
| uv, pipx, or pip from git | Installs the newest release tag. A copy newer than every release stays as it is. |

pipx 1.19.3 and later won't update a copy whose Python another account can change. The python.org installer's
Python on macOS is one: the `wheel` group can write its `Versions` folder. The run then fails and names the folder.
Reinstall agent-sync with a Python only you can change, such as Homebrew's or one uv installed:
`pipx reinstall --python <that Python> kasakir-agent-sync`. Later updates keep that Python.

A copy installed with `uv tool install` from git before 0.11 moves to the new package name once, by hand. Run
`uv tool install --force kasakir-agent-sync` while no agent-sync program runs, or `install.ps1` again on Windows.

## Windows notes

- Without Developer Mode, agent-sync links folders with junctions.
- Each run brings the Task Scheduler task up to date when a new version defines it differently.
- With no `EDITOR` set, `agent-sync config` opens the settings in Notepad.
- agent-sync's settings, state, backups and log are in your profile folder, and inherit its permissions. A
  folder that a version before 0.16 made from a terminal run as administrator only administrators can open; a run
  that meets one prints the `icacls` command, run once as administrator, that gives it back.
- If `agent-sync install` ran in a terminal opened as administrator, run it there again when a run warns that
  Task Scheduler refused the task.
- Use uv, as `install.ps1` does. A uv copy updates while agent-sync runs: the running program becomes
  `agent-sync.exe.old.1`, and a later update deletes it.
- A pipx copy from git can't update itself on Windows, because pipx can't rebuild a folder whose Python runs. With
  no agent-sync program running, move it to uv: remove it with `pipx uninstall` (`pipx list` shows its name), then
  run `install.ps1`.

## Uninstall

1. Run `agent-sync uninstall`. It removes the schedule and the Desktop launcher and turns off `launcher`.
2. Remove the package the way you installed it:
   - Homebrew: `brew uninstall agent-sync`
   - uv: `uv tool uninstall kasakir-agent-sync`
   - pipx: `pipx uninstall kasakir-agent-sync`
   - A virtual environment: delete `~/.local/share/agent-sync`

Your settings, log, and backups stay. To remove them, delete the folders listed in
[Where agent-sync keeps its files](configuration.md#where-agent-sync-keeps-its-files).
