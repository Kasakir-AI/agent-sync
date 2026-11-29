# Windows port

agent-sync runs on macOS and Linux. This plan makes it run on Windows 10 and 11. Each pull request lands on its own,
keeps macOS and Linux green, and leaves Windows a little further along. Until the last one, the README keeps saying
macOS and Linux.

## Where things stand (2026-11-29)

- PR 1 is merged (#29): agent-sync starts on Windows, and CI runs the suite there.
- PR 2 is merged (#30). It carries what was planned as PRs 2 and 3: files, links, paths, the agents' folders and
  `setup`.
- PR 4 is merged (#31): a real `run`, `install` and `uninstall` with Task Scheduler, and the run's questions in
  the terminal or a desktop dialog.
- PR 5 is merged (#33): `install.ps1`, agent-sync updating itself with uv, and the README's platform line.
- `posix_only` is gone (#34). A test of what only some systems do carries the mark of those systems and its reason
  (`tests/conftest.py`), and runs only there.
- The gaps found on the way are closed before the first release with Windows (below): npm's `.cmd` programs,
  uv's tools folder, files saved with a byte order mark, and updating agent-sync with uv while it runs.
- The suite on Windows 11 (Python 3.11 and 3.13): 809 passed, 29 skipped. On Linux (WSL Ubuntu, Python 3.14):
  822 passed, 16 skipped. Every skip names its system and why.

## Landing order

| PR | Change | Depends on | State |
| --- | --- | --- | --- |
| 1 | The base: `agent_sync/system.py`, locking and private files, UTF-8 subprocess output, a Windows CI job | main | merged |
| 2 | Files: atomic writes, backups and restore, links and junctions, UTF-8 file text, how paths are shown; `run --dry-run` works. Agents: each agent's folders on Windows, and `setup` with the PowerShell installers (was PR 3) | 1 | merged |
| 3 | Folded into 2 | | |
| 4 | Schedule and prompts: Task Scheduler, a desktop prompt or the terminal, and a real `run` | 2 | merged, #31 |
| 5 | Release: `install.ps1`, `update_self` on Windows, docs, and the README platform line | 2, 4 | this one |

## Rules for every PR

- OS differences live in `agent_sync/system.py`. New code asks it and doesn't test `sys.platform` itself. A module
  a PR ports moves its own `sys.platform` checks there in the same PR (PR 2 moved `setup.py`'s and `config.py`'s,
  PR 4 `schedule.py`'s and `notify.py`'s).
- A test of what only some systems do carries that system's mark, with the reason:
  `@pytest.mark.windows("...")`, `@pytest.mark.macos("...")`, `@pytest.mark.linux("...")`, or
  `@pytest.mark.posix("...")` for macOS and Linux. `SYSTEMS` in `tests/conftest.py` says where each mark runs.
  The test is skipped elsewhere, with its reason, and a mark without a reason stops the run
  (`tests/test_system_marks.py`). Every other test runs on every system. A fake that differs by system (a
  program's name or its script) is written for each system inside the test, never skipped.
  (PRs 1 to 4 used a temporary `posix_only` mark as a burn-down list. It ended at 33 functions, and PR 5's
  follow-up replaced it.)
- Every text file agent-sync reads or writes names its encoding (UTF-8), and every one it writes names its line
  ending (`\n`). A read accepts a UTF-8 byte order mark (`utf-8-sig`), and a write never adds one (`utf-8`).
  `tests/test_text_encoding.py` reads the source and fails on a call that leaves either out, on a plain `utf-8`
  read or `.decode()`, and on `tomllib.load`, which reads plain UTF-8.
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

## PR 2: files and agents (PRs 2 and 3, merged, #30)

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

## PR 4: schedule, prompts and a real run (merged, #31)

- [x] Depends on: PR 2.
- [x] A real `run` on Windows: `system.UPKEEP`, `cli.NO_RUN` and `cli.NO_UPKEEP` are gone, with the checks that
      used them.
- [x] The schedule: `schedule.py` keeps one backend per scheduler (`launchd`, `systemd`, `task-scheduler`),
      picked by `system.SCHEDULER`, and tests no `sys.platform` itself. launchd's and systemd's steps are
      unchanged.
- [x] Task Scheduler: `install` writes `~/AppData/Local/agent-sync/task.xml` (UTF-16; `schtasks` refuses UTF-8)
      and registers it as the task `agent-sync` with `schtasks /Create /XML ... /F`, so installing again
      converges. It runs two minutes after login, then hourly, with the user's own rights, one run at a time, for
      at most two hours. `uninstall` deletes the task and the file. A standard account can register it.
- [x] No window: the task runs `conhost.exe --headless agent-sync run --scheduled`. The run and every program it
      starts (npm, git) share that hidden console. The console looks like a terminal, so `--scheduled` (hidden
      from `--help`) marks the run as started by the schedule, and it never waits on `input()`.
- [x] Prompts: when nobody is at a terminal, the removal choices, the warnings and the memory question open a
      Windows PowerShell dialog: a checked list with "Approve selected" and "Keep all for now", the first 15
      warnings and OK, "Share" and "Don't share". The script goes in `-EncodedCommand` and the dialog's text in
      the `AGENT_SYNC_DIALOG` environment variable, never on the command line. `notify.CHANNELS` is a tuple of
      records (available, deliver, memory), so the memory question goes to the first channel that can reach the
      user.
- [x] Tests may never start `schtasks` or `powershell`, as with `osascript` and `zenity`. The Task Scheduler and
      dialog tests fake them, so they run on macOS and Linux too.
- [x] Unit: the suite passes on Windows (3.11 and 3.13) and Linux. 30 test functions lost their `posix_only`.
- [x] Task Scheduler on Windows 11 accepts the definition `install` writes (registered disabled under another
      name, read back, deleted). The real PowerShell dialogs return the button clicked and the items checked.
- [x] Live on Windows 11, a standard account: `install` registers `agent-sync`, and Task Scheduler reads it back
      with the logon trigger (+2 minutes), the hourly trigger and `conhost.exe --headless ... run --scheduled`.
      `status --json` then says `schedule_installed: true`. `uninstall` removes the task and `task.xml`, and a
      second `uninstall` says "Nothing was installed." and exits 0.
- [x] Live, sandboxed home: a real `run --force` copies the seeded skills, and `run --force --scheduled` started
      by `conhost.exe --headless`, as the task starts it, finishes in 3 seconds without waiting on its console.
- [x] Live, a run Task Scheduler started (`schtasks /Run` of a task with the real action, `conhost.exe --headless
      agent-sync.exe run --force --scheduled`, on a sandboxed home): its dialogs open on the user's desktop
      (session 1). The removal dialog's answer is saved (`pending-removals.json`: approved), the warnings dialog's
      OK is saved (`acknowledged-warnings.json`), and the next run replaces the approved status line after backing
      it up. Approve with nothing checked keeps the item for the next run. The dialog's buttons aren't exposed to UI
      Automation, so a screen reader may not reach them.
- [x] Perf: n/a.

## PR 5: install script and the platform line

- [x] `install.ps1` at the repository root, run as `irm .../install.ps1 | iex`. It installs git with winget and
      uv with uv's installer when they are missing, then agent-sync with `uv tool install --upgrade`, then runs
      `agent-sync setup`. `AGENT_SYNC_SOURCE` and `AGENT_SYNC_NO_SETUP=1` let CI install the checkout.
- [x] Windows won't overwrite a running `agent-sync.exe` (a scheduled run, or the status line Claude Code runs):
      uv fails with "used by another process". The script and `update_self` rename the running programs to
      `.old.<n>` first (`system.set_aside`), put them back when the install fails (`system.put_back`), and
      delete each `.old` nothing runs on the next try.
- [x] The script asks uv for no Python version. Asking for another one than the installed copy has makes uv rebuild
      the copy's folder, which fails while a program from it runs and leaves the folder broken.
- [x] `update_self`: `how_installed` knows a `uv tool install` (by uv's receipt in its folder since then), and
      updates it with `uv tool upgrade agent-sync`, or from git to the newest release with
      `uv tool install --upgrade git+<repo>@<tag>`. pipx installs are known on Windows too.
- [x] The README says macOS, Linux and Windows 10 and 11, and `docs/install.md` has a Windows section.
- [x] CI runs `install.ps1` on `windows-latest` against the checkout.
- [x] Live on Windows 11, under Windows PowerShell 5.1 with `agent-sync.exe` running: the script installs over it
      and exits 0, `setup` runs, and the installed copy reports itself as a uv install.
- [x] The per-system test marks: the last 33 `posix_only` functions got their system's mark and reason, or a fake
      written for every system (`test_schedule`'s installed command, `test_statuslines`' approval at the next run,
      `test_upkeep_updates`' npm and standalone-updater cases, `test_setup`'s own install command).
- [x] Found while porting those: a server program's own updater (`program_updates`) never matched on Windows,
      where the program is `standalone.cmd`. It matches by `system.program_name` now.

## Before the first release with Windows

- [x] npm's programs on Windows: a global package's program is a `.cmd` beside `node_modules` (`cf.cmd` runs
      `node_modules\cf\bin\cf` with node), not a link into it. `system.program_file` follows the `.cmd` to the
      file it starts, so an MCP server run from an npm package is updated on Windows too. The 4 cases of
      `test_upkeep_updates`' npm programs run on every system, with a `.cmd` written as npm writes it on Windows.
- [x] uv's tools: agent-sync asks uv where they are, as it asks npm for `npm root -g`. `uv tool list --show-paths`
      names each tool's folder (`%APPDATA%\uv\tools\<tool>` on Windows, `~/.local/share/uv/tools/<tool>`
      elsewhere, or under `UV_TOOL_DIR` or `XDG_DATA_HOME`) and each program it installed. On Windows a program in
      `~/.local/bin` is a copied `.exe`, not a link into the folder, so a server's program is matched by that
      list. One listing serves the run's global tool updates and its MCP servers, and none is asked for without
      uv. `how_installed` knows a uv install by the `uv-receipt.toml` uv keeps in every tool's folder, so a
      `UV_TOOL_DIR` install updates itself too.
- [x] A file saved with a UTF-8 byte order mark (Notepad, Windows PowerShell 5's `Out-File -Encoding utf8`) is
      read: every read of a file is `utf-8-sig`, which reads plain UTF-8 the same, and the three places that
      stripped the mark by hand no longer need to. A file agent-sync has nothing to change in is left as it is,
      mark and all (`writes.edited` compares the text, not the bytes), so it doesn't look changed every run. A
      file it writes for a change of its own is written without the mark, as the agents write their files
      themselves (Node's `JSON.parse` refuses one).
- [x] Updating while agent-sync runs, with uv 0.10.10 and later: `uv tool install --force` rebuilds the tool's
      folder. With `agent-sync.exe` running it deletes `Lib\site-packages`, then fails on the running
      `Scripts\python.exe`, and the copy left behind can't start. `update_self` and `install.ps1` use
      `--upgrade`, which updates the folder in place while a program from it runs (measured with uv 0.13.10).
      An `.old` that still runs can't be deleted, so each program set aside takes the next free
      `.old.<n>`. CI's crossover job (`scripts/crossover.py`) installs a release of the checkout with uv's
      newest release, keeps `review` running from it, and updates it to the next release through
      `agent-sync.exe`, as a scheduled run does.

## What is left

What runs only on some systems, by mark (`pytest -rs` lists each case):

- `posix`, POSIX permission bits (12 cases): Windows files keep the profile folder's permissions.
- `posix`, Homebrew (10): its Cellar and casks exist on macOS and Linux.
- `posix`, a file name with `*` and `?` (1), which Windows can't hold.
- `macos` (6): the Desktop launcher, launchd's private output, and setup's Homebrew and Command Line Tools.
- `windows` (8): junctions, `readlink`'s prefix, the retrying rename, a running program set aside, the status
  line's short names.

Found on the way, for later:

- Windows support is on `main`; the newest release tag is v0.10.1.
