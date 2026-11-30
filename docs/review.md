# Review differences

`agent-sync review` opens a page in your browser that compares your settings across the agents. Choose which
version to keep, see the exact changes, and apply them. The upkeep log tells you when to run it.

## Commands

| Command | What it does |
| --- | --- |
| `agent-sync review` | Opens the review page |
| `agent-sync review --no-open` | Prints the page's address so you can open it yourself |
| `agent-sync review --list` | Prints the comparison and recommendations in the terminal, settings that need a choice first |

The page runs on your own computer (`127.0.0.1`) at an address with a random token. It stops when you quit it, press
Ctrl-C, or leave it unused for 30 minutes.

## What it compares

The page compares global instructions, rule files, pstack model roles, your skills, and MCP servers. It also has a
**Plugins** tab with each agent's installed plugins, and a **Kept in step automatically** tab with the package skills
and subagents that upkeep updates every day.

Each setting is in one group:

| Group | Meaning |
| --- | --- |
| **Differ** | The versions differ and you can choose one |
| **Check once** | One agent has lines the others lack, and you haven't checked them yet |
| **Only in one tool** | Only one agent has it, or it is a rule scoped to certain files or contexts |
| **The same** | Every agent has the same version, or each has a version made for it on purpose |

## How to read a card

Each card says in one sentence what differs, for example "Codex has 85 lines Claude Code doesn't." Each version shows
its agents, path, date, length, and origin. The origin says whether you edited it, agent-sync copied it, you edited
a copy, a package updated it, a plugin updated it, or it came from an agent's settings file.

The recommendation weighs the origin before the date, because a copy can look newer only because agent-sync
rewrote it.

A skill that a plugin or installer writes separately for each agent on purpose appears under **The same** as
"Made separately for each tool" and is left alone.

An MCP server that a Claude Code plugin brings counts as kept in step. A copy of an MCP server that names files that
no longer exist is marked stale and never recommended.

## Lines only one agent has

These lines can be that agent's own notes, or old rules you removed elsewhere. Under each version, **Lines only
Codex has** (or the agent's name) lists them, each with a **Keep** or **Remove** switch.

- A line that the last sync had and the kept version no longer has was deleted. It starts on **Remove**, and the
  card says, for example, "Claude Code no longer has 1 line that Codex still has".
- Every other line is that agent's own. It starts on **Keep**.
- The first time a version only adds lines, the card is under **Check once** with those lines open. Switch outdated
  lines to **Remove** and apply. Applying with every line kept writes nothing and records that you checked them.
  After that, the setting counts as the same until a new unchecked line appears.

In a skill, these rules apply to each text file, and files only one agent has stay.

## Apply your choices

1. Choose a version to keep on each card, or choose **Leave as it is**.
2. Select **Review changes** to see the lines each file gains or loses. Removed lines are red.
3. Select **Apply**.

Applying writes only the differences. A line you edited takes the chosen text, and lines the chosen version adds
are added. Lines, notes, and files that only one agent has stay, and upkeep leaves a reviewed skill with local
notes or files in place.

Review backs up each file it changes in a `review-` backup folder. To undo a review, see
[Restore a backup](approvals-and-backups.md#restore-a-backup).
