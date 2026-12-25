# Changelog

## 0.17.1 (2026-12-25)

**A demo in the README**

- The README, on GitHub and on PyPI, now starts with a short demo: a dry run, a real run, and skill suggestions for a
  project. Nothing changes in how agent-sync works.

## 0.17.0 (2026-12-22)

**Warnings that last, a quieter run, and safer files**

- Warnings no longer vanish when the log does. Disk cleaners clear `~/Library/Logs`, and agent-sync used to read
  its warnings back from the log, so after a cleanup `agent-sync pending` and `status` said there were none. Each run
  now keeps its warnings and problems in `last-run.json` in agent-sync's state folder. `status` and `pending` say
  plainly when the log is missing or no run has been recorded.
- A scheduled run that had problems now tells you, in the same window and Inbox message as warnings. Before, only
  warnings did, and a run that failed stayed silent. A clean run still says nothing.
- A run on screen is quieter: lines that mean nothing changed are counted on one line, and the run ends with one
  summary such as `3 updated · 1 warning · 0 problems · 42 s`. The log still keeps every line, now with how long each
  step took.
- The Desktop launcher on macOS has two more keys: `l` opens the log and `p` lists what is waiting for your choice.
- A question asked only once, such as whether to share memory, no longer holds a scheduled run for hours. It is
  asked after the run has finished.
- The Inbox gets only what you have not already answered in the window, and a question nobody answered is posted
  once, not on every run.
- An MCP server whose folder moved is repaired when the folder is named in an argument, such as
  `uv --directory <folder> run`, not only in the command.
- Each run brings an older version's launchd or systemd schedule up to date, as it already did on Windows. A
  scheduled run leaves this to the next run from a terminal or the launcher, because reloading launchd would stop it.
- Homebrew updates are no longer missed when `brew outdated` prints long warnings.
- Safer files: the schedule files, the launcher, the scheduled run's output file, the log and the run stamp are
  never written through a symlink, a package checkout is refreshed only when it is the package's own clone, log
  lines can't pose as other lines, and a relative `XDG_STATE_HOME` is ignored.

## 0.16.2 (2026-12-11)

**A plain answer when the Windows installer's prompt is declined**

- When Windows asks to let the Git or uv installer make changes and the answer is no, `install.ps1` now says so and
  asks you to run it again and click Yes, instead of showing winget's error number.

## 0.16.1 (2026-12-11)

**A launcher that is running keeps working while it is updated**

- A run can update the Desktop launcher that started it. On macOS the new launcher now replaces the old one under
  its name instead of overwriting it, so the running launcher finishes as it began. Before, a new version that wrote
  the launcher differently could make the running one read mixed lines once.

## 0.16.0 (2026-12-11)

**Windows works like the Mac**

Every change below is for Windows. On macOS two small things change: the help says the launcher also works on
Windows, and `agent-sync config` says so when the editor in `EDITOR` can't start, instead of stopping with an error.

- The windows that ask for approval look like Windows' own: sharp on scaled screens, in the system font, with a
  heading like the macOS alert's, sized to what they show. Esc closes one, which keeps everything for now.
- A window waits up to 12 hours for an answer, as on macOS. Task Scheduler used to stop the run, and the window,
  after 2 hours. Each run now brings an older version's task up to date.
- The double-click **Agent Upkeep** launcher works on Windows: `Agent Upkeep.cmd` on the Desktop, even where OneDrive
  has moved it.
- A run as administrator no longer locks agent-sync out of its own folders. With Python 3.13 and later, a private
  folder made by a program run as administrator could only be opened by administrators, so every later run,
  the scheduled one too, stopped at once. agent-sync's folders now take the profile folder's permissions, as the
  docs said. A run that meets a folder locked this way says how to fix it: one `icacls` command as administrator.
- npm tools get updates within their major version. The lookup always failed on Windows, because npm runs through
  cmd.exe there and agent-sync refused the `^` in it.
- An MCP server started by `npx.cmd` gets its pinned package updated, as one started by `npx` does.
- Removing a package checkout works. Git makes its files read-only, which Windows refuses to delete.
- With no `EDITOR` set, `agent-sync config` opens the settings in Notepad, and a command typed in the wizard keeps
  the backslashes of a Windows path.

## 0.15.1 (2026-12-10)

**Python 3.15**

- agent-sync is tested on Python 3.11 through 3.15, and the Homebrew formula now installs it with Python 3.15.
- The Homebrew install line is one command: `brew install kasakir-ai/tap/agent-sync` adds the tap and trusts the
  formula. After it, the short name works, as in `brew upgrade agent-sync`.

## 0.15.0 (2026-12-09)

**Quieter, faster runs**

- Plugins that ship inside an app are left for that app to update. A run no longer reports them as failures.
- An agent counts as installed only when its program is on your PATH or its app is on the computer. A leftover
  settings folder does not.
- A step that has to reach the network tries once more. If it still fails, the log warns, and that step is a
  problem only after it fails on three runs in a row. A success clears the count. Anything else stays a problem
  the first time.
- A duplicate skill or plugin you have acknowledged stays a note until a source is added or removed. A new version number does
  not bring the warning back.
- A run records that it finished and releases its lock before it asks. The answer is saved for the next run.
  A second window does not open while one is still open. A run in a terminal still waits for the answer.
- A new backup of a program replaces older backups of that same file. Notes and settings keep every copy, still
  within 30 days and 500 MiB.
- Runs no longer stall for two minutes when Codex's plugin list never answers. agent-sync asks each Codex
  marketplace on its own and waits at most 10 seconds for each. One that does not answer gets a note in the log,
  and the others still count.

## 0.14.0 (2026-12-08)

**Security fixes**

- `agent-sync skill install` waits for a running upkeep: it stops with a message when another agent-sync run
  holds the lock, so an hourly run can't undo a skill it is installing.
- The schedule files keep odd characters in paths literal: the launchd plist escapes every value, and the
  systemd units quote each word and double `%` (and `$` in the command line).
