# Roadmap

## Open

- Ask to join Homebrew's main formula list, so `brew install agent-sync` works without the tap. Homebrew takes a
  project once it is 30 days old and well enough known (for a project its author submits, 225 GitHub stars).
- Repair MCP copies whose command names only the moved folder, such as `uv --directory <folder> run`.

## Done

[CHANGELOG.md](../CHANGELOG.md) has the details of each release.

| Release | Added |
| --- | --- |
| 0.16.2 | A plain answer when the Windows installer's prompt is declined |
| 0.16.1 | A Desktop launcher that is running keeps working while a run updates it |
| 0.16.0 | Windows works like the Mac: new pop-up windows, Desktop launcher, npm updates, runs as administrator |
| 0.15.1 | Python 3.15 |
| 0.15.0 | Quieter, faster runs |
| 0.14.0 | Exact duplicate skills and MCP entries removed (asks first), security fixes, less code |
| 0.13.0 | GitHub Copilot CLI, and Plannotator updates |
| 0.12.0 | Grok Build |
| 0.11.3 | Documents checked against the code, and a daily check that PyPI shows the current README |
| 0.11.2 | Windows fixes, and release files with checksums on each GitHub release |
| 0.11.1 | Homebrew formula updated on release day |
| 0.11.0 | Windows support. On PyPI as `kasakir-agent-sync`. `agent-sync audit`, and `--json` for `status`, `inventory` and `pending`. |
| 0.10.0 | The skill catalog (`agent-sync skill`), and `agent-sync restore` |
| 0.9.0 | `agent-sync inventory`. Updates for every skill, MCP program and pinned MCP package. Shared memory. Backups and approvals. The status line. |
| 0.6.0 to 0.8.1 | Gemini CLI and Antigravity, a choice of agents, checks for skills loaded twice |
| 0.5.0 | `agent-sync review` |
| 0.4.0 | agent-sync updates itself |
| 0.3.0 | `agent-sync config` |
| 0.2.0 | `agent-sync setup` |
| 0.1.0 | Skill packages and their subagents, your own skills, MCP servers, model roles, global instructions, CLI and plugin updates, dry runs, the macOS and Linux schedule |
