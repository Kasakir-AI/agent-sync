"""Which repository a recorded git source makes git fetch, from uv's, pip's and git's URL rules.

This is the reference that tests/formal/test_remove_old_tool.py holds agent_sync.tools.repository to. It parses a URL
into scheme, authority, port and path with urllib.parse and never calls or copies agent_sync code. What it rests on:

- uv writes a receipt's git source as scheme://host[:port]/path?query#fragment: no credentials, non-ASCII
  percent-encoded, the ref in the query (`?rev=v1`, `?tag=`, `?branch=`, `?subdirectory=`) and a commit in the
  fragment. An `@` in that path is part of the path: `git+file:///src/re@po@v1` is recorded as
  `file:///src/re@po?rev=v1` (seen with uv 0.10.3).
- pipx records the spec as typed. pip splits it with urlsplit, takes the text after the path's last `@` as the ref
  and refuses an empty one, and keeps the credentials, which name no other repository.
- The query and fragment never choose the repository: uv keeps the ref there, and git's HTTP transport adds
  /info/refs to the path, so a server can't tell repositories apart by query.
- GitHub names a repository /owner/name, with an optional .git, in ASCII letters, digits, `.`, `-` and `_`, without
  regard to case, over any transport. A GitHub URL that isn't one of those fetches nothing, so no install from it
  succeeds and no manager records it.
- Anywhere else the path is the repository, letter for letter: a server or file system can be case-sensitive and can
  hold `r` and `r.git` side by side.
"""
from __future__ import annotations

import re
from itertools import combinations
from urllib.parse import unquote, urlsplit

GITHUB = "github.com"
GITHUB_NAME = re.compile(r"[A-Za-z0-9._-]+")
DEFAULT_PORT = {"https": 443, "http": 80, "ssh": 22, "git": 9418, "file": None}

# What agent_sync.tools.repository treats as one repository and the rules above don't. Each one is a finding the
# check reports and expects to keep seeing; `relax` turns it on in `fetches` so a false removal it explains can be
# told from one it doesn't.
FINDINGS = {
    "case": "off GitHub, two paths that differ only in letter case are taken for one repository; casefold goes "
            "beyond ASCII, so agent-ſync (long s) and agent-sync are one too",
    "dot-git": "off GitHub, a path with and without a final .git is taken for one repository",
    "at-tail": "the text after a URL's last @ is dropped as a ref when it holds no /: in a uv receipt that is part of "
               "the path (file:///src/agent-sync@old), and in a URL with no path it is the host (https://h@evil)",
}
OURS = ("github.com", "kasakir-ai", "agent-sync")


def fetches(url: str, manager: str, relax: frozenset[str] = frozenset()) -> tuple | None:
    """The repository `url` makes git fetch when `manager` ("uv" or "pipx") recorded it, or None when that manager
    could not have recorded it for an install that worked. `relax` names FINDINGS to accept as equivalences."""
    if not url or any(c.isspace() or not c.isprintable() for c in url):
        return None
    if manager == "uv" and not url.isascii():
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if manager == "uv" and "@" in parts.netloc:
        return None
    netloc, path = parts.netloc, parts.path
    if "at-tail" in relax:
        if manager == "uv" and "/" not in path.rpartition("@")[2]:
            path = path.rpartition("@")[0] or path
        if not path and "@" in netloc:
            netloc = netloc.rpartition("@")[0]
    parts = parts._replace(netloc=netloc)
    if parts.scheme not in DEFAULT_PORT:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname or ""
    if manager == "pipx" and "@" in path:
        path, ref = path.rsplit("@", 1)
        if not ref:
            return None
    path = unquote(path).rstrip("/")
    if host == GITHUB:
        if parts.scheme == "file" or port not in (None, DEFAULT_PORT[parts.scheme]):
            return None
        names = path.split("/")[1:]
        if len(names) != 2:
            return None
        owner, name = names[0], names[1].removesuffix(".git")
        if not (GITHUB_NAME.fullmatch(owner) and GITHUB_NAME.fullmatch(name)):
            return None
        return (GITHUB, owner.lower(), name.lower())
    if "case" in relax:
        host, path = host.casefold(), path.casefold()
    if "dot-git" in relax:
        path = path.removesuffix(".git")
    if parts.scheme == "file" and host == "localhost":
        host = ""
    return (parts.scheme, host, port or DEFAULT_PORT[parts.scheme], path)


def verdict(theirs: str, manager: str, allowed: list[str]) -> str:
    """Whether removing the entry `theirs` names is within the property: "right" when it names a repository in
    `allowed`, "unwritable" when its manager could not have recorded it. Otherwise the smallest set of FINDINGS that
    explains the removal, joined with "+", or "unexplained"."""
    got = fetches(theirs, manager)
    if got is None:
        return "unwritable"
    if got in {fetches(url, manager) for url in allowed} - {None}:
        return "right"
    for size in range(1, len(FINDINGS) + 1):
        for relax in map(frozenset, combinations(sorted(FINDINGS), size)):
            if fetches(theirs, manager, relax) in {fetches(url, manager, relax) for url in allowed} - {None}:
                return "+".join(sorted(relax))
    return "unexplained"