- Plannotator Inbox notices show names, descriptions and warnings as plain text: code fences (```` ``` ````,
  `~~~`) and `:::` in them can no longer open a block or fake a runnable command.
- A skill package's agents and Cursor plugin manifest are read only when they are real files inside the package:
  a link, or a path that leads out of the package, is skipped with a warning.
- A skill package's skills are looked for only inside the package: a `skills` folder that is a link, and links
  that lead out of the package, are not followed, so a package can't send upkeep through the whole disk.
- The `skills` CLI runs its newest release once that release is 2 days old, the wait every other update has. It
  used to run `skills@latest`, so a bad release reached every agent within the hour. The default `skills_cli` is
  now `"skills"`, and `"skills@latest"` means the same; a version you pin runs as given. When npm can't be asked,
  a run uses the release it used last, or skips the skill steps when there is none. That release is noted in
  agent-sync's state folder, which is not copied into your backups.
- Codex's own version of a plugin from another marketplace is installed only once you approve it, under the key
  `plugin:codex:<old plugin>@<new plugin>`. It used to be installed first and checked afterwards; plugins can bring
  hooks and MCP servers. A dry run only says it would try it. When one fails its check and can't be removed again,
  a warning names the plugin left installed.


**Exact duplicates are removed**

- Upkeep removes a loose skill folder when a plugin's skill, a package install or a built-in skill has the same
  files, every agent that loads it still loads an identical copy, and none would load a different copy in its
  place. It backs the folder up first and logs it. A dry run says what it would remove, and `agent-sync inventory`
  lists it.
- A settings file that lists one MCP server twice with the same entry keeps the first and loses the rest, after a
  backup.
- The MCP mirror no longer adds a server under a second name when the agent's settings already have the same entry,
  so the removal above doesn't repeat every run. This includes GitHub Copilot CLI and Antigravity, whose settings
  store entries in their own shape, and no "needs ... set" warning is given for a server already there.
- Copies that differ, copies in a skills folder that is a link, skills in the source agent's folder, the source
  agent's MCP settings, names in `allow_duplicate_skills` and keys in `keep_installed` stay, with a warning as
  before.
- These removals are off until you choose. The first run after the update asks once, titled "agent-sync: remove
  exact duplicate skills?", in the terminal or a window, with a short note on what is removed. Turn on saves
  `fix_duplicates = true`; Leave it off saves `false`, and neither is asked again. Setting `fix_duplicates`
  yourself means no question.
- When nobody answers (no terminal or window, or it was closed), nothing is removed, the run ends with a warning
  that the removals wait for your choice, and the Plannotator Inbox gets the question with Turn on and Leave it
  off buttons (`agent-sync pending --approve setting:fix_duplicates`, or `--keep`). The next run asks again.
  `agent-sync inventory` also says the removals wait for your answer.

**pipx 1.19.3**

- pipx 1.19.3 and later won't update a tool whose Python another account can change, such as the python.org
  installer's Python on macOS. A run now names the folder pipx objects to and the command that fixes it:
  `pipx reinstall --python <that Python> kasakir-agent-sync`, with a Python only you can change.
- A pipx copy from git updates on the Python pipx recorded for it, as a copy from PyPI does. It used to move to
  pipx's own Python, which undid that reinstall.

**Fixes**

- A settings comparison that cannot run now fails its step (`FAIL settings review`) and the run exits with 1. It
  used to log a warning and still report "no problems".
- A Codex plugin whose catalog version drops a trailing zero (`1.2` for `1.2.0`) is no longer called older than
  the installed one.

**Removed**

- The `plugin_skills` setting, retired in 0.7.0, is now an unknown setting like any other, so a run stops until
  you delete it from your settings file. Leftover plugin skill copies from before 0.7.0 are treated as ordinary
  agent-sync copies.
- Instruction files no longer have the `<!-- agent-sync: begin -->` block that releases before 0.7.0 wrote
  stripped out. Any such block left in a file is now read as your own text. `agent-sync review` used to erase
  your text between those markers in a rule; it keeps it now.
- Undated notification records from before 0.9 are dropped instead of being dated, and the old `conflicts` entry
  in the instructions record is no longer read.

## 0.13.0 (2026-12-05)

**Plannotator updates**

- Each run updates Plannotator with its own updater, `plannotator update`, when it is installed. It follows
  `update_clis`: `true` covers it, and a list covers it when it includes `"plannotator"`. `plannotator` in
  `[cli_commands]` replaces the command. agent-sync does not install Plannotator.

**GitHub Copilot CLI**

- agent-sync can keep GitHub Copilot CLI in step with your other agents. Add `"copilot"` to `agents`. It gets your
  skills, subagents, MCP servers, model roles and, if you opt in, the shared instructions and memory index.
  `copilot` in `[agent_models]` picks its subagents' model. Empty means Copilot CLI's own model.
- `agent-sync setup` can install GitHub Copilot CLI on macOS, Linux and Windows, and each run keeps it updated.
- The `copilot` command VS Code adds, which only offers to install the CLI, doesn't count as GitHub Copilot CLI.
- Copilot CLI gets no status line: its status line is still an experimental feature.

## 0.12.0 (2026-12-02)

**Grok Build**

- agent-sync can keep Grok Build in step with your other agents. Add `"grok"` to `agents`. It gets your skills,
  subagents, MCP servers, model roles, the status line and, if you opt in, the shared instructions and memory index.
  `grok` in `[agent_models]` picks its subagents' model. Empty means Grok Build's own model.
- `agent-sync setup` can install the Grok Build CLI on macOS, Linux and Windows, and each run keeps it updated.

## 0.11.3 (2026-11-30)

**Documents brought up to date**

- The README and every page in `docs/` were checked against the code and rewritten to be shorter, with clear
  sections. Corrections include the backup limits, what `update_global_tools = true` updates, the Windows paths
  and dialogs, the full `[agent_models]` keys and the catalog's counts.
- `docs/windows-port.md` is gone: the port is finished. Its user-facing notes are in `docs/install.md`.
- `scripts/check_docs.py` checks the documents against the code: every command, flag and setting they name, every
  default in a settings table, the key numbers (run interval, release wait, backup limits), and every link and
  heading. The test suite runs it.
- CI asks that a pull request changing `agent_sync/` also update a document or the changelog, or say "No
  user-visible change" in its description.
- A daily check fails when the README on `main` differs from the one PyPI shows, because PyPI takes a new README
  only with a release.

## 0.11.2 (2026-11-30)

**Windows fixes from a review of the port, and release files to download**

- On Windows, agent-sync no longer runs a program from the folder you start it in. Windows looks there before
  PATH, so a `git.exe` in that folder would run in place of the real one. A planted `agent-sync.exe` could even
  end up in the scheduled task. Every program lookup now goes through one function that refuses the current folder,
  on Python 3.11 too.
- On Windows, the status line no longer fails when Claude Code, Cursor or Antigravity reads it. Python wrote to the
  pipe in the ANSI code page, which has no `│`. agent-sync's own output is UTF-8 too.
- On Windows, a skill that `npx skills` linked with a junction is backed up as a link. Before, the backup failed and
  stopped the step. A run never walks through that link when it drops unchanged backup copies, and a restore can
  put a folder link back over another one. Without Developer Mode, putting a folder link back makes a junction.
- On Windows, `agent-sync setup` finds Git and Node right after winget installs them. Before, it said they were
  still missing, and the Gemini CLI install after Node failed.
- On Windows, a plugin or skill id with `\` or a drive (`C:name`) is refused, as one with `/` is everywhere.
- `install.ps1` installs uv with winget, which checks the download's SHA-256, when winget is there. It keeps the
  machine's PATH ahead of yours and keeps this window's own PATH entries. If the install stops partway, it still
  puts back the programs it set aside.
- Each GitHub release now has the wheel and source archive that went to PyPI, and a `SHA256SUMS` file. agent-sync
  has no DMG or other per-system file: Homebrew, PyPI and `install.ps1` install it everywhere.
- The release workflow no longer makes the GitHub release. After a tag's workflow run passes, the maintainer runs
  `python scripts/release.py publish vX.Y.Z` on macOS, Linux or Windows, and the release comes from their account.

## 0.11.1 (2026-11-29)

**Pinned uv tools on Windows, and Homebrew on release day**

- Each release now moves the Homebrew formula (`kasakir-ai/tap/agent-sync`) to itself once it is on PyPI, after
  the new formula builds and passes its test on macOS. `brew upgrade` gets a release the day it comes out.
- On Windows, upkeep upgrades a uv tool installed at a pinned version (`uv tool install name==1.0`), as it does
  on macOS and Linux. It looked for the tool's Python only where macOS and Linux keep it, and left the tool for a
  manual upgrade.

## 0.11.0 (2026-11-29)

**On PyPI as kasakir-agent-sync**

- agent-sync is on PyPI as `kasakir-agent-sync` (`agent-sync` there is another project). The commands are still
  `agent-sync` and `agent-sync-statusline`. Install it with `uv tool install kasakir-agent-sync` or
  `pipx install kasakir-agent-sync`, and it updates itself with `uv tool upgrade` or `pipx upgrade`. `install.ps1`
  installs it from PyPI too.
- Existing installs keep updating as before: Homebrew from the tap, and a copy installed from git to the newest
  release's git tag. pipx and uv name an install after its package, so a copy from git moves to the name
  `kasakir-agent-sync` with its update to this release. The run after the update removes the old entry,
  `agent-sync`, from `uv tool list` or `pipx list`.
- A copy installed with `uv tool install` from git can't make that move by itself: uv won't give the new name the
  programs the old entry owns, and the update fails on every run. On Windows, run `install.ps1` again (it works
  while agent-sync runs). On macOS and Linux, run `uv tool install --force kasakir-agent-sync` once, while no
  agent-sync program runs. The next run removes the old entry. A copy from pipx or pip moves by itself.
- With uv or pipx in `update_global_tools`, upkeep leaves agent-sync to update itself. Before, it also looked up
  a copy from git on PyPI under `agent-sync`, the other project, and said it needed a manual upgrade.

**A security check, and JSON output**

- `agent-sync audit` checks every skill and MCP server your agents load. It finds credentials written out in
  full, scripts run straight from a download (`curl | sh`, PowerShell's `irm | iex`) and links that lead out of a
  skill's folder. It also finds skill text that names `~/.ssh`, `~/.aws`, `id_rsa`, `/etc/shadow` or the
  keychain. It applies the catalog's rules too: broad shell access in `allowed-tools`, commands run when a skill
  loads, `npx ...@latest`, `--yes` and instructions fetched at runtime. A finding names the kind of credential,
  never its value. The command exits 1 when it finds something.
- `agent-sync status`, `inventory` and `pending` print JSON with `--json`, as `audit` and `skill` do.
- The catalog review applies the same rules as `audit`. It no longer mistakes a JavaScript template string such
  as `` `Hello, ${name}!` `` for a command run on load. It no longer flags `@latest new` and `init`, which start
  a new project the way `create-*` does, or `npx --yes` before an exact version, which only accepts that download.
- Output from the commands agent-sync runs is read as UTF-8, and bytes that aren't UTF-8 are replaced. Before, a
  character the system's default encoding couldn't decode stopped the step.

**Windows support**

- agent-sync starts on Windows. `status`, `pending`, `inventory`, `audit`, `review --list` and `skill` work there.
  The plan is in [docs/windows-port.md](https://github.com/Kasakir-AI/agent-sync/blob/v0.11.1/docs/windows-port.md).
- `agent-sync run` works on Windows, and `run --dry-run` shows everything a run would do and changes nothing.
- `agent-sync install` on Windows schedules the upkeep in Task Scheduler, hourly and two minutes after you log in,
  and `uninstall` removes it. The run opens no window.
- On Windows, a run's questions (what may be removed, new warnings, whether to share memory) are asked in the
  terminal when you run it there, and in a desktop dialog when the schedule runs it.
- Install on Windows with `irm https://raw.githubusercontent.com/Kasakir-AI/agent-sync/main/install.ps1 | iex`. It
  installs git, uv and agent-sync, then runs `agent-sync setup`. agent-sync then updates itself with uv, also while
  it runs.
- `agent-sync setup` on Windows installs each agent with its vendor's PowerShell installer (Claude Code, Codex,
  Cursor, Antigravity; Gemini CLI with npm), and git and Node with winget. `agent-sync agents` finds the agents
  there, Antigravity's desktop app included.
