"""How many runs in a row a network step has failed, and which commands are those steps."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from . import system

FILE = "network-failures.json"
FAIL_AFTER = 3

# Leading words of a command that reaches the network. `git -C <dir>` is ignored, so `git -C dir fetch` matches fetch.
PREFIXES = (
    ("agy", "plugin"),
    ("brew", "outdated"),
    ("brew", "update"),
    ("brew", "upgrade"),
    ("claude", "plugin", "marketplace"),
    ("claude", "plugin", "update"),
    ("codex", "plugin", "marketplace"),
    ("cursor-agent", "plugin", "marketplace"),
    ("gemini", "extensions"),
    ("git", "clone"),
    ("git", "fetch"),
    ("git", "ls-remote"),
    ("grok", "plugin", "marketplace"),
    ("grok", "plugin", "update"),
    ("npm", "install"),
    ("npm", "outdated"),
    ("npm", "view"),
    ("npx",),
    ("pipx", "install"),
    ("pipx", "upgrade"),
    ("uv", "tool", "install"),
    ("uv", "tool", "upgrade"),
)


def networked(args: list[str]) -> bool:
    words = list(args)
    if words[:1] == ["git"]:
        kept = []
        skip = False
        for word in words:
            if skip:
                skip = False
                continue
            if word == "-C":
                skip = True
                continue
            kept.append(word)
        words = kept
    head = tuple(words)
    return any(head[:len(prefix)] == prefix for prefix in PREFIXES)


class Tracker:
    def __init__(self, path: Path, counts: dict[str, int], write: bool):
        self.path, self.counts, self.write = path, counts, write

    def succeed(self, label: str) -> None:
        if self.counts.pop(label, None) is not None:
            self.save()

    def fail(self, label: str) -> str:
        count = self.counts.get(label, 0) + 1
        self.counts[label] = count
        self.save()
        return "FAIL" if count >= FAIL_AFTER else "WARN"

    def save(self) -> None:
        if self.write and not system.is_link(self.path):
            system.write_private_json(self.path, self.counts)


current: ContextVar[Tracker | None] = ContextVar("network_failures", default=None)


def succeed(label: str) -> None:
    if (tracker := current.get()) is not None:
        tracker.succeed(label)


def fail(label: str) -> str:
    tracker = current.get()
    return tracker.fail(label) if tracker is not None else "FAIL"


@contextmanager
def tracking(state_dir: Path, *, write: bool):
    path = state_dir / FILE
    raw = {} if system.is_link(path) else system.read_json(path)
    counts = {key: value for key, value in raw.items()
              if isinstance(key, str) and isinstance(value, int) and not isinstance(value, bool) and value > 0}
    token = current.set(Tracker(path, counts, write))
    try:
        yield
    finally:
        current.reset(token)
