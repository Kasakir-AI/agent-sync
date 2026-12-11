"""What differs between the operating systems agent-sync runs on. Each difference has one name here, and this module
picks the version for the running system when it loads, so callers use the name instead of testing `sys.platform`."""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

WINDOWS = sys.platform == "win32"
MACOS = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")
# What runs the schedule (agent_sync/schedule.py), or None where agent-sync has no scheduler support
SCHEDULER = "task-scheduler" if WINDOWS else "launchd" if MACOS else "systemd" if LINUX else None

if WINDOWS:
    import glob
    import msvcrt
    import winreg

    # Windows looks for a program in the current folder before PATH, so a git.exe in the folder agent-sync started in
    # would run, or go into the scheduled task. This turns that off for the programs agent-sync starts; `which` below
    # does it for agent-sync's own lookups (shutil.which on Python 3.11 ignores this).
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"

    def which(cmd: str, path: str | None = None) -> str | None:
        """shutil.which, but never a program in the current folder: listing the current folder last stops
        shutil.which putting it first, and a program found there is refused. A path (`./update.cmd`) is what it
        says, and is found as written."""
        if any(separator in cmd for separator in SEPARATORS):
            return shutil.which(cmd, path=path)
        folders = [folder for folder in (os.environ.get("PATH", "") if path is None else path).split(os.pathsep)
                   if folder not in ("", os.curdir)]
        found = shutil.which(cmd, path=os.pathsep.join([*folders, os.curdir]))
        return None if found is None or Path(found).parent == Path(os.curdir) else found

    _LOCAL = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    _ROAMING = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming")
    # Where the agents' own installers put their programs, so a program installed during this run is found by name
    EXTRA_PATH = [str(Path.home() / ".local/bin"),                  # Claude Code
                  str(_LOCAL / "Programs/OpenAI/Codex/bin"),        # Codex
                  str(_LOCAL / "cursor-agent"),                     # Cursor
                  str(Path.home() / ".grok/bin"),                   # Grok Build
                  str(_LOCAL / "agy/bin"),                          # Antigravity
                  str(_LOCAL / "plannotator"),                      # Plannotator
                  str(_ROAMING / "npm")]                            # npm install -g
    NOFOLLOW = 0            # os.open has no flag that refuses a link on Windows
    # A private folder's mode. Python 3.13+ turns mode 0o700 into an access list for SYSTEM, Administrators and the
    # folder's owner, and the owner of a folder an administrator's program makes is Administrators: the account's
    # own programs, which run with limited rights, could no longer open it. The profile folder is private already.
    PRIVATE_MODE = 0o777
    BATCH_SPECIAL = frozenset('"%!&<>^|\r\n')     # what cmd.exe reads in a batch file's arguments
    SEPARATORS = "/\\"      # what can end a folder's name in a path; Windows takes either
    NOT_IN_NAME = "/\\:"    # what makes a name more than one folder entry: a separator, or a drive (C:name)
    DRIVE = re.compile(r"[A-Za-z]:[\\/]")
    # An absolute path inside a longer setting, such as `--root=C:\tools\app` or `NODE_PATH=C:/lib`
    ABSOLUTE = re.compile(r"(?<![\w/\\.~-])[A-Za-z]:[\\/][^\s:\"',;{}()\[\]]*")

    def absolute(text: str) -> bool:
        """Whether `text` starts with a drive's root: `C:\\` or `C:/`."""
        return DRIVE.match(text) is not None

    def program_name(name: str) -> str:
        """A program's file name as a command names it: `node.exe` and `Node.EXE` are `node`, `npx.cmd` is `npx`."""
        stem, dot, suffix = name.lower().rpartition(".")
        return stem if dot and f".{suffix}" in (".exe", ".cmd", ".bat", ".com") else name.lower()

    PATH_CASE = re.IGNORECASE                   # how a pattern over paths matches: C:\Users is c:\users

    def path_text(text: str) -> str:
        """A path written by another tool, with / between folders as agent-sync compares them."""
        return text.replace("\\", "/")

    PLAIN = re.compile(r"[\w@%+=:,./~-]+")      # an argument no shell needs quoted

    def short_name(path: str) -> str:
        """The 8.3 name of an existing path (C:/Users/JOHNSM~1/...), which has no spaces; `path` when it has none."""
        import ctypes
        size = ctypes.windll.kernel32.GetShortPathNameW(path, None, 0)
        if not size:
            return path
        buffer = ctypes.create_unicode_buffer(size)
        return buffer.value if ctypes.windll.kernel32.GetShortPathNameW(path, buffer, size) else path

    def shell_command(args: list[str]) -> str:
        """`args` as one command line that Git Bash, PowerShell and cmd all read the same: forward slashes, and the
        short name of a path with spaces. An agent on Windows runs its status line with one of them (Claude Code:
        Git Bash, or PowerShell without it; Antigravity: cmd). Only what still needs it is put in double quotes,
        which PowerShell reads as a string and not a program to start."""
        words = []
        for arg in args:
            word = arg.replace("\\", "/") if absolute(arg) else arg
            if not PLAIN.fullmatch(word) and absolute(arg) and os.path.exists(arg):
                # the folders' short names; the file keeps its own, which says what the program is
                folder, name = os.path.split(arg)
                word = f"{short_name(folder)}/{name}".replace("\\", "/")
            words.append(word if PLAIN.fullmatch(word) else f'"{word}"')
        return " ".join(words)

    def split_command(text: str) -> list[str]:
        """The arguments of a command line `shell_command` wrote, or one a person wrote for these shells."""
        import shlex
        return [word[1:-1] if len(word) > 1 and word[0] == word[-1] and word[0] in "\"'" else word
                for word in shlex.split(text, posix=False)]

    def same_file(left: str, right: str) -> bool:
        """Whether two paths name one file: case and / or \\ don't matter on Windows."""
        return os.path.normcase(os.path.normpath(left)) == os.path.normcase(os.path.normpath(right))

    def outside_parts(path: Path) -> tuple[str, ...]:
        """The folders a backup keeps an absolute path under: its drive letter, then the rest (C:\\x\\f is C, x,
        f), so files of the same name on two drives stay apart. A network path starts UNC, server, share."""
        drive = path.drive
        head = (drive[0],) if len(drive) == 2 and drive[1] == ":" else ("UNC", *drive.strip("\\/").split("\\"))
        return (*head, *path.parts[1:])

    def from_outside(parts: tuple[str, ...]) -> Path:
        """The absolute path `outside_parts` gave `parts` for."""
        if parts[0] == "UNC":
            return Path(f"\\\\{parts[1]}\\{parts[2]}\\", *parts[3:])
        return Path(f"{parts[0]}:\\", *parts[1:])

    def is_junction(path: Path) -> bool:
        """Whether `path` is a junction (`mklink /J`), the folder link Windows makes without Developer Mode.
        (os.path.isjunction is Python 3.12 and later.)"""
        try:
            return os.lstat(path).st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
        except (OSError, ValueError):
            return False

    def is_link(path: Path) -> bool:
        """Whether `path` is a link: a symbolic link or a junction. Either can lead out of the folder agent-sync is
        working in, and Path.is_symlink() is False for a junction."""
        return os.path.islink(path) or is_junction(path)

    def readlink(path: Path) -> str:
        """Where a link points, without the `\\\\?\\` or `\\??\\` prefix Windows can store with the target."""
        target = os.readlink(path)
        for prefix in ("\\\\?\\UNC\\", "\\??\\UNC\\"):
            if target.startswith(prefix):
                return "\\\\" + target[len(prefix):]
        for prefix in ("\\\\?\\", "\\??\\"):
            if target.startswith(prefix):
                return target[len(prefix):]
        return target

    def make_link(target: str, link: Path) -> None:
        """Link `link` to `target`. A folder link without Developer Mode, where Windows refuses a symbolic link
        (WinError 1314), is a junction: the link `npx skills` makes there."""
        folder = (link.parent / target).is_dir()
        try:
            os.symlink(target, link, target_is_directory=folder)
        except OSError as error:
            if not (folder and getattr(error, "winerror", None) == 1314):
                raise
            import _winapi
            _winapi.CreateJunction(os.path.abspath(link.parent / target), str(link))

    def saved_path() -> list[str]:
        """The folders in PATH as Windows keeps it for new programs, machine's first: what an installer that ran
        during this run (winget's Node, Git) added, which this process's PATH doesn't have yet."""
        folders = []
        for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                          (winreg.HKEY_CURRENT_USER, "Environment")):
            try:
                with winreg.OpenKey(root, key) as handle:
                    value = winreg.QueryValueEx(handle, "Path")[0]
            except OSError:
                continue
            folders += [os.path.expandvars(p) for p in value.split(os.pathsep) if p]
        return folders

    def utf8_stdio() -> None:
        """Read and write UTF-8 on stdin, stdout and stderr. Through a pipe (a CLI running the status line, or a log
        read by another program) Python uses the ANSI code page, which has no │ or ✓, until Python 3.15."""
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")

    REPLACE_WAITS = (0.05, 0.1, 0.2, 0.4, 0.8)    # seconds; 1.55 in all

    def replace(source: Path, target: Path) -> None:
        """Rename `source` over `target`. Windows refuses while another program has `target` open without letting
        it be replaced, as a virus scanner or the search indexer does for a moment, so this tries again a few
        times before raising PermissionError. It never renames over a folder link (a junction), so that one is
        moved aside first, and back if the rename fails."""
        aside = None
        if is_link(target) and os.path.isdir(target):
            aside = target.with_name(f".{target.name}.agent-sync-aside")
            if is_link(aside):
                os.unlink(aside)
            os.rename(target, aside)
        try:
            for wait in (*REPLACE_WAITS, None):
                try:
                    os.replace(source, target)
                    break
                except PermissionError:
                    if wait is None:
                        raise
                    time.sleep(wait)
        except OSError:
            if aside is not None:
                os.rename(aside, target)
            raise
        if aside is not None:
            os.unlink(aside)

    def set_aside(programs: list[Path]) -> list[tuple[Path, Path]]:
        """Rename each existing program to `<name>.old.<n>`, so an installer can put a new one in its place: Windows
        refuses to overwrite a running program (agent-sync updating itself), but lets it be renamed. Every `.old`
        from an earlier update is deleted first, once nothing runs it; one that still runs (a status line, a long
        `review`) keeps its name, and this one takes the next free number. Returns the renames, for `put_back`."""
        moved = []
        for program in programs:
            for old in program.parent.glob(f"{glob.escape(program.name)}.old*"):
                try:
                    old.unlink()
                except OSError:
                    pass            # still running
            number = 1
            while (aside := program.with_name(f"{program.name}.old.{number}")).exists():
                number += 1
            try:
                if program.exists():
                    program.rename(aside)
                    moved.append((program, aside))
            except OSError:
                continue            # no rights: the installer reports what it can't do
        return moved

    def put_back(moved: list[tuple[Path, Path]]) -> None:
        """Undo `set_aside` for each program the installer didn't replace."""
        for program, aside in moved:
            if not program.exists():
                try:
                    aside.rename(program)
                except OSError:
                    pass

    def disk_name(path: str) -> str:
        """`path` with its file name spelled as the folder lists it. shutil.which adds the extension as PATHEXT
        writes it (`claude.EXE` for claude.exe)."""
        folder, name = os.path.split(path)
        try:
            return next((os.path.join(folder, entry) for entry in os.listdir(folder or ".")
                         if entry.lower() == name.lower()), path)
        except OSError:
            return path

    STARTS = re.compile(r'"%dp0%\\([^"%]+)"')      # a file a .cmd from npm starts from its own folder

    def program_file(path: str) -> str:
        """The file a program runs, through links. A .cmd is followed to the last file it starts from its own folder:
        npm writes `cf.cmd` beside `node_modules` for a global package's program, and it runs
        `node_modules\\cf\\bin\\cf` with node, so the program is known by its package."""
        real = os.path.realpath(path)
        if Path(real).suffix.lower() != ".cmd":
            return real
        try:
            started = STARTS.findall(Path(real).read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            return real
        return os.path.realpath(os.path.join(os.path.dirname(real), started[-1])) if started else real

    def command(args: list[str], path: str) -> list[str]:
        """`args` with the program named in full, as Windows starts it: `npx` is the `npx.cmd` a shell finds on
        `path`. A .cmd or .bat file runs through cmd.exe, which reads quotes and & | < > ^ % ! in its arguments,
        so one of those in an argument raises OSError."""
        found = which(args[0], path=path)
        if found is None:
            return args
        found = disk_name(found)
        if Path(found).suffix.lower() in (".bat", ".cmd") and any(BATCH_SPECIAL & set(arg) for arg in args[1:]):
            raise OSError(f"{Path(found).name} runs through cmd.exe, which would read the quotes or & | < > ^ % ! "
                          "in its arguments")
        return [found, *args[1:]]

    VENV_PROGRAMS = "Scripts"       # the folder of a virtual environment's programs, its python among them

    def base_python(venv: Path) -> Path | None:
        """The Python `venv` was made from, or None when it can't be found. Its Scripts\\python.exe is a launcher
        copied in, not a link, which starts the python.exe in the folder pyvenv.cfg names as `home`."""
        try:
            found = re.search(r"^home[ \t]*=[ \t]*(.+?)[ \t]*$",
                              (venv / "pyvenv.cfg").read_text(encoding="utf-8-sig"), re.MULTILINE)
            python = Path(found[1]) / "python.exe" if found else None
            if python and python.is_absolute() and python.is_file() \
                    and not python.resolve().is_relative_to(venv.resolve()):
                return python
        except (OSError, ValueError):
            pass
        return None

    def private_file(path: Path) -> None:
        """Leave the permissions the file inherits: the profile folder is already private to the account."""

    def private_folder(path: Path) -> None:
        """Leave the permissions the folder inherits: the profile folder is already private to the account."""

    @contextmanager
    def lock(folder: Path) -> Iterator[bool]:
        """Yield whether this process holds the lock on `folder`, which it keeps until the block ends or the process
        does. Windows can't lock a folder, so this locks the first byte of the file `.lock` in it."""
        try:
            fd = os.open(folder / ".lock", os.O_RDWR | os.O_CREAT)
        except PermissionError:
            raise SystemExit(
                f"agent-sync can't open its folder {folder}: a program run as administrator made it, and now only "
                "administrators can. To fix it, open PowerShell as administrator once and run:\n"
                f'  icacls "{folder}" /reset /t /c /q') from None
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

    def desktop(home: Path) -> Path:
        """The Desktop folder. OneDrive can move it, and Explorer's User Shell Folders setting says where to."""
        if home == Path.home():
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                    r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
                    return Path(os.path.expandvars(winreg.QueryValueEx(key, "Desktop")[0]))
            except OSError:
                pass
        return home / "Desktop"

else:
    import fcntl
    from stat import S_ISREG

    EXTRA_PATH = ["/opt/homebrew/bin", "/usr/local/bin", "/home/linuxbrew/.linuxbrew/bin",
                  str(Path.home() / ".local/bin"), str(Path.home() / ".grok/bin"), "/usr/bin", "/bin"]
    NOFOLLOW = os.O_NOFOLLOW
    PRIVATE_MODE = 0o700    # a private folder's mode
    SEPARATORS = "/"
    NOT_IN_NAME = "/"
    # An absolute path inside a longer setting, such as `--root=/opt/app` or `NODE_PATH=/usr/lib/node`
    ABSOLUTE = re.compile(r"(?<![\w/.~-])/(?!/)[^\s:\"',;{}()\[\]]+")

    def absolute(text: str) -> bool:
        """Whether `text` starts at the root folder."""
        return text.startswith("/")

    def program_name(name: str) -> str:
        """A program's file name as a command names it: the name itself."""
        return name

    PATH_CASE = 0

    def path_text(text: str) -> str:
        """A path written by another tool, as agent-sync compares them: as written."""
        return text

    def shell_command(args: list[str]) -> str:
        """`args` as one command line for a POSIX shell."""
        import shlex
        return shlex.join(args)

    def split_command(text: str) -> list[str]:
        """The arguments of a command line for a POSIX shell."""
        import shlex
        return shlex.split(text)

    def same_file(left: str, right: str) -> bool:
        """Whether two paths are written the same."""
        return left == right

    def outside_parts(path: Path) -> tuple[str, ...]:
        """The folders a backup keeps an absolute path under: the path without its leading /."""
        return path.parts[1:]

    def from_outside(parts: tuple[str, ...]) -> Path:
        """The absolute path `outside_parts` gave `parts` for."""
        return Path("/", *parts)

    def make_link(target: str, link: Path) -> None:
        """Link `link` to `target`."""
        os.symlink(target, link)

    def which(cmd: str, path: str | None = None) -> str | None:
        """shutil.which: macOS and Linux never look in the current folder unless PATH names it."""
        return shutil.which(cmd, path=path)

    def saved_path() -> list[str]:
        """Nothing beyond PATH: Homebrew's folders are added where setup installs it."""
        return []

    def desktop(home: Path) -> Path:
        return home / "Desktop"

    def utf8_stdio() -> None:
        """Nothing to do: stdio follows the locale, UTF-8 on macOS and Linux."""

    def is_junction(path: Path) -> bool:
        """Junctions are a Windows kind of link."""
        return False

    def is_link(path: Path) -> bool:
        """Whether `path` is a symbolic link."""
        return os.path.islink(path)

    def readlink(path: Path) -> str:
        """Where a link points."""
        return os.readlink(path)

    def replace(source: Path, target: Path) -> None:
        """Rename `source` over `target` in one step."""
        os.replace(source, target)

    def set_aside(programs: list[Path]) -> list[tuple[Path, Path]]:
        """Nothing to do: an installer can replace a running program here."""
        return []

    def put_back(moved: list[tuple[Path, Path]]) -> None:
        """Nothing was set aside."""

    def disk_name(path: str) -> str:
        """`path`: names are spelled as found."""
        return path

    def program_file(path: str) -> str:
        """The file a program runs, through links: npm's global programs are links into `node_modules`."""
        return os.path.realpath(path)

    def command(args: list[str], path: str) -> list[str]:
        """`args` as given: the system finds the program on the PATH the command runs with."""
        return args

    VENV_PROGRAMS = "bin"           # the folder of a virtual environment's programs, its python among them

    def base_python(venv: Path) -> Path | None:
        """The Python `venv` was made from, or None when it can't be found: where its bin/python link leads."""
        try:
            python = (venv / VENV_PROGRAMS / "python").resolve(strict=True)
            return None if python.is_relative_to(venv.resolve()) else python
        except (OSError, RuntimeError):
            return None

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

def remove_tree(path: Path, ignore_errors: bool = False) -> None:
    """shutil.rmtree, which on Windows also removes read-only files: git makes its objects read-only, and Windows
    refuses to delete a read-only file."""
    if not WINDOWS:
        shutil.rmtree(path, ignore_errors=ignore_errors)
        return

    def writable(function, name, _error) -> None:
        try:
            os.chmod(name, stat.S_IWRITE)
            function(name)
        except OSError:
            if not ignore_errors:
                raise

    # rmtree calls no handler when it ignores errors, so the handler does the ignoring
    shutil.rmtree(path, **({"onexc": writable} if sys.version_info >= (3, 12) else {"onerror": writable}))


def tree(root: Path) -> Iterator[Path]:
    """Every file, folder and link below `root`, never going into a link or a junction: the same entries as
    `root.rglob("*")`, which goes into junctions on Windows. A folder that can't be read is left out."""
    todo = [root]
    while todo:
        try:
            entries = list(os.scandir(todo.pop()))
        except OSError:
            continue
        for entry in entries:
            path = Path(entry.path)
            yield path
            if not is_link(path) and entry.is_dir(follow_symlinks=False):
                todo.append(path)


def read_json(path: Path) -> dict:
    """The object a JSON file holds; {} when it is missing, unreadable or not an object."""
    try:
        data = json.loads(path.read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_toml(path: Path) -> dict:
    """The table a TOML file holds; {} when it is missing or unreadable."""
    try:
        return tomllib.loads(path.read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError):
        return {}


def write_private_json(path: Path, data: dict) -> None:
    """Replace `path` in one step with `data` as JSON, readable only by you, in a folder only you can open."""
    text = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")
    path.parent.mkdir(mode=PRIVATE_MODE, parents=True, exist_ok=True)
    private_folder(path.parent)
    if not is_link(path) and path.is_file() and path.read_bytes() == text:
        private_file(path)
        return
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")   # mkstemp makes it 0600
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(text)
        replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