- On Windows a junction counts as a link: backups, cleanup and skill copies skip it, never go into it and never
  delete what it leads to. A link's target is read without the `\\?\` prefix Windows can store.
- On Windows, writing a settings file waits briefly when another program (a virus scanner, the search indexer) has
  it open for a moment, instead of failing.
- On Windows, the status line agent-sync sets up reads the same in Git Bash, PowerShell and cmd.
- Backups keep the drive of a file outside your home folder (`_outside/C/...`), so files of one name on two
  drives stay apart.
- Every text file agent-sync reads or writes is UTF-8 with `\n` line endings. On Windows they used the console
  code page (cp1252) and `\r\n`, so a note with an em dash or an emoji couldn't be read.
- Paths in your home folder are shown with `/` on every system (`~/.claude/CLAUDE.md`), and the paths a review
  choice names match on every system.
- An MCP server whose stale copy names a Windows path (`C:\...`) is found and repaired as on macOS and Linux, and
  one started by `node.exe` is never taken for the server's own program.
- On Windows, an MCP server run from a global npm package is updated with its package. npm's `.cmd` for the
  program is read for the file it runs, as a link is followed on macOS and Linux.
- An MCP server run from a uv tool is updated on Windows, and wherever `UV_TOOL_DIR` or `XDG_DATA_HOME` puts uv's
  tools: agent-sync asks uv for its tools and their programs instead of looking in `~/.local/share/uv/tools`.
  agent-sync installed with uv in such a folder updates itself too.
