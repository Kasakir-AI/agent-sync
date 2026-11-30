# Memory and privacy

agent-sync can share Claude Code's memory notes with your other agents. Notes and instruction lines that look
private stay where they are.

## Choose whether to share memory

Claude Code keeps memory notes in `~/.claude/projects/<home>/memory/`. `<home>` is your home folder's path with each
character that is not a letter or digit changed to `-`, for example `-Users-you`.

When Claude Code has notes and another agent is enabled, upkeep asks once whether to share them, the way it asks
for [approvals](approvals-and-backups.md#how-you-are-asked). Until you answer, nothing is shared. You can also
answer from the terminal:

- `agent-sync pending --approve memory-sharing` shares the notes.
- `agent-sync pending --keep memory-sharing` keeps them in Claude Code.

Your answer is saved as `mirror_memory = true` or `false`. Set it yourself to skip the question.

## What sharing does

- Upkeep copies each shareable note to `~/.agents/memory/`, and adds an index of the shared notes to the other
  agents' instruction files.
- It manages only the copies it made, and asks before it replaces or removes a copy you edited.
- If you set `mirror_memory = false` later, upkeep removes the index and the copies it made, with a backup. A copy
  you edited waits for your approval.

## Which notes stay in Claude Code

| A note that | Stays in Claude Code | To share it anyway |
| --- | --- | --- |
| Contains a secret value | Always | Move the secret out of the note |
| Has `private: true` in its front matter | Always | Remove the line |
| Is listed in `private_memory` | Always | Remove it from the list |
| Mentions a sensitive topic | By default | Add its name to `share_memory` |

Each run lists the notes it kept and why. In `private_memory` and `share_memory`, name a note by its `name:` or
file name without `.md`.

**Secret values** are GitHub, Slack, and JSON web tokens, OpenAI, Anthropic, and Google API keys, AWS access keys,
private keys, and assignments such as `password = ...` or `api_key: ...` with a real value.

**Sensitive topics** are passwords, passphrases, credentials, access or API tokens, API keys, secret keys, private
keys, keychain items, sign-in or recovery codes, social security numbers, legal names, home addresses, phone numbers,
dates of birth, and bank or credit card details.

## What stays in an instruction file

These parts of a global instruction file are never copied:

- A line with a secret value. The run warns about it.
- Lines between `<!-- agent-sync: private -->` and `<!-- agent-sync: end private -->`.
- Lines between `<!-- agent-sync: local -->` and `<!-- agent-sync: end local -->`.
- An installer's block between matching `<!-- NAME:start -->` and `<!-- NAME:end -->` markers, such as Plannotator's
  Inbox block.
