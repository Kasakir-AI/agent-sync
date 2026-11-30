---
name: verify-remove-old-tool
description: Check that agent-sync still deletes only its own old uv tool or pipx venv named agent-sync, never the PyPI project agent-sync, a path install or another repository's install. Use before you merge any change to tools.remove_old_tool, tools.repository, tools.recorded_source, tools.starts_from, the constants REPOSITORY, OLD_NAME or TRASH, or DISTRIBUTION, or to how update_self installs from git.
---

# Verify remove_old_tool

A copy of agent-sync from git that updates to 0.11 lands as the uv tool or pipx venv `kasakir-agent-sync`, and
leaves its old entry, `agent-sync`, beside it. On every run, `cli.py` calls `tools.remove_old_tool`, which deletes
that entry: uv's by renaming its folder into the running copy's folder and deleting it, pipx's with
`pipx uninstall agent-sync`.

**Property.** `remove_old_tool` removes a uv or pipx entry named agent-sync only when (1) the running copy is the uv
or pipx tool kasakir-agent-sync, and (2) the old entry, of the same manager, records a git URL of
Kasakir-AI/agent-sync or of the running copy's own repository. A dry run changes nothing. A uv tool that one of its
programs still starts stays. And the old entry that agent-sync's own update leaves does go.

**Harm if broken.** agent-sync deletes a user's unrelated install: the PyPI project `agent-sync` exists (1.2.0),
and so do forks and path installs.

## Does your change touch it?

Coverage record. The check describes this code as it is at the **sync commit `f2f0460`** (main at v0.11.1):

| File | What the check covers |
| --- | --- |
| `agent_sync/tools.py` | `remove_old_tool`, `repository`, `recorded_source`, `starts_from`, `Source`, `REPOSITORY`, `OLD_NAME`, `TRASH` |
| `agent_sync/tools.py` | `update_self`: the `git+{where}@{tag}` it installs is the form `crossover_urls` in the test expects to see removed |
| `agent_sync/__init__.py` | `DISTRIBUTION` |

See what changed since:

```sh
git log --oneline f2f0460..HEAD -- agent_sync/tools.py agent_sync/__init__.py
git diff f2f0460 -- agent_sync/tools.py agent_sync/__init__.py
```

If the diff touches anything in the table, run the check. Move the sync commit in this file forward only after you
have read the changed code and confirmed that the check still describes it (the next section says what each part
assumes about the code).

## Run it

From the repo root, with `requirements-dev.txt` installed (it pins `hypothesis`, the one tool this needs):

```sh
python -m pytest tests/formal -q
```

On Windows set `PYTHONUTF8=1` first, as for every test here, or run it the way this repo's Windows notes do:

```powershell
$env:PYTHONUTF8="1"; uv run --isolated --python 3.13 --with-requirements requirements-dev.txt --with-editable . python -m pytest tests/formal -q
```

It takes about 15 seconds and runs in CI with the rest of `tests/` on every pull request. It passes on the code at
the sync commit; the findings below pass because the check expects them.

- A deeper search, after any change to the covered code: the default draws 400 installs and 4000 URLs, derandomized,
  and a bigger number reaches pairings the default never draws. About 75 seconds at 5000:

  ```sh
  VERIFY_REMOVE_OLD_TOOL_EXAMPLES=5000 python -m pytest tests/formal -q
  ```

  ```powershell
  $env:PYTHONUTF8="1"; $env:VERIFY_REMOVE_OLD_TOOL_EXAMPLES="5000"; uv run --isolated --python 3.13 --with-requirements requirements-dev.txt --with-editable . python -m pytest tests/formal -q
  ```
- What the URL sweep found, and how many URLs that name our repository agent-sync keeps anyway (its conservatism):
  `python -m tests.formal.test_remove_old_tool` (about a minute).
- How often the generated installs came near a removal: add `--hypothesis-show-statistics`. Expect roughly one in ten
  to end in a removal ("removed: ours"); far fewer means the generator drifted and the check got weaker.

## What it checks

Two files: `tests/formal/oracle.py` and `tests/formal/test_remove_old_tool.py`.