- A settings file saved with a UTF-8 byte order mark (Notepad, Windows PowerShell 5's `Out-File`) is read instead
  of reported as broken. agent-sync leaves the mark alone in a file it has nothing to change in, and writes a
  file it changes without one.
- agent-sync installed from git never updates itself to an older release. A copy newer than the newest tag (from
  main after a release raised the version, before the tag was pushed) stays as it is.
- On Windows, agent-sync updates itself with uv 0.10.10 and later while it runs, as the hourly task and the status
  line do. `uv tool install --force` now rebuilds the tool's folder, which fails on the running program and left
  agent-sync unable to start; it updates with `--upgrade` instead, and so does `install.ps1`.

## 0.10.1 (2026-11-28)

**A stricter skill catalog**

- Ten more skills are out of the catalog: ones that run a tool at its unpinned newest version against your
  project (`npx auth@latest migrate`, `npx clerk@latest init`, `eas-cli@latest`), skip a tool's own prompt with
  `--yes`, run an unpinned MCP server on every edit, update skills on their own, or fetch more instructions at
  runtime. The catalog now has 130+ skills for 80+ technologies; `catalog/excluded.toml` lists all 51 left out and
  why.
- The README says exactly what was left out, and that skills may still run your project's own pinned tools.
- The catalog's own skills follow the same rule: the SolidJS skill now names a checked scaffolder version
  instead of `@latest`.

## 0.10.0 (2026-11-28)

**A skill catalog, restoring backups, and a shorter README**

- `agent-sync skill suggest` looks at the project you're in (its `package.json`, `pyproject.toml`, `Cargo.toml`,
  `go.mod`, `Gemfile`, `composer.json`, a `Dockerfile` and more) and suggests skills for the technologies it uses,
  with the reason for each. `--install` asks which to install; `--install --all` installs them all.
- `agent-sync skill install <name>` installs a skill from the catalog: 140+ skills for 80+ technologies. Skills
  from other makers, such as Angular, Vercel, Cloudflare, Expo and Stripe, install from their own repositories.
  Every skill was read before it was listed and is pinned to that commit, so what you install is what was read.
  41 were left out (paid-service steering, installing other skills on their own, commands run without asking,
  unsafe or broken advice); `catalog/excluded.toml` lists each with its reason.
- `skill install` never replaces a skill of yours with the same name without asking, and backs it up first. `skill list
  <words>` searches the catalog. Skills install into the project; `--global` installs them for every project.
- The catalog's own skills live in [Kasakir-AI/agent-sync-skills](https://github.com/Kasakir-AI/agent-sync-skills).
- `agent-sync restore` lists your backups, and `agent-sync restore <backup>` puts its files back after showing
  you what changes. The files it replaces are backed up first, so a restore can be undone the same way.
- The README is shorter. The details moved to pages under `docs/`.

## 0.9.9 (2026-11-28)

**Package installs keep your own skills; MCP copies follow a moved folder**

- Installing or updating skills no longer replaces a skill the package didn't install, such as one you wrote. Upkeep
  saves the other skill folders first, and afterwards puts back each one that was replaced, even when the install
  failed partway. Then it asks whether the package's version should replace yours. Until you approve, later runs
  leave that skill out, and choosing Keep leaves it out for good.
- When you move a folder an MCP server runs from (a checkout, for example), copies of the server in other tools that
  still name the old place now point at the new one, including settings that name the folder itself. Before, they
  stayed broken until you fixed them in review. Paths that still exist, such as a log file, stay for review.

## 0.9.8 (2026-11-27)

**Security and safety fixes from a full review**

- Upgrades never swap in a stranger's package of the same name. Upkeep now leaves alone a pipx tool installed with
  its own pip arguments (such as a private index) or injected packages, a uv tool whose receipt names a git, folder or
  index source or can't be read, and a global npm tool at a version the npm registry never published (installed from
  git, a tarball or a fork).
