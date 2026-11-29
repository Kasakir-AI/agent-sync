# Windows port

agent-sync runs on macOS and Linux. This plan makes it run on Windows 10 and 11. Each pull request lands on its own,
keeps macOS and Linux green, and leaves Windows a little further along. Until the last one, the README keeps saying
macOS and Linux.

## Where things stand (2026-11-29)

- PR 1 is merged (#29): agent-sync starts on Windows, and CI runs the suite there.
- PR 2 carries what was planned as PRs 2 and 3: files, links, paths, the agents' folders and `setup`.
  `agent-sync run --dry-run` works on Windows. A real `run`, `install` and the schedule wait for PR 4.
- The suite on Windows 11 (Python 3.11 and 3.13): 737 passed, 78 skipped, all `posix_only`. On Linux: 806
  passed, 9 skipped (the Windows-only tests in `tests/test_system.py`).
- 63 test functions are still marked `posix_only` (171 after PR 1). What owns them is under "What is left".

## Landing order

| PR | Change | Depends on | State |
| --- | --- | --- | --- |
| 1 | The base: `agent_sync/system.py`, locking and private files, UTF-8 subprocess output, a Windows CI job | main | merged |
| 2 | Files: atomic writes, backups and restore, links and junctions, UTF-8 file text, how paths are shown; `run --dry-run` works. Agents: each agent's folders on Windows, and `setup` with the PowerShell installers (was PR 3) | 1 | this one |
| 3 | Folded into 2 | | |
| 4 | Schedule and prompts: Task Scheduler, a desktop prompt or the terminal, and a real `run` | 2 | |
| 5 | Release: `install.ps1`, `update_self` on Windows, docs, and the README platform line | 2, 4 | |

## Rules for every PR

- OS differences live in `agent_sync/system.py`. New code asks it and doesn't test `sys.platform` itself. A module
  a PR ports moves its own `sys.platform` checks there in the same PR (PR 2 moved `setup.py`'s and `config.py`'s;
  `schedule.py` and `notify.py` keep theirs until PR 4).
- A test that can't pass on Windows yet is marked `@pytest.mark.posix_only`. The marker is the burn-down list:
  each PR removes the marks for what it ported. The cases that check POSIX permission bits can never pass on
  Windows, where files keep the profile folder's permissions. PR 5 moves them to a permanent POSIX-only skip and
  removes `posix_only`.
- Every text file agent-sync reads or writes names its encoding (UTF-8), and every one it writes names its line
  ending (`\n`). `tests/test_text_encoding.py` reads the source and fails on a call that leaves either out.
- The tests run in Python's UTF-8 mode on Windows (`PYTHONUTF8=1`; CI sets it, and `tests/conftest.py` stops with
  one line without it), so a test's own fixture files are UTF-8, as on macOS and Linux. On Windows the tests'
  `Path.write_text` writes `\n` too. Neither changes agent-sync, which names both itself.
- A path agent-sync shows from the home folder, and the paths a review choice names, use `/` on every system:
  `~/.claude/CLAUDE.md`. Saved keys that hold a path (pending approvals, baselines) use `/` too, so they read the
  same on every system. An absolute path in a log line is written as the system writes it (`C:\...`).
- A link is a symbolic link or, on Windows, a junction: `system.is_link`, never `Path.is_symlink`, which is False
  for a junction. A walk of a folder uses `system.tree`, never `rglob`, which goes into junctions. A copy of a
  folder leaves junctions out (`copytree` copies what one leads to).
- A `.cmd` or `.bat` program runs through cmd.exe, so `system.command` refuses an argument with a quote or
  `& | < > ^ % !`. Names read from other tools' output must pass that check or be refused with a clear line.
- The Windows CI job is required, so a ported part can't break again.
- macOS and Linux behavior doesn't change. Their tests pass unchanged.

## PR 1: the base (merged, #29)

- [x] `agent_sync/system.py`, the run lock on Windows (`msvcrt.locking`), private files and folders keep the
      profile folder's permissions, UTF-8 subprocess output, programs started by their full name (`npx.cmd`),
      `run` and `install` stop with one line, the `posix_only` marker and the Windows CI job.
- [x] Live on Windows 11: `--version`, `status`, `pending`, `inventory`, `audit`, `review --list` and
      `skill list|suggest|install` exit 0 (`audit` 0 or 1), each `--json` parses, and a held run lock stops
      `pending --ack` in another process.

## PR 2: files and agents (PRs 2 and 3)

- [x] Depends on: PR 1.
- [x] Text files: 59 reads and writes in `agent_sync` and `scripts` name UTF-8, and the writes name `\n`.
      `tests/test_text_encoding.py` keeps it so; ruff's PLW1514 found 13 of the 59, so it isn't the check.
- [x] Shown paths: `review.shown`, `configure`'s paths and the status line messages use `/`. The keys of pending
      approvals (`agent:…`, `skill-copy:…`) and of instruction baselines use `/`, so a choice or an approval made
      on one system matches on another.
