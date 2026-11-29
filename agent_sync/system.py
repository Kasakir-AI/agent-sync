"""What differs between the operating systems agent-sync runs on. Each difference has one name here, and this module
picks the version for the running system when it loads, so callers use the name instead of testing `sys.platform`."""
from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

if sys.platform == "win32":
    import msvcrt
    import shutil

    UPKEEP = False          # `run` and `install` wait for the Windows file writes and scheduler (docs/windows-port.md)
    NOFOLLOW = 0            # os.open has no flag that refuses a link on Windows
    BATCH_SPECIAL = frozenset('"%!&<>^|\r\n')     # what cmd.exe reads in a batch file's arguments

    def command(args: list[str], path: str) -> list[str]:
        """`args` with the program named in full, as Windows starts it: `npx` is the `npx.cmd` a shell finds on
        `path`. A .cmd or .bat file runs through cmd.exe, which reads quotes and & | < > ^ % ! in its arguments,
        so one of those in an argument raises OSError."""
        found = shutil.which(args[0], path=path)
        if found is None:
            return args
        if Path(found).suffix.lower() in (".bat", ".cmd") and any(BATCH_SPECIAL & set(arg) for arg in args[1:]):
            raise OSError(f"{Path(found).name} runs through cmd.exe, which would read the quotes or & | < > ^ % ! "
                          "in its arguments")
        return [found, *args[1:]]

    def private_file(path: Path) -> None:
        """Leave the permissions the file inherits: the profile folder is already private to the account."""

    def private_folder(path: Path) -> None:
        """Leave the permissions the folder inherits: the profile folder is already private to the account."""

    @contextmanager
    def lock(folder: Path) -> Iterator[bool]:
        """Yield whether this process holds the lock on `folder`, which it keeps until the block ends or the process
        does. Windows can't lock a folder, so this locks the first byte of the file `.lock` in it."""
        fd = os.open(folder / ".lock", os.O_RDWR | os.O_CREAT)
        try:
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            except PermissionError:
                yield False
                return
            try:
                yield True
            finally:
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(fd)

else:
    import fcntl
    from stat import S_ISREG

    UPKEEP = True
    NOFOLLOW = os.O_NOFOLLOW

    def command(args: list[str], path: str) -> list[str]:
        """`args` as given: the system finds the program on the PATH the command runs with."""
        return args

    def private_file(path: Path) -> None:
        """Make a regular file readable and writable by its owner only. A link or a missing file is left alone."""
        if path.is_symlink() or not path.is_file():
            return
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return
        try:
            info = os.fstat(fd)
            if S_ISREG(info.st_mode) and info.st_mode & 0o777 != 0o600:
                os.fchmod(fd, 0o600)
        finally:
            os.close(fd)

    def private_folder(path: Path) -> None:
        """Make a folder its owner's only. Raises OSError for a link."""
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fchmod(fd, 0o700)
        finally:
            os.close(fd)

    @contextmanager
    def lock(folder: Path) -> Iterator[bool]:
        """Yield whether this process holds the lock on `folder`, which it keeps until the block ends or the process
        does."""
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            yield True
        finally:
            os.close(fd)