- MCP servers with a credential in their arguments or URL are no longer copied to other tools. The review page hides
  credential values and won't copy such a server. Choosing a server with a different address in review no longer
  carries the old address's headers, such as an Authorization token, to the new one.
- Rules copied in review leave out text marked private. The shared memory index lists only notes that are shared.
- Turning memory sharing off (`mirror_memory = false`) now removes the shared index and the copies upkeep made
  (backed up). A copy you edited stays until you approve removing it.
- Package agents carry an agent-sync mark. A same-name agent without the mark, or one you edited, is replaced only
  after you approve. Skill names that could act as command options are skipped, and so are internal skills when
  upkeep names a package's skills itself.
- A crashed run no longer blocks the next ones for two hours. Replacing a mirrored skill keeps the old copy until the
  new one is in place. Large backups are pruned before small ones, so one big program backup no longer pushes out the
  rest.
- agent-sync's state files, the log and the scheduled run's output are readable only by you.

## 0.9.7 (2026-11-27)

**Linked npm tools are never "upgraded" to a stranger's package**

- A global npm tool linked to a local folder (`npm link` or `npm install -g ./folder`) isn't from the npm registry,
  but `npm outdated` still compares it with whatever registry package has the same name. Upkeep then offered to
  "upgrade" it, which would have replaced it with someone else's code. Linked tools are now left alone.

## 0.9.6 (2026-11-27)

**npm release dates work again with npm 12**

- npm 12 returns `npm view --json` answers inside a list. agent-sync didn't read that shape, so every npm global tool
  "waited" with "its release time could not be looked up" and never upgraded. It reads both shapes now.

## 0.9.5 (2026-11-26)

**Fixes from a review of earlier releases**

- Instructions: every note in nested installer blocks stays in the file where the installer wrote it. A rewording of
  one repeated instruction is held for review instead of reaching the other agents' files.
- `agent-sync pending` lists only warnings the latest run still gives, so a warning about something already resolved
  (such as instructions that were on hold) no longer lingers. A warning stays while a failed check could not repeat it.
- Upgrades: uv tools keep their extras and additional dependencies, a suffixed pipx tool upgrades in its own
  environment, and Python tools get releases that support their interpreter. A tool whose interpreter version can't
  be read still upgrades as before. A uv tool installed with a version range or excluded dependencies is left for
  you to upgrade, since uv would refuse or drop them. Requests to stay on the installed major version hold even when automatic major
  upgrades are on.
- Gemini CLI and Antigravity keep the formatting of multiline subagent descriptions.
- MCP: endpoint addresses are never taken for version numbers, and copies whose only sign of age is a missing folder
  are left for review instead of being replaced.
- Skills: a file or folder in a skill's place gets a warning, and the other skills still mirror.
- Review: you can save a Check once choice that only confirms lines you want to keep.

## 0.9.4 (2026-11-26)

**The scheduler's output file stays small**

- On macOS, launchd writes the scheduled run's own output to `launchd.out` in the state folder. Nothing trimmed it.
  Each run now cuts it to its newest 256 KiB, from a whole line, once it passes 1 MiB. Normal runs log to
  `agent-sync.log` and leave it empty, so this only matters after a crash.

## 0.9.3 (2026-11-26)

**Clearer skipped runs, and review keeps what the mirror needs**

- `agent-sync run` without `--force` skips when the last run was under 20 hours ago. It now says so even when no
  terminal is attached, for example when a script or another agent runs it. Only the schedule's own runs stay quiet.
- Saving a choice in `agent-sync review` kept the record of each file's own sections but dropped the record of lines
  that had moved into them. On the next run, a line that had just moved into a section (such as Plannotator's
  block) was reported as deleted. Review now keeps both.

## 0.9.2 (2026-11-26)

**Each tool reads installer notes once, and review line counts match**

- `agent-sync review` skips lines that are only an HTML comment, such as the `imported-from` note,
  when it compares copies, but it still counted them in each copy's length. Two
  copies with the same text could show different line counts next to "No text differences". The count now
  leaves those lines out, the same way the comparison does.
- A block another installer writes into an instruction file between matching `<!-- name:start -->` and
  `<!-- name:end -->` lines, such as Plannotator's Inbox note, now stays in that file. Before, agent-sync copied it
  into every other tool too, so a tool that already gets the note from its installer read it twice. Review skips
  these blocks, and the first run after upgrading treats them as moved, not deleted.

## 0.9.1 (2026-11-25)

**Upgrades that can't surprise you with breaking changes**

- MCP server programs, global tools (`update_global_tools`), git, Node and npm now get the same protection as
  pinned MCP packages. Upkeep moves each one to the newest release in the major version you have installed, once that release
  is at least 2 days old. Before, they jumped straight to the newest release the day it came out.
- A new major version can include breaking changes, so upkeep asks first, the same way it asks before removing
  something. Approve it and the next run installs it. Keep it and you stay on your major version until an even
  newer one comes out (or keep `upgrade:<manager>:<package>` to stay for good).
- `global_major_updates = true` installs new major versions without asking, still after 2 days.
- Homebrew upgrades have no 2-day wait, because Homebrew reviews each release before publishing it. A new major
  version still needs your approval.
- pipx and uv tools are checked against PyPI and reinstalled at an exact version, in place of `pipx upgrade-all`
  and `uv tool upgrade --all`. A pipx tool installed from a URL or a folder is left alone.
- A dry run now looks the versions up and lists each upgrade it would install and each question it would ask.
- When a version or release time can't be looked up, that package waits for the next run.

## 0.9.0 (2026-11-25)

Every agent gets the right version of each plugin, skill and MCP server. Upkeep keeps your setup current, backs up
your files before it changes them, and asks your approval before removing installed items.

**Loaded once, in each tool's own version**

- `agent-sync inventory` lists, for each enabled agent, the plugins it loads (version, which tool each was made
  for), its MCP servers (from its settings or from a plugin, with pinned package versions and newer ones), the
  number of skills it loads, and every problem found. It changes nothing.
