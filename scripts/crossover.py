"""A copy of agent-sync installed from git before 0.11 crosses over to kasakir-agent-sync, with the real uv or pipx.

    python scripts/crossover.py uv|pipx [--old REF] [--new REF] [--work DIR]

A local git repository gets --old (default: main before the rename, a7db962) as release v99.0.0 and --new (default:
this checkout, uncommitted changes included) as v99.0.1, then v99.0.2. In a sandbox (the manager's tool and program
folders, the home folder), the script installs v99.0.0 from git, as uv tool or pipx venv `agent-sync`, and runs the
installed program the way the schedule does, `agent-sync run --force`, while an `agent-sync review` from the install
keeps running:
  1. the old copy updates itself to v99.0.1, which lands as kasakir-agent-sync. With uv it can't: uv won't overwrite
     the programs the tool agent-sync owns, so the script runs the one command the changelog gives for that,
     `uv tool install --force`
  2. the new copy's next run removes the old entry and updates itself to v99.0.2
  3. the run after that changes nothing
It prints each step and exits 1 when a check fails. It needs git, and uv or pipx, on PATH.
"""
from __future__ import annotations

import argparse
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN_BEFORE_RENAME = "a7db962fe29148041f5104819f0a06f7633f0ac4"
failures: list[str] = []


def check(ok: bool, what: str) -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {what}", flush=True)
    if not ok:
        failures.append(what)


