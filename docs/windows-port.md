# Windows port

agent-sync runs on macOS and Linux. This plan makes it run on Windows 10 and 11, in five pull requests. Each one
lands on its own, keeps macOS and Linux green, and leaves Windows a little further along. Until the last one, the
README keeps saying macOS and Linux.

## Where things stand (2026-11-28)

- The package doesn't import on Windows: `locking.py` imports `fcntl`.
- With `fcntl` stubbed, `status`, `pending` and `inventory` work, and `run` fails at `os.O_DIRECTORY`.
- About 55 POSIX-only call sites in 14 modules: locking and private files (`fcntl`, `O_DIRECTORY`, `O_NOFOLLOW`,
  `fchmod`), the scheduler (launchd, systemd), desktop prompts (`osascript`), CLI installers
  (`/bin/bash -c "curl ... | bash"`), and `subprocess` calls that decode output with the console code page.

## Landing order

| PR | Change | Depends on |
| --- | --- | --- |
| 1 | The base: `agent_sync/system.py`, locking and private files, UTF-8 subprocess output, a Windows CI job | main |
| 2 | Files: atomic writes, backups and restore, links and junctions; `run --dry-run` works | 1 |
| 3 | Agents: each agent's folders on Windows, and `setup` with the PowerShell installers | 1 |
| 4 | Schedule and prompts: Task Scheduler, and a desktop prompt or the terminal | 2 |
| 5 | Release: `install.ps1`, `update_self` on Windows, docs, and the README platform line | 2, 3, 4 |

PRs 2 and 3 touch different modules and can go in either order.

## Rules for every PR

- OS differences live in `agent_sync/system.py`. New code asks it and doesn't test `sys.platform` itself. A module
  a PR ports moves its own `sys.platform` checks there in the same PR.
- A test that can't pass on Windows yet is marked `@pytest.mark.posix_only`. The marker is the burn-down list:
  each PR removes the marks for what it ported, and PR 5 removes the marker.
- The Windows CI job is required from PR 1 on, so a ported part can't break again.
- macOS and Linux behavior doesn't change. Their tests pass unchanged.

## PR 1: the base

- [ ] Depends on: main.
- [ ] Files: `agent_sync/system.py` (new), `locking.py`, `textmerge.py` (`private_file`, private folders),
      `log.py` (log open), the `subprocess` calls in `tools.py` and elsewhere that decode text, `cli.py` (refuse
      `run` and `install` on Windows for now), `tests/conftest.py` (the marker), `.github/workflows/tests.yml`.
- [ ] Change:
  - `system.py` names each OS difference once, such as the run lock and making a file or folder private.
  - The run lock works on Windows. The POSIX lock is unchanged.
  - On Windows, making a file private leaves its inherited permissions, since the profile folder is already
    private to the account.
  - Every `subprocess` call that reads text decodes UTF-8 and replaces what it can't decode.
  - On Windows, `run` and `install` stop with one line saying upkeep and scheduling aren't supported there yet.
- [ ] Result: on Windows, `agent-sync --version`, `status`, `pending`, `inventory`, `audit`, `review --list` and
      `skill list|suggest|install` work, with and without `--json`.
- [ ] Unit: the suite passes on macOS, Linux and Windows. Windows skips only `posix_only` tests, and the PR states
      how many.
- [ ] Live: on a real Windows account, every command above exits 0 (`audit` exits 0 or 1), and each `--json`
      parses. While one process holds the run lock, `agent-sync pending --ack` in another says another run is in
      progress and exits 1.
- [ ] Perf: n/a, no hot path changes.