- Codex online-catalog plugins now count: Codex loads them, so their skills and MCP servers are checked for
  duplicates. Antigravity plugins and Gemini CLI extensions count too. Claude Code plugin skill directories
  and their `SKILL.md` files must both resolve inside the plugin. Shared skill removal requires each reader
  to load an identical copy elsewhere, including Codex when the shared copy is disabled there.
- An MCP server a tool's settings list and one of its plugins also brings is loaded twice. When the settings
  entry is an exact copy, upkeep asks you to approve removing it. Otherwise it warns. The source tool's settings
  are never changed this way, because the other tools copy from them.
- A plugin installed twice in one tool, from two catalogs, is reported. When you have a choice waiting, the skill
  duplicates for that plugin pair appear as information.
- Codex uses a plugin made for Codex in place of a Claude Code-format copy when the Codex one is not older and keeps
  every skill, MCP server, command, agent and hook invocation. Otherwise both stay and the run says why.

**Kept up to date**

- Every installed skill is updated, whichever repository it came from, not only the packages in `skill_packages`.
- Global skill updates read both named and Skills CLI 1.4.x update reports. For bulk updates or an unreadable
  update list, upkeep backs up every locked skill. Gemini CLI extension updates back up only eligible extension
  folders and discard unchanged copies.
- Antigravity plugins are reinstalled when its catalog has a newer version. A release never moves to a prerelease.
- Programs that MCP servers run are upgraded the way they were installed: Homebrew, npm, pipx or uv
  (`update_mcp_programs`). A program with its own updater runs it only when you list it in `program_updates`.
  Interpreters such as `python3` or `node` are never upgraded on an MCP server's behalf.
- A pinned package in an MCP server (`npx -y name@1.2.3`) moves to the newest release in the same major version
  once that release is at least 2 days old. `mcp_major_updates = true` allows new major versions.
  `keep_mcp_versions` holds a server's pin. A matching plugin suppresses a pin update only when the structured
  server settings match apart from the package version.
- npm itself is updated when it is installed globally. `update_global_tools` (off by default) also updates your
  other global npm, pipx and uv tools, and Homebrew packages when you list `"homebrew"`.
- Homebrew refreshes once per run instead of once per step.

**Instructions and memory**

- With `mirror_instructions = true`, every agent's instruction file contributes: a line added in any of them
  reaches the others, next to the lines around it. A rewording in the source tool's file reaches the others too.
- When another tool drops or rewords a shared line, the other tools keep it until you choose in `agent-sync review`.
  A shared line moved into a local, private, or memory section that did not already contain it stays in the other
  tools. Every source deletion pauses all instruction mirroring until you approve or keep the exact batch.
  Repeated lines count by occurrence. A missing or unreadable source holds instruction mirroring.
- Fenced code spreads as one block, including comments inside the fence. Repeated standalone lines spread too.
- Lines between `<!-- agent-sync: local -->` and `<!-- agent-sync: end local -->` stay in their file. So do lines
  between `<!-- agent-sync: private -->` and `<!-- agent-sync: end private -->`.
- Upkeep asks once whether to share Claude Code's memory when notes exist and another agent is enabled. You can
  answer in the terminal, a desktop window, or the Plannotator Inbox. Upkeep saves your answer as `mirror_memory`.
  If you choose to share, upkeep copies eligible notes to `~/.agents/memory/` and shares the index.
- Upkeep manages only the notes it recorded in its manifest. It skips symlinked copies. If Claude Code's memory
  folder goes away, upkeep backs up the instruction files and removes its index from them.
- Notes that mention credentials, tokens, keys, legal names or similar personal details stay in Claude Code. The run
  lists them. `private_memory` and `private: true` keep a note private. `share_memory` shares a flagged note. A note
  or an instruction line that contains a secret value, such as a token or a private key, never leaves its file.
- An MCP server copied to another tool no longer carries environment values that look like secrets. The run says
  which variable to set there.

**Safety**

- Upkeep backs up originals and keeps copies whose contents or permissions changed. It backs up the resolved
  executable and its dedicated install folder when a listed standalone MCP updater runs. Backups expire after
  30 days (`backup_days`). A 500 MiB size limit
  (`backup_max_mb`) removes older agent-sync folders first and protects the current run.
- Cleanup runs even when upkeep is skipped, offline, or fails. It removes obsolete package checkouts and expires
  warning acknowledgements and Inbox notification records after 30 days. A dry run lists what it would clean up.
  `agent-sync status` shows backup size, folder count, and limits.
- Nothing you or another program installed is removed until you approve it. A scheduled run asks in a macOS window
  where you pick what may go. In a terminal it asks yes or no. Your Plannotator Inbox gets buttons to approve or
  keep each removal, when Plannotator is installed. `agent-sync pending` lists what waits and takes
  `--approve`, `--keep` and `--ack`. `keep_installed` keeps an item for good. A completed step expires approvals
  for items it confirms are gone. MCP duplicate approvals expire per settings file.
- New warnings appear in a macOS alert that stays until you click **OK**, and in the Inbox. A warning you
  acknowledge stays quiet for 30 days unless it changes. `notify = false` turns off desktop windows and Inbox
  messages.
- Unknown keys in config tables fail with an error. Each `[[extra_steps]]` entry accepts `name`, `command`, and
  `timeout`. Put top-level settings above the first table.
- Settings files are written through one checked writer. When Claude Code or another tool changes a file while a run
  updates it, the run plans the change again from the new contents instead of overwriting them. New MCP settings
  files are readable only by you.
- One failed step no longer stops the rest of the run.
- Upkeep warns and skips MCP settings files with a non-object root or server table. Plugin MCP files and skill
  definitions must resolve inside the plugin folder.

**Status line**

- `agent-sync-statusline` draws one status line for Claude Code, Cursor CLI and Antigravity: the model and mode,
  the 5-hour and weekly limits with their reset times, the context left, the cost, and running agents and tasks.
  It uses one line when the terminal is wide and wraps between parts on narrow terminals.