def run(args: list, env: dict, **kwargs) -> subprocess.CompletedProcess:
    """`args`, its program found on the sandbox's PATH (Windows looks a bare name up on this process's own)."""
    args = [shutil.which(str(args[0]), path=env["PATH"]) or str(args[0]), *map(str, args[1:])]
    print("$", " ".join(args), flush=True)
    done = subprocess.run(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace", **kwargs)
    print(done.stdout.rstrip() or f"(no output, exit {done.returncode})", flush=True)
    return done


def release(repo: Path, ref: str, version: str, env: dict) -> None:
    """The checkout at `ref`, with `version` as agent_sync.__version__, as the commit tagged v<version> in `repo`."""
    for entry in repo.iterdir():
        if entry.name != ".git":
            shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
    files = subprocess.run(["git", "-C", ROOT, "archive", ref], check=True, stdout=subprocess.PIPE).stdout
    with tarfile.TarFile(fileobj=io.BytesIO(files)) as archive:      # git archive writes a plain tar
        archive.extractall(repo, filter="data")
    init = repo / "agent_sync/__init__.py"
    text = re.sub(r'__version__ = ".*"', f'__version__ = "{version}"', init.read_text(encoding="utf-8-sig"))
    init.write_text(text, encoding="utf-8", newline="\n")
    git = ["git", "-C", repo, "-c", "user.name=crossover", "-c", "user.email=crossover@example.invalid"]
    for args in (["add", "-A"], ["commit", "-q", "-m", version], ["tag", f"v{version}"]):
        subprocess.run([*git, *args], check=True, env=env, stdout=subprocess.DEVNULL)


class Manager:
    """What differs between uv and pipx: where the install lives, and how it is made and listed."""

    def __init__(self, name: str, work: Path):
        self.name, self.bin = name, work / "bin"
        if name == "uv":
            self.tools = work / "tools"
            self.env = {"UV_TOOL_DIR": self.tools, "UV_TOOL_BIN_DIR": self.bin}
        else:
            self.tools = work / "pipx/venvs"        # agent-sync before 0.11 knows pipx by a folder named pipx/venvs
            self.env = {"PIPX_HOME": work / "pipx", "PIPX_BIN_DIR": self.bin, "PIPX_MAN_DIR": work / "man"}

    def install(self, url: str, env: dict, *options: str) -> subprocess.CompletedProcess:
        return run(["uv", "tool", "install", *options, url] if self.name == "uv" else
                   ["pipx", "install", *options, url], env)

    def entries(self, env: dict) -> dict[str, str]:
        """Each installed tool or venv and its version, from `uv tool list` or `pipx list --short`."""
        listed = run(["uv", "tool", "list"] if self.name == "uv" else ["pipx", "list", "--short"], env).stdout
        found = (line.split() for line in listed.splitlines() if line and not line.startswith(("-", " ")))
        return {words[0]: words[1].removeprefix("v") for words in found if len(words) == 2}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("manager", choices=["uv", "pipx"])
    parser.add_argument("--old", default=MAIN_BEFORE_RENAME, help="a release before 0.11, as v99.0.0")
    parser.add_argument("--new", help="this release, as v99.0.1 and v99.0.2 (default: this checkout)")
    parser.add_argument("--work", type=Path, help="an empty folder for the sandbox (default: a new temporary one)")
    a = parser.parse_args()
    for command in ("git", a.manager):
        if not shutil.which(command):
            sys.exit(f"{command} is not on PATH")
    new = a.new or subprocess.run(["git", "-C", ROOT, "stash", "create"], capture_output=True, text=True,
                                  check=True).stdout.strip() or "HEAD"
    work = (a.work or Path(tempfile.mkdtemp(prefix="crossover."))).resolve()
    home, repo = work / "home", work / "repo"
    manager = Manager(a.manager, work)
    env = {key: value for key, value in os.environ.items() if not key.startswith(("XDG_", "UV_", "PIPX_"))}
    env.update({key: str(value) for key, value in manager.env.items()})
    env.update(HOME=str(home), USERPROFILE=str(home), PATH=os.pathsep.join([str(manager.bin), env["PATH"]]),
               UV_CACHE_DIR=os.environ.get("UV_CACHE_DIR") or str(work / "uv-cache"))
    config = home / ".config/agent-sync/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("\n".join(f"{key} = false" for key in (
        "mirror_roles", "mirror_mcp", "mirror_skills", "status_line", "update_clis", "update_plugins",
        "update_mcp_programs", "notify")) + '\nagents = ["claude"]\nskill_packages = []\n', encoding="utf-8",
        newline="\n")
    repo.mkdir()
    subprocess.run(["git", "init", "-q", repo], check=True, env=env)
    print(f"== {run([a.manager, '--version'], env).stdout.strip()}; old {a.old}, new {new}; sandbox {work}")
    release(repo, a.old, "99.0.0", env)
    release(repo, new, "99.0.1", env)

    def program(name: str) -> str:
        return shutil.which(name, path=str(manager.bin)) or str(manager.bin / name)

    def upkeep(step: str) -> str:
        """`agent-sync run --force` through the installed program, while a `review` from the install runs."""
        print(f"== {step}", flush=True)
        review = subprocess.Popen([program("agent-sync"), "review", "--no-open"], env=env, cwd=home,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  encoding="utf-8")
        try:
            check(review.stdout.readline().startswith("http"), "agent-sync review serves its page")
            done = run([program("agent-sync"), "run", "--force", "--echo"], env, cwd=home)
            check(review.poll() is None, "the review is still running")
        finally:
            review.kill()
            review.wait()
        return done

    def works(version: str) -> None:
        check(run([program("agent-sync"), "--version"], env).stdout.strip() == f"agent-sync {version}",
              f"agent-sync --version is {version}")
        check(run([program("agent-sync-statusline")], env).returncode == 0, "agent-sync-statusline runs")

    print("== a git copy of the old release, as agent-sync", flush=True)
    check(manager.install(f"git+{repo.as_uri()}@v99.0.0", env).returncode == 0, f"{a.manager} installs v99.0.0")
    check(manager.entries(env) == {"agent-sync": "99.0.0"}, "agent-sync 99.0.0 is the only entry")

    done = upkeep("the old copy updates itself to v99.0.1 of the new release")
    if a.manager == "uv":
        # uv names the tool after the package, and won't give a new tool programs another tool owns without --force,
        # which agent-sync before 0.11 doesn't pass. The run fails and leaves the old copy as it was.
        check(done.returncode == 1 and "already exist" in done.stdout and "--force` to overwrite" in done.stdout,
              "uv refuses: the programs belong to the tool agent-sync")
        check(manager.entries(env) == {"agent-sync": "99.0.0"}, "agent-sync 99.0.0 is still the only entry")
        works("99.0.0")
        print("== what the changelog says to run once", flush=True)
        check(manager.install(f"git+{repo.as_uri()}@v99.0.1", env, "--force").returncode == 0,
              "uv tool install --force installs v99.0.1")
    else:
        check(done.returncode == 0, f"agent-sync run exits 0 (exit {done.returncode})")
        check("agent-sync: 99.0.0 -> 99.0.1" in done.stdout, "it reports the update")
    check(manager.entries(env).get("kasakir-agent-sync") == "99.0.1", "kasakir-agent-sync 99.0.1 is installed")
    works("99.0.1")

    release(repo, new, "99.0.2", env)
    done = upkeep("the new copy's first run: it removes the old entry and updates itself to v99.0.2")
    check(done.returncode == 0, f"agent-sync run exits 0 (exit {done.returncode})")
    check(f"removed the old {a.manager} entry agent-sync" in done.stdout, "it reports removing the old entry")
    check("agent-sync: 99.0.1 -> 99.0.2" in done.stdout, "it reports the update")
    check(manager.entries(env) == {"kasakir-agent-sync": "99.0.2"}, "kasakir-agent-sync 99.0.2 is the only entry")
    check(sorted(p.name for p in manager.tools.iterdir() if not p.name.startswith(".")) == ["kasakir-agent-sync"],
          f"{manager.tools.name} holds only kasakir-agent-sync")
    works("99.0.2")

    done = upkeep("the run after that changes nothing")
    check(done.returncode == 0, f"agent-sync run exits 0 (exit {done.returncode})")
    # The screen counts lines that mean nothing changed (0.17.0); the log keeps each one.
    logs = Path(home).rglob("agent-sync.log")
    logged = "".join(log.read_text(encoding="utf-8-sig", errors="replace") for log in logs)
    check("agent-sync 99.0.2 is the latest release" in done.stdout + logged, "it finds no newer release")
    check(not re.search(r"\bran\b|removed", done.stdout), "it runs no command and removes nothing")
    check(manager.entries(env) == {"kasakir-agent-sync": "99.0.2"}, "kasakir-agent-sync 99.0.2 is the only entry")
    works("99.0.2")

    print(f"== {len(failures)} check(s) failed: {failures}" if failures else "== every check passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
