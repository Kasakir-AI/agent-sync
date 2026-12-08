# Security

## Report a vulnerability

Report a vulnerability privately. Open the repository's **Security** tab on GitHub and choose **Report a
vulnerability**. Do not open a public issue for it.

## Supported versions

Fixes ship in the newest release only. agent-sync updates itself when a new version is out, unless you set `update_self = false`.
If you turned that off, update to the newest release before you report a problem.

## What to know

agent-sync runs on your own computer with your permissions.

- **Skill packages are code your agents follow.** A package in `skill_packages` installs for every agent you keep
  in step. List only packages you trust, and read what changed when they update.
- **The `skills` CLI follows its newest release once it is 2 days old.** That is the default, `skills_cli =
  "skills"` (`"skills@latest"` means the same). Pin a version, such as `"skills@1.9.0"`, to review updates first.
- **Updates stay within the major version you have.** This covers pinned MCP packages, the programs MCP servers
  run and global tools. A release must be at least 2 days old before agent-sync installs it, so a broken or
  compromised release does not reach every agent the hour it is published. Homebrew releases have no wait,
  because Homebrew reviews them. A new major version waits for your approval, unless you set `mcp_major_updates`
  or `global_major_updates`. `keep_mcp_versions` holds an MCP server's pinned version. Agent CLIs, Plannotator, and
  commands you set in `cli_commands` or `program_updates`, update through their own updaters, which choose the
  version without these limits.
- **agent-sync runs only the update commands you list.** It upgrades programs installed with Homebrew, npm, pipx
  or uv through those tools. For any other program, it runs only the command you put in `program_updates`, and it
  backs up the program first. A dry run runs none of these commands.
- **Secrets stay where they are.** An MCP server copied to another agent does not carry environment values that
  look like tokens or keys. A memory note or an instruction line that holds a secret value is not shared.
- **Memory is shared only when you agree.** A run asks before it shares Claude Code's memory, and saves your
  answer in `mirror_memory`. Notes about credentials or personal details stay in Claude Code unless you list them
  in `share_memory`. The other agents send their instructions to their own companies, so check what
  `mirror_memory` and `mirror_instructions` share.
- **Backups can hold tokens.** A run backs up each file before it changes it, in `~/.local/state/agent-sync/backups/`.
  Those files can hold settings that contain tokens. New backup folders and new MCP settings files are readable
  only by you.
- **A run asks before it removes what it did not install.** Removals, including lines removed from instructions, wait
  for your approval or a keep decision. Run `agent-sync pending` to see them.
