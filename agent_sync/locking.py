"""Keep upkeep and review writes from running at the same time."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from . import system


@contextmanager
def run_lock(path: Path) -> Iterator[bool]:
    """Yield whether the caller holds the lock. Recover empty directories left by crashed runs."""
    path.parent.mkdir(mode=system.PRIVATE_MODE, parents=True, exist_ok=True)
    # Hold this through upkeep and its dialogs.
    with system.lock(path.parent) as held:
        if not held:
            yield False
            return
        system.private_folder(path.parent)
        for entry in path.parent.iterdir():
            system.private_file(entry)
        review = path.parent / "review"
        if not system.is_link(review) and review.is_dir():
            system.private_folder(review)
            system.private_file(review / "baselines.json")
        if not system.is_link(path) and path.is_dir():
            with suppress(FileNotFoundError):
                path.rmdir()
        try:
            path.mkdir()
        except FileExistsError:
            yield False
            return
        try:
            yield True
        finally:
            with suppress(OSError):
                path.rmdir()
