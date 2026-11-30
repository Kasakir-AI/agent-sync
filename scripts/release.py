"""The release's checks, the same in CI and in .github/workflows/release.yml.

  python scripts/release.py check vX.Y.Z dist   the tag is v + agent_sync.__version__, and dist holds that version's
                                                 sdist and wheel, with the files agent-sync reads at runtime
  python scripts/release.py smoke dist          install the wheel into a new virtual environment, without an index,
                                                 and run its commands
  python scripts/release.py notes vX.Y.Z        the version's CHANGELOG.md section: the GitHub release's text
  python scripts/release.py formula FILE URL SHA256
                                                 point the Homebrew formula FILE at the source archive URL, whose
                                                 SHA-256 is SHA256; a formula that already does is left as it is
"""
from __future__ import annotations

import re
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent_sync import DISTRIBUTION, __version__, system  # noqa: E402

FILE_NAME = DISTRIBUTION.replace("-", "_")
RUNTIME_FILES = ("agent_sync/review.html", "agent_sync/skill_catalog.json")


def check(tag: str, dist: Path) -> list[str]:
    """What is wrong with the tag or the built files; empty when nothing is."""
    if tag != f"v{__version__}":
        return [f"the tag {tag} is not v{__version__}, the version in agent_sync/__init__.py"]
    wheel, sdist = dist / f"{FILE_NAME}-{__version__}-py3-none-any.whl", dist / f"{FILE_NAME}-{__version__}.tar.gz"
    built = sorted(path.name for path in dist.iterdir() if path.suffix in (".whl", ".gz"))
    if built != sorted([wheel.name, sdist.name]):
        return [f"{dist} holds {built or 'nothing'}, not {wheel.name} and {sdist.name}"]
    problems = []
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        metadata = archive.read(f"{FILE_NAME}-{__version__}.dist-info/METADATA").decode("utf-8-sig")
    with tarfile.open(sdist) as archive:
        sdist_names = {name.removeprefix(f"{FILE_NAME}-{__version__}/") for name in archive.getnames()}
    for header in (f"Name: {DISTRIBUTION}", f"Version: {__version__}"):
        if header not in metadata.splitlines():
            problems.append(f"the wheel's metadata lacks {header!r}")
    for name in RUNTIME_FILES:
        problems += [f"the {kind} lacks {name}" for kind, files in (("wheel", names), ("sdist", sdist_names))
                     if name not in files]
    return problems


def smoke(dist: Path) -> list[str]:
    wheel = dist / f"{FILE_NAME}-{__version__}-py3-none-any.whl"
    with tempfile.TemporaryDirectory() as folder:
        env = Path(folder) / "env"
        venv.create(env, with_pip=True)
        scripts = env / system.VENV_PROGRAMS
        subprocess.run([scripts / "python", "-m", "pip", "install", "--quiet", "--no-index", wheel], check=True)
        version = subprocess.run([scripts / "agent-sync", "--version"], capture_output=True, encoding="utf-8")
        catalog = subprocess.run([scripts / "python", "-I", "-c",
                                  "from agent_sync import catalog; print(len(catalog.load().skills))"],
                                 capture_output=True, encoding="utf-8", cwd=folder)
        statusline = [path.name for path in scripts.iterdir() if path.stem == "agent-sync-statusline"]
    print(f"agent-sync --version: {version.stdout.strip()}; catalog skills: {catalog.stdout.strip()}")
    problems = []
    if version.stdout.strip() != f"agent-sync {__version__}":
        problems.append(f"agent-sync --version printed {version.stdout.strip()!r} {version.stderr.strip()}")
    if catalog.returncode or not catalog.stdout.strip().isdigit() or int(catalog.stdout) == 0:
        problems.append(f"the installed package can't read its skill catalog: {catalog.stderr.strip()}")
    if not statusline:
        problems.append("the wheel installs no agent-sync-statusline")
    return problems


def notes(tag: str, changelog: Path = ROOT / "CHANGELOG.md") -> str:
    """The text under `## X.Y.Z (date)` up to the next `## `; empty when the version has no section."""
    version = re.escape(tag.removeprefix("v"))
    found = re.search(rf"^## {version} \(.*?\)\n(.*?)(?=^## |\Z)", changelog.read_text(encoding="utf-8-sig"),
                      re.MULTILINE | re.DOTALL)
    return found[1].strip() if found else ""


def formula(path: Path, url: str, sha256: str) -> list[str]:
    """What stops the formula at `path` from naming the archive `url` and its SHA-256: empty once it does. Only
    the formula's own `url` and `sha256`, two spaces in, change. A resource's, four spaces in, stay."""
    if not re.fullmatch(r"https://[^\s\"]+\.tar\.gz", url):
        return [f"{url!r} is not the https URL of a .tar.gz"]
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        return [f"{sha256!r} is not a SHA-256 in hex"]
    text = edited = path.read_text(encoding="utf-8-sig")
    for key, value in (("url", url), ("sha256", sha256)):
        edited, count = re.subn(rf'^(  {key} )"[^"\n]*"$', lambda line, value=value: f'{line[1]}"{value}"', edited,
                                flags=re.MULTILINE)
        if count != 1:
            return [f'{path} has {count} lines `  {key} "..."`, not one']
    if edited != text:
        path.write_text(edited, encoding="utf-8", newline="\n")
    return []


def main(argv: list[str]) -> int:
    match argv:
        case ["check", tag, dist]:
            problems = check(tag, Path(dist))
        case ["smoke", dist]:
            problems = smoke(Path(dist))
        case ["notes", tag]:
            if text := notes(tag):
                sys.stdout.write(text + "\n")
                return 0
            problems = [f"CHANGELOG.md has no section for {tag.removeprefix('v')}"]
        case ["formula", file, url, sha256]:
            problems = formula(Path(file), url, sha256)
        case _:
            print(__doc__, file=sys.stderr)
            return 2
    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    if not problems and argv[0] == "check":
        print(f"{argv[1]}: {DISTRIBUTION} {__version__}, sdist and wheel")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
