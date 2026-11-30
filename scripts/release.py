"""The release's checks, the same in CI and in .github/workflows/release.yml.

  python scripts/release.py check vX.Y.Z dist   the tag is v + agent_sync.__version__, and dist holds that version's
                                                 sdist and wheel, with the files agent-sync reads at runtime
  python scripts/release.py smoke dist          install the wheel into a new virtual environment, without an index,
                                                 and run its commands
  python scripts/release.py notes vX.Y.Z        the version's CHANGELOG.md section: the GitHub release's text
  python scripts/release.py formula FILE URL SHA256
                                                 point the Homebrew formula FILE at the source archive URL, whose
                                                 SHA-256 is SHA256; a formula that already does is left as it is
  python scripts/release.py readme              PyPI's page shows this checkout's README.md; it takes a new one
                                                 only with a release
  python scripts/release.py publish vX.Y.Z [RUN]
                                                 once the tag's release workflow run (or run RUN) passed: the GitHub
                                                 release, made by the account gh is signed in to (never a workflow),
                                                 with the sdist and wheel that run sent to PyPI and their SHA256SUMS
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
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


def pypi_sums(version: str) -> dict[str, str]:
    """The SHA-256 of each file PyPI has for `version`."""
    with urllib.request.urlopen(f"https://pypi.org/pypi/{DISTRIBUTION}/{version}/json", timeout=60) as answer:
        return {file["filename"]: file["digests"]["sha256"] for file in json.load(answer)["urls"]}


def pypi_readme() -> tuple[str, str]:
    """The newest release on PyPI and the README its page shows."""
    with urllib.request.urlopen(f"https://pypi.org/pypi/{DISTRIBUTION}/json", timeout=60) as answer:
        info = json.load(answer)["info"]
    return info["version"], info["description"]


def readme() -> list[str]:
    version, shown = pypi_readme()
    if shown == (ROOT / "README.md").read_text(encoding="utf-8-sig"):
        return []
    return [f"PyPI's page shows the README of {version}, and README.md has changed since. PyPI takes a new README "
            "only with a release: release a patch (tools/release.sh X.Y.Z, then scripts/release.py publish)."]


def gh(*args: str) -> str:
    program = system.which("gh")       # never a gh.exe in the current folder
    if program is None:
        raise subprocess.CalledProcessError(127, ["gh", *args], stderr="gh is not on PATH")
    return subprocess.run([program, *args], capture_output=True, encoding="utf-8", check=True).stdout


def publish(tag: str, run: str | None = None) -> list[str]:
    """Make the GitHub release for `tag`; what went wrong, or nothing."""
    if os.environ.get("GITHUB_ACTIONS"):
        return ["the GitHub release is made from the maintainer's account, never from a workflow"]
    version = tag.removeprefix("v")
    try:
        repo = json.loads(gh("repo", "view", "--json", "nameWithOwner,owner"))
        with tempfile.TemporaryDirectory() as folder:      # the notes as the tag has them, not this checkout
            changelog = Path(folder) / "CHANGELOG.md"
            changelog.write_text(gh("api", f"repos/{repo['nameWithOwner']}/contents/CHANGELOG.md?ref={tag}",
                                    "-H", "Accept: application/vnd.github.raw"), encoding="utf-8", newline="\n")
            text = notes(tag, changelog)
        if not text:
            return [f"the tag's CHANGELOG.md has no section for {version}"]
        login = gh("api", "user", "--jq", ".login").strip()
        if login != repo["owner"]["login"]:
            return [f"gh is signed in as {login}, not {repo['owner']['login']}, who owns {repo['nameWithOwner']}"]
        if run is None:
            runs = json.loads(gh("run", "list", "--workflow", "release.yml", "--branch", tag, "--event", "push",
                                 "--json", "databaseId", "--limit", "1"))
            if not runs:
                return [f"no release workflow run for {tag}"]
            run = str(runs[0]["databaseId"])
        info = json.loads(gh("run", "view", run, "--json", "headSha,event,workflowName"))
        tree = gh("api", f"repos/{repo['nameWithOwner']}/commits/{info['headSha']}", "--jq", ".commit.tree.sha")
        tag_tree = gh("api", f"repos/{repo['nameWithOwner']}/commits/{tag}", "--jq", ".commit.tree.sha")
        if (info["event"], info["workflowName"], tree) != ("push", "release", tag_tree):
            return [f"run {run} is not a release workflow run of {tag}'s files"]
        try:
            gh("run", "watch", run, "--exit-status")
        except subprocess.CalledProcessError:
            return [f"release workflow run {run} did not pass: gh run view {run} --log-failed"]
        with tempfile.TemporaryDirectory() as folder:
            dist, notes_file = Path(folder) / "dist", Path(folder) / "notes.md"
            gh("run", "download", run, "--name", "dist", "--dir", str(dist))
            files = sorted(path.name for path in dist.iterdir())
            wanted = sorted([f"{FILE_NAME}-{version}-py3-none-any.whl", f"{FILE_NAME}-{version}.tar.gz"])
            if files != wanted:
                return [f"run {run}'s dist holds {files}, not {wanted}"]
            digests = {name: hashlib.sha256((dist / name).read_bytes()).hexdigest() for name in files}
            if digests != pypi_sums(version):
                return [f"run {run}'s files are not the ones PyPI has for {version}"]
            sums = "".join(f"{digests[name]}  {name}\n" for name in files)
            (dist / "SHA256SUMS").write_text(sums, encoding="utf-8", newline="\n")
            notes_file.write_text(text + "\n", encoding="utf-8", newline="\n")
            gh("release", "create", tag, "--verify-tag", "--title", f"agent-sync {version}",
               "--notes-file", str(notes_file), *(str(dist / name) for name in [*files, "SHA256SUMS"]))
        author = gh("release", "view", tag, "--json", "author", "--jq", ".author.login").strip()
    except subprocess.CalledProcessError as error:
        return [f"gh {' '.join(error.cmd[1:3])} failed: {(error.stderr or '').strip()}"]
    if author != login:
        return [f"the release was made by {author}, not {login}"]
    print(f"{tag}: released by {author}, with {', '.join(files)} and SHA256SUMS")
    return []


def main(argv: list[str]) -> int:
    system.utf8_stdio()      # CHANGELOG.md has characters the Windows code page lacks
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
        case ["readme"]:
            problems = readme()
        case ["publish", tag, *run] if len(run) <= 1:
            problems = publish(tag, *run)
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