- Upkeep sets it up in those tools and sets Codex's built-in status items (`status_line`, on by default).
  Replacing a status line of your own needs your approval. Gemini CLI has no custom status line.

## 0.8.1 (2026-11-25)

- A package agent whose description spans several lines (`description: >` or `|`) keeps that description in
  its Gemini CLI and Antigravity copies. Before, those copies got an empty description.
- The README says which skills reach Codex and Cursor when Gemini CLI is the source.

## 0.8.0 (2026-11-25)

- Keep any selection of Claude Code, Codex, Cursor, Gemini CLI, and Antigravity in step. Existing settings still
  use the first three by default.
- Run `agent-sync agents` to see which agents are installed and add them. Use `agents add`, `agents remove`,
  or the **Agents** section in `agent-sync config` to change the list. Removing an agent keeps its files.
- Setup offers to add installed agents and installs missing enabled CLIs. Review shows shared settings once
  with the names of the enabled agents that use them.
- On a Google AI Pro or other Google One plan, add `antigravity`: Google replaced Gemini CLI with the Antigravity CLI
  (`agy`) for those plans. Antigravity and Gemini CLI share `~/.gemini/GEMINI.md`, so it is written once.
- An empty MCP settings file (Antigravity creates one) counts as having no servers instead of stopping the MCP step.

## 0.7.1 (2026-11-24)

- A shared instruction you reword in Codex's `AGENTS.md` (or that Codex rewords when it remembers something) is no
  longer put back to the source's wording by the next run. It is kept, and the run warns until `CLAUDE.md` has the
  same wording, so the other tools get it too. Changes made in the source still reach every tool.
- The review page recommends the version that reworded a shared line since the last sync, instead of deciding by
  file dates. An agent-sync copy never wins over your own edits this way.
- Copies of an MCP server an app rewrites on its updates, such as Codex's `node_repl`, follow its newest version.
  They used to be replaced only when the old version's folder was gone; now a copy that differs only in an older
  app version (a versioned folder in a path, or a setting named like `APP_VERSION`) is brought up to date too, and
  the review recommends the newest. Other differences, such as addresses, are left for you to choose.
- Each run upgrades git and Node when Homebrew installed them and a newer version is out, next to the CLIs.

## 0.7.0 (2026-11-24)

New: no tool loads a skill twice, stale MCP server copies are replaced, and mirrored instructions are merged
instead of repeated.

- Skills inside Claude Code plugins are no longer copied to Codex and Cursor. Cursor loads them from Claude Code
  itself, so the copy made Cursor load each one twice. Copies made by earlier versions are removed. The
  `plugin_skills` setting is retired: while it is still set, a run says so. To give Codex a plugin's skills,
  install the plugin in Codex as well (`codex plugin list` shows what it offers).
- A skill is never copied where a tool already loads a skill of that name, and the run says which tool has it.
- An MCP server copy that points at files that no longer exist is replaced with the working version when every
  working copy agrees, and the original is backed up. This happens when an app updates a server it owns, such as
  Codex's `node_repl`, while the copies in the other tools keep the old folder. Only a missing program or a path
  whose folder is gone counts, so a log file a server has not created yet does not. The review page marks such a
  copy stale and never recommends it.
- Mirrored global instructions are merged into `AGENTS.md` (or `CLAUDE.md`) line by line instead of being added
  as a marked block below the file's own text. A file that already had most of the instructions by hand used to
  end up with each one twice. A line you delete from the source now leaves the other file too, and lines only
  that file has stay. A run folds an old block into the merged text.
- Updating an MCP server in `~/.claude.json` or Cursor's `mcp.json` changes only that server's lines. It used to
  rewrite every line with a non-ASCII character, such as a long dash.
- A run ends with what it did: how many files it changed, commands it ran, warnings and problems. Warnings used to
  be easy to miss.
- A copy installed from GitHub with pip or pipx updates itself to the newest release, not to whatever is on the
  main branch, so a change reaches it only once it is released.
- `agent-sync run` prints each step when you start it from a terminal, so `--echo` is only needed elsewhere. A
  run that is not due yet says when the last one was and how to run now.
- `agent-sync review --list` lists the settings that need a choice first. Settings that are the same in every
  tool fold into one line per kind.
- The review page opens short differences on the cards that need a choice, so you see what differs without a
  click. Tabs show how many settings each holds, and facts every version shares are said once per card. The
  Plugins tab shows what is installed and no longer offers to share plugin skills.

## 0.6.0 (2026-11-23)

New: the upkeep warns when a tool loads the same skill twice.

- Every upkeep checks the skills Claude Code, Codex and Cursor each load, from their skill folders and their
  plugins, and warns about any name a tool gets from two places. Each warning names the skills and where both
  copies come from, for example a pack installed both with the `skills` CLI and as a Codex plugin.
- Skills switched off in Codex and plugins switched off in Claude Code don't count. Skills you keep twice on
  purpose can go in the new `allow_duplicate_skills` setting (or in `agent-sync config`).
- When two packages in `skill_packages` ship a skill with the same name, the package listed first keeps it. The
  later package's copy is no longer installed, and one installed before is removed.
- A plugin skill is no longer copied to Codex and Cursor when both already load it from somewhere else. A copy
  that Codex switched off counts as not needed there.
- A plugin update that leaves a skill's files the same no longer copies the skill again on every run.

## 0.5.2 (2026-11-20)

- Applying global instructions clears the old mirrored block and keeps each tool's own notes.
- Skill helpers keep their executable permissions when review copies them.
- The next upkeep preserves skill notes and files kept during review.
- Rules scoped to particular files stay separate in review.

## 0.5.1 (2026-11-20)

- The upkeep no longer warns on every run about skills a plugin or installer made separately for each tool (for
  example a Claude Code version using `allowed-tools` next to a Codex version with `agents/openai.yaml`), or about a
  folder that is already the same. A folder you made by hand that differs is still reported.