- **`oracle.fetches(url, manager)`** says which repository a recorded git URL makes git fetch, from uv's, pip's and
  git's rules, parsed with `urllib.parse`. It never calls or copies `tools.repository`. Its docstring lists every rule
  it rests on: uv records `?rev=` and strips credentials, so an `@` in a uv receipt's path is part of the path; pip
  takes the text after the path's last `@` as the ref; GitHub owner/name are ASCII, case-insensitive, `.git` optional;
  anywhere else the path counts letter for letter. It returns None for a URL its manager could not have recorded
  after an install that worked (a removal of one is allowed: no real install is lost).
- **The sweep** (`test_repository_takes_two_urls_…`) builds every URL from five base repositories (`BASES`: ours,
  a GitHub fork, another host, a Windows and a POSIX path) by one choice per part (scheme, credentials, host, port,
  owner, name, `.git`, slashes, an `@` tail, query, fragment): 3.8 million URLs. Each one `tools.repository` takes for
  an accepted URL (REPOSITORY, or a running copy's own URL as uv or pipx records it, `MINE`) must name the same
  repository by the oracle, or one of `FINDINGS`.
- **The splice test** puts generated text full of the characters `repository` cuts on (`@/#?.` and case twins) at
  any point of those URLs, the same way.
- **The install test** (`test_remove_old_tool_removes_only_…`) lays out generated installs on disk: the running copy's
  folder and record (uv receipt, pipx metadata, malformed, or none), the old `agent-sync` folder and record of either
  manager with any package name and source (git URLs from the crossover forms, the sweep, splices or any text; PyPI;
  paths; editable; wheels), its programs (launchers naming the old or new tool, links into it), a leftover trash
  folder, dry runs, a rename Windows refuses and a failing `pipx uninstall`. It runs the real `remove_old_tool` with
  only `tools.sh` and `Path.rename` replaced, and checks that it removes only within the property (`why_wrong`), that
  nothing changes on disk but the old uv folder going whole and the trash folder, that a dry run changes nothing and
  calls nothing, and that the entry the update leaves goes (`due`).
- **`test_the_old_entry_a_git_copy_leaves_goes`**: the exact forms the crossover leaves, uv
  `https://github.com/Kasakir-AI/agent-sync?rev=v0.10.1` and pipx `git+https://github.com/Kasakir-AI/agent-sync@v0.10.1`,
  with and without `.git` or a ref, in lower case, with a commit or `#egg`, are removed, and named by a dry run.
- **`test_the_old_uv_tool_goes_only_when_none_of_its_programs_starts_it`**: that entry beside every kind of program in
  `PROGRAMS` (launchers naming the old tool as written, with `/`, or in other letter case; links into it; launchers for
  the new tool; missing ones): it goes exactly when none of them starts it. This one is not sampled, so a change to
  `starts_from` fails here at the default size.
- **`test_each_finding_still_removes_…`**: one counterexample per finding through the real function.

## Findings it expects

Each is a removal outside the property that the check reports and keeps passing on, by name. None of them is reachable
through Kasakir-AI/agent-sync on GitHub: the code is exact there. All need a running copy installed from git off GitHub.

- `at-tail`: `repository` drops the text after the last `@` when it holds no `/`. In a uv receipt that is part of
  the path, so beside a running copy from `file:///C%3A/src/agent-sync?rev=v0.11.1` it removes an old uv tool
  from `file:///C%3A/src/agent-sync@old?rev=v1.0.0`, another folder (uv records `git+file:///src/re@po@v1` as
  `file:///src/re@po?rev=v1`). In a pipx URL with no path it is the host: beside `git+https://git.example.com/@v0.11.1`
  it removes `git+https://git.example.com@evil.example`.
- `case`: off GitHub, `casefold` takes `https://git.example.com/Team/Agent-Sync` for `…/team/agent-sync`, which a
  case-sensitive server or file system keeps apart; it goes past ASCII, so `agent-ſync` (long s) joins too.
- `dot-git`: off GitHub, `file:///home/me/src/agent-sync.git` is taken for `file:///home/me/src/agent-sync`.
- `folder-name`: condition (1) is checked by the folder's name, `here.name == DISTRIBUTION`, not by the package the
  record names. uv names a tool's folder after its normalized package, so uv can't reach it; pipx can, with
  `pipx install <another package> --suffix=…` making a venv named kasakir-agent-sync and agent-sync injected into it.

Also seen, and allowed by the property: a dry run says "would remove" before it looks at the programs, so it can name
a uv tool that the real run keeps because a program still starts it. And agent-sync keeps some old entries that do
name our repository (ssh, http, `:443`, credentials, a pipx ref with a `/`): safe, but they stay.

## A failure: real bug or modeling error?

Hypothesis prints the falsifying input. Read it in the code's terms, then decide:

1. **Which assertion.** The sweep and splice tests print `(manager, theirs, mine)`; the install test prints the
   `Scenario`, or the reason from `why_wrong` (`not-our-tool`, `another-manager`, `another-name`, `not-from-git`,
   `unexplained`, a finding), or which disk or pipx check failed.
2. **Replay it.** A URL: `python -c "from tests.formal.oracle import fetches; print(fetches('<theirs>', 'uv'), fetches('<mine>', 'uv'))"`
   and `python -c "from agent_sync.tools import repository; print(repository('<theirs>'), repository('<mine>'))"`.
   An install: paste the printed `Scenario(...)` into
   `python -c "from tests.formal.test_remove_old_tool import *; print(run(<Scenario>)['lines'])"` to see what
   `remove_old_tool` logged, or into `check(...)` to see the assertion again.
3. **Real bug** when both hold: its manager could write that record (for a URL, check against the rules in
   `oracle.py`'s docstring, or install it for real with `UV_TOOL_DIR` and `UV_TOOL_BIN_DIR` pointed at a scratch
   folder; for a program, ask whether uv could leave such a launcher), and the removal breaks the property at the top.
   For a URL that means it names a repository other than every URL agent-sync accepted. (check against the rules in `oracle.py`'s docstring,
   or install it for real with `UV_TOOL_DIR` and `UV_TOOL_BIN_DIR` pointed at a scratch folder), and it names a
   Report it with the input; don't widen `FINDINGS` to make
   it pass unless the user agrees it is a known, accepted gap.
4. **Modeling error** when the oracle's rule is wrong about uv, pip, git or GitHub (a new uv receipt format, a GitHub
   naming rule), or the generator builds something no install has (a scenario whose `Record` doesn't match its file).
   Fix `oracle.py` or the generator, and say what you learned in the rule's docstring line.
5. **"no longer found"** from the sweep, or **"fixed: …"** from the finding test, means a change closed a finding.
   Delete it from `FINDINGS` (or `TOOL_FINDINGS`), its row in `test_each_finding_still_removes_…`, and its bullet above.

## When the change is intended

- `repository` or the URL check changes: run the check; a new false removal fails as `unexplained`. A fix closes a
  finding (step 5 above).
- `remove_old_tool` gains or drops a gate: update `why_wrong` (what may be removed) and `due` (what must be), and the
  property at the top of this file if the promise changed.
- `recorded_source` reads a new field, or uv or pipx write a new layout: update `uv_receipt`, `pipx_metadata` and
  `MALFORMED`, and `fetches` if the URL form changed.
- `update_self` installs another form: update `crossover_urls`.
- Then move the sync commit above to the commit you checked.

## Scope, bounds, assumptions

- Verified: every URL of the sweep's grammar against every accepted URL (exhaustive within that grammar); every
  kind of program beside the crossover entry; 4000 spliced URLs and 400 generated installs per run (sampled, derandomized), through the real `repository` and
  `remove_old_tool` on real folders.
- Assumed: uv and pipx keep their venvs in one folder, so `here.parent / "agent-sync"` is the entry `pipx uninstall
  agent-sync` removes; a folder holds one manager's record; a uv launcher names its tool's Python by the same path as
  its realpath; the query of a git URL never chooses the repository; GitHub's naming rules as above.
- Not covered: `pipx uninstall` itself (faked), programs the old receipt doesn't list, the `guarded` call in
  `cli.py`, and races with a uv or pipx running at the same time.
- `.claude/` is ignored by this repo's `.gitignore`; this skill was added with `git add -f`. Keep it tracked when you
  edit it.
