# Approvals and backups

agent-sync backs up each file before it changes it, and asks before it removes or replaces what you installed.

## What needs your approval

A run never does these until you approve:

- Remove a skill that a package dropped, or a copy of your own skill whose source is gone.
- Replace a skill, subagent, or memory copy that you edited, or a skill or subagent that a package didn't install.
- Remove an MCP settings entry that a plugin already brings.
- Install Codex's own version of a plugin from another marketplace, to try in place of the Claude-format one.
- Remove a Codex plugin that Codex's own version replaces.
- Share a deletion from your source instructions.
- Replace a status line of yours.
- Install a new major version of a program, unless `global_major_updates` or `mcp_major_updates` is on.
- Share Claude Code's memory with the other agents.
- Turn on removing exact duplicates (`fix_duplicates`), asked once as "agent-sync: remove exact duplicate
  skills?". Turn on saves `true` and Leave it off saves `false`, so it is never asked again. With no answer
  nothing is removed, the run warns, and the Inbox buttons run `agent-sync pending --approve` or `--keep`
  `setting:fix_duplicates`.

## How you are asked

A run asks through the first channel that can reach you. The next run asks again about anything
you don't approve.

| Where the run happens | How it asks |
| --- | --- |
| A terminal, or the Desktop launcher | A yes or no question for each item. The default is no. |
| Scheduled on macOS | A window lists the items. Select the ones to allow and click **Approve selected**, or click **Keep all for now**. |
| Scheduled on Linux with a desktop | A zenity dialog with the same choices |
| Scheduled on Windows | A window with the same choices and buttons. Esc or closing it keeps everything for now. |

When [Plannotator](https://github.com/backnotprop/plannotator) is installed, a run with something new also posts to
the Inbox thread "agent-sync upkeep", with an approve and a keep button for each item.

`notify = false` turns off the windows, dialogs, and Inbox messages, so only a run in a terminal asks.

A run in a terminal waits for your answer before it finishes. Anywhere else, the run records that it finished
and releases its lock first, then opens the window. You can answer when you are back. The answer is saved the
same way as `agent-sync pending --approve`, and the next run acts on it. A run does not open a second window
while one is still open.

## Act on items with `agent-sync pending`

`agent-sync pending` lists what waits for you: removals, the memory-sharing choice, and recent warnings. Each item
has a key, such as `skill:my-skill`.

| Command | What it does |
| --- | --- |
| `agent-sync pending --json` | Lists the same as JSON |
| `agent-sync pending --approve <key>` | Lets the next run do it |
| `agent-sync pending --keep <key>` | Keeps the item for good by adding its key to `keep_installed` |
| `agent-sync pending --ack` | Acknowledges the recent warnings |

`--approve` and `--keep` take one or more keys. An approval ends when upkeep sees the item is gone.

## New major versions

A new major version has a key like `upgrade:npm:<package>@<major>`. Keep that key to stay on your major version
until a newer one comes out. Keep `upgrade:npm:<package>` to stay on it for good. Keys for `homebrew`, `pipx`, and
`uv` work the same way.

## Deletions from your instructions

With `mirror_instructions` on, a deletion in the source instruction file waits for you. Each batch of deletions
gets one `instructions:<digest>` key, and other instruction edits wait for it too.

- Approve it to apply the deletion and share the other edits on the next run.
- Keep it to put the shared lines back in the source file and resume sharing.
- Add `"instructions"` to `keep_installed` to keep the lines of every deletion batch.

## Warnings

Warnings appear where approvals do. A terminal waits for Enter, and a window waits for **OK**.
A warning you acknowledge stays quiet for 30 days unless its text changes. A duplicate skill or plugin is the
exception: once you acknowledge it, it stays a note until a source is added or removed. A new version of the same
sources does not bring the warning back.

## Backups

Before a run changes a file, it saves the original in `backups/run-<date-time>/` in the
[state folder](configuration.md#where-agent-sync-keeps-its-files), `~/.local/state/agent-sync` by default.

- Files keep their path relative to your home folder. Files outside it go under `_outside/`.
- A run that changed nothing leaves no backup folder.
- A program keeps only its newest backup. Older backups of that same file go as soon as the new one is kept.
  Notes and settings keep a copy from each run, still within the limits below.
- Review, restore, and skill installs make their own `review-`, `restore-`, and `skill-` folders.

| Limit | Setting | Default |
| --- | --- | --- |
| Age | `backup_days` | 30 days |
| Total size | `backup_max_mb` | 500 MiB |

Every `agent-sync run` applies the limits, even a skipped or failed one. Expired folders go first. If the total
is still over the limit, big folders go before small ones, oldest first. The current run's folder and folders you add yourself are never deleted.
`agent-sync status` shows the backup size, folder count, and limits.

## Restore a backup

| Command | What it does |
| --- | --- |
| `agent-sync restore` | Lists the newest 20 backups with file counts and sizes |
| `agent-sync restore <name>` | Puts that backup's files back after you confirm |
| `agent-sync restore latest` | Puts the newest backup's files back |
| `agent-sync restore <name> --only <path>` | Restores only these files or folders |
| `agent-sync restore <name> --dry-run` | Shows what would be restored |
| `agent-sync restore <name> --yes` | Restores without asking |

A restore backs up the files it replaces in a `restore-` folder, so you can undo it. It skips
files that already match, never removes files added since the backup, and doesn't run during an upkeep run.

## Other cleanup

Each run deletes cached checkouts of packages you removed from `skill_packages`, log lines older than `log_days`,
and warning acknowledgements and Inbox records older than 30 days. `agent-sync run --dry-run` shows what it would
delete.