## 0.5.0 (2026-11-20)

New: `agent-sync review`, to see how your settings differ between the tools and choose what to keep.

- `agent-sync review` compares settings across the tools in a local page. See the origin of each version, choose
  what to keep, and preview changes before applying them. The review backs up the files it replaces.
- `agent-sync review --list` prints the comparison in the terminal. `--no-open` prints the page's local URL.
- The upkeep log reports settings that differ or are missing. Press `r` in the Desktop launcher to review them.
- Keeping a version writes only the differences. Notes, lines and files that only one tool has are kept.
- Lines only one tool has are shown once under **Check once**, so old rules can't hide among a tool's own notes.
  After you check them, the setting counts as the same until a new line shows up.
- Skills a plugin or installer writes separately for each tool are shown as made for each tool and left alone.
  Plugin skill copies and MCP servers from Claude Code plugins are no longer shown as missing.
- Each card says in one sentence what differs. Review changes shows the exact lines each file gains or loses.
- The page fits a phone screen.
- A line you delete from the version you keep is removed from the other tools by default. The review remembers
  the version it last kept everywhere, so it can tell a deleted line from a tool's own note. A Keep / Remove switch
  on each line that only one tool has lets you decide yourself.

## 0.4.1 (2026-11-20)

Fixes in `agent-sync config`:

- A command typed with `~` (like the example `git -C ~/dotfiles pull --ff-only`) now runs: `~` becomes your home
  folder when you type it, and the wizard shows the full path before saving.
- A table name written in quotes is recognized, so removing an extra step no longer deletes that table.
- A multi-line note that ends in a quote mark no longer wipes the settings after it when edited.
- Emoji in notes and commands are saved as valid TOML instead of being refused.
- Changing the source tool in the settings file (`e`) now also switches the pstack roles file that `r` edits.
- Switching off the last plugin that is no longer installed is saved instead of being dropped.
- The extra-step time limit question now says what Enter means: 900 seconds (15 minutes).

And in the upkeep:

- Emoji in a skill package's agents or in an MCP server's settings are now written to Codex as valid TOML, so
  they can no longer leave a Codex agent file or `~/.codex/config.toml` unreadable.

## 0.4.0 (2026-11-19)

- agent-sync now updates itself as part of the upkeep, the way you installed it: `brew upgrade` for the Homebrew
  formula, `pipx upgrade`, or a fresh install from GitHub. `update_self = false` turns this off.
- The Desktop launcher stays put and up to date: with `launcher = true` (set by `install --launcher` and the new
  `agent-sync launcher`), every run puts "Agent Upkeep" back if it is missing and rewrites it when a new version
  changes it, right after agent-sync updates itself.
- The launcher runs the upkeep, then lets you press `s` to change the settings.
- `agent-sync uninstall` switches the launcher setting off, so the launcher stays gone.

## 0.3.0 (2026-11-19)

- `agent-sync config` (or `agent-sync settings`): change every setting by answering questions in the terminal,
  with an explanation and examples for each. It also changes the pstack model roles and opens your global
  instructions in your editor. Nothing is written until you save; saving keeps the comments in your settings
  file, leaves the old file as `config.toml.bak`, and offers a dry run afterwards.
- Skills inside Claude Code plugins can be copied to Codex and Cursor: name the plugins in `plugin_skills`
  (opt-in, because most plugins only make sense in Claude Code). A copy goes away when you take the plugin off
  the list or uninstall it. `agent-sync status` lists the installed plugins that have skills.
- A link in a skills folder that agent-sync didn't make is now left alone with a warning, instead of making the
  run fail.

## 0.2.0 (2026-11-19)

- `agent-sync setup` installs what is missing, after asking: Homebrew (on a Mac, with an administrator's
  password), git, Node, and Claude Code, Codex and Cursor Agent. They come from Homebrew when your account can
  use it, otherwise from each tool's official per-user installer. `--dry-run` lists what it would install;
  `[install_commands]` in the config replaces any install command.
- Codex installed with Homebrew (`codex` cask) is upgraded with Homebrew.
- The daily run notes a missing CLI and points to `agent-sync setup`.
- The Homebrew formula now brings Node along.

## 0.1.0 (2026-11-19)

First release.

- Skill packages installed and updated for Claude Code, Codex and Cursor from one shared copy (`skills` CLI).
- Package agents mirrored into each tool's format, with a model per tool; Cursor gets them as a local plugin.
- pstack model roles mirrored from the source tool.
- User-level MCP servers added to the tools that lack them (never deleted).
- Claude Code, Codex and Cursor Agent updated (Homebrew when installed that way).
- Plugin updates: Claude Code marketplaces and installed plugins, Cursor marketplaces you added.
- `agent-sync run --dry-run` shows every file and command a run would change, and changes nothing.
- Customization in the config: which CLIs to update, your own update command per CLI, and extra steps.
- Your own skills (not from a package) copied from the source tool to the others, marked so they follow the source.
- Skills a package stops shipping are uninstalled.
- Your own notes on package agents (`[agent_notes]`), and warnings for models you never want (`warn_models`).
- Global instructions mirrored on request: CLAUDE.md, Codex AGENTS.md (in a marked block) and a Cursor rule.
- Codex plugin marketplaces are refreshed along with the Claude Code and Cursor ones.
- Daily schedule on macOS (launchd) and Linux (systemd user timer): hourly and at login, works once every
  20 hours; a 7-day log; `install --launcher` adds a double-click launcher on the Mac Desktop.
- A misspelled setting is reported instead of ignored; Linux follows the XDG folders.
- A CLI installed by a Homebrew that another account owns is left alone (with a note) instead of failing or being
  reinstalled by its own updater; `brew update` only runs when a Homebrew copy will be upgraded.
- A dry run and `status` never start a CLI that has not run in this account yet (it would create its settings).
- The schedule and the launcher start the installed `agent-sync` command, so they keep working after upgrades.
- `agent-sync --version`.