- [x] Links and junctions: `system.is_link` (a junction counts), `system.readlink` (without the `\\?\` prefix
      Windows can store), `system.tree` (never into a link). Every link check, link read and walk in
      `agent_sync` uses them. Backups, cleanup and skill copies skip a junction as they skip a symbolic link, and
      leave out a junction inside a folder they copy.
- [x] Atomic writes: every rename into place goes through `system.replace`. On Windows it tries again for 1.55
      seconds when another program holds the file for a moment (a virus scanner, the search indexer), then
      raises. On POSIX it is `os.replace`.
- [x] Backups: a file outside the home folder is kept under `_outside/C/...` on Windows, with its drive, so files
      of one name on two drives stay apart, and restore puts it back there (`system.outside_parts`).
- [x] MCP servers: a stale copy is found from Windows paths (`C:\...` and `C:/...`) as from POSIX ones
      (`system.absolute`, `system.ABSOLUTE`), and a server started by `node.exe` or `claude.cmd` is known as an
      interpreter or an agent's CLI, so upkeep never updates Node for it (`system.program_name`).
- [x] `run --dry-run` works on Windows and changes nothing. A real `run` says to use `--dry-run` for now.
- [x] Agents' folders: the agents keep their settings under the profile folder on Windows as they do under the
      home folder elsewhere (`~/.claude`, `~/.codex`, `~/.cursor`, `~/.gemini`, `~/.agents`). Antigravity's
      desktop app is found at `%LOCALAPPDATA%\Programs\antigravity`. The programs the agents' installers add are
      found by name during the run that installs them (`system.EXTRA_PATH`), and a program's name is kept as the
      folder spells it (`claude.exe`, not `claude.EXE`).
- [x] `setup`: on Windows each agent comes from its vendor's PowerShell installer, as the vendor documents it,
      and git and Node from winget (`Git.Git`, `OpenJS.NodeJS.LTS`) when winget is there:
      - Claude Code: `irm https://claude.ai/install.ps1 | iex` (code.claude.com/docs/en/setup)
      - Codex: `irm https://chatgpt.com/codex/install.ps1 | iex` (github.com/openai/codex)
      - Cursor: `irm 'https://cursor.com/install?win32=true' | iex` (cursor.com/docs/cli/installation)
      - Antigravity: `irm https://antigravity.google/cli/install.ps1 | iex` (antigravity.google/docs/getting-started)
      - Gemini CLI: `npm install -g @google/gemini-cli`, its only Windows route
      Each runs as `powershell -NoProfile -ExecutionPolicy Bypass -Command ...`, and every step is started by its
      full name (`npm.cmd`).
- [x] Status lines: the command agent-sync writes reads the same in Git Bash and PowerShell (Claude Code) and in
      cmd (Antigravity): forward slashes, the folders' short (8.3) names instead of spaces, and double quotes only
      for what still needs them. A checkout on Windows is started with `python -m`, as `pip install -e` allows.
- [x] Unit: the suite passes on macOS, Linux and Windows (3.11 and 3.13). Windows skips only `posix_only` tests.
- [x] Live on Windows 11: `agents` finds all five agents, `setup --dry-run` finds nothing missing, and
      `run --dry-run` plans the whole run with npm's answers and leaves every agent's settings file unchanged.
- [x] Perf: n/a. `system.tree` replaces `rglob` with one `scandir` per folder.

## What is left

The 63 functions still marked, by what they need:

- A real `run` (PR 4): the upkeep and memory tests that run upkeep for real (`test_pending_cli`, `test_review_cli`,
  `test_memory`, `test_cleanup`, `test_run_order`, `test_pending`, most of `test_upkeep_updates`, one of
  `test_backups`, `test_membership` and `test_statuslines`).
- The scheduler and the launcher (PR 4): `test_schedule`.
- POSIX permission bits, never on Windows (PR 5 makes the skip permanent): `test_log`, `test_writes`,
  `test_review_skills_regressions`, `test_reviewpage`, `test_mcp`, `test_catalog`, and the permission checks in
  `test_pending_cli`.
- Homebrew, which is macOS and Linux only: `test_setup`'s Mac cases, `test_tools`, `test_google_agents` and the
  `brew` cases of `test_upkeep_updates`.
- A file name Windows can't hold (`*`, `?`, `:`): `test_inventory`'s literal path characters case.

Found on the way, for later PRs:

- `test_upkeep_updates`' MCP program and standalone-updater cases still fail on Windows, and why isn't looked into
  yet. A likely part: npm's global programs on Windows are `.cmd` shims beside `node_modules`, not links into it,
  so `tools.package_under` can't follow one to its package.
- A settings file saved with a UTF-8 byte order mark (Notepad, Windows PowerShell 5's `Out-File`) doesn't parse:
  `json.loads` refuses the mark. Reading with `utf-8-sig` would accept it.
