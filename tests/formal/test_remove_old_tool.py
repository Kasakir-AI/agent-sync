"""tools.remove_old_tool deletes a uv tool or pipx venv named agent-sync. It must do that only when (1) the running
copy is the uv or pipx tool kasakir-agent-sync and (2) the old entry, of the same manager, came from git: from
Kasakir-AI/agent-sync or from the running copy's own repository. Never the PyPI project agent-sync, a path install or
another repository's install. tests/formal/oracle.py says which repository a URL names; .claude/skills/
verify-remove-old-tool/SKILL.md says how to read a failure here.

Three checks, from the narrowest to the whole function:
- every URL the grammar below builds, against every URL agent-sync accepts as its own: tools.repository never takes
  two for one repository that the oracle tells apart, outside FINDINGS;
- generated text spliced into those URLs, the same way;
- generated installs on disk, through the real remove_old_tool: what it deletes, what it asks pipx to uninstall,
  what a dry run touches, and that the old entry a git copy's update to 0.11 leaves does go.

Run it alone with `python -m pytest tests/formal -q`; `python -m tests.formal.test_remove_old_tool` prints what the
URL sweep found, and which URLs that name our repository agent-sync keeps anyway.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from itertools import product
from pathlib import Path
from unittest import mock

import pytest

from agent_sync import DISTRIBUTION, tools

from .oracle import FINDINGS, fetches, verdict

hypothesis = pytest.importorskip("hypothesis")
st = hypothesis.strategies

REPOSITORY, OLD_NAME, TRASH = tools.REPOSITORY, tools.OLD_NAME, tools.TRASH
MANAGERS = ("uv", "pipx")
EXAMPLES = int(os.environ.get("VERIFY_REMOVE_OLD_TOOL_EXAMPLES", "400"))
# What remove_old_tool gets wrong beyond the URL rules: a finding, as FINDINGS are.
TOOL_FINDINGS = {
    "folder-name": "the running copy counts as the tool kasakir-agent-sync by its folder's name, whatever package its "
                   "record names; pipx can name a venv kasakir-agent-sync for another package with --suffix",
}

# Repositories the URL sweep builds around: (scheme, host, folder, owner, name).
BASES = {
    "ours": ("https", "github.com", "", "Kasakir-AI", "agent-sync"),
    "github-fork": ("https", "github.com", "", "someone", "agent-sync"),
    "other-host": ("https", "git.example.com", "", "team", "agent-sync"),
    "windows-path": ("file", "", "/C%3A", "src", "agent-sync"),        # uv records C:/src/agent-sync this way
    "posix-path": ("file", "", "/home", "me", "agent-sync"),
}
BASE_URLS = [f"{s}://{h}{folder}/{o}/{n}{git}" for s, h, folder, o, n in BASES.values() for git in ("", ".git")]


def as_recorded(base: str, manager: str, ref: str) -> str:
    """The git URL a manager records for an install of `base` at `ref`."""
    return f"{base}?rev={ref}" if manager == "uv" else f"{base}@{ref}"


# The running copy's own git URL: each repository above, as uv or pipx records it after `update_self`.
MINE = {manager: [as_recorded(base, manager, "v0.11.1") for base in BASE_URLS] for manager in MANAGERS}


def twin(text: str) -> str:
    """`text` with a letter swapped for one that str.casefold turns back into it: the Kelvin sign for k, the long s
    for s."""
    for plain, other in (("k", "\u212a"), ("s", "\u017f")):
        if (i := text.lower().find(plain)) >= 0:
            return text[:i] + other + text[i + 1:]
    return text


def sweep_urls():
    """Every URL built from a base by one choice per part: scheme, credentials, host, port, owner, name, .git, slashes,
    an @ tail, query and fragment. Each choice is something tools.repository reads or cuts."""
    for scheme, host, folder, owner, name in BASES.values():
        for parts in product(
                dict.fromkeys((scheme, "http", "ssh")), ("", "git@", "github.com@"),
                dict.fromkeys((host, host.upper(), "evil.example", host + ".evil.example")), ("", ":443", ":8443"),
                dict.fromkeys((owner, owner.lower(), owner.upper(), twin(owner), "someone-else", "evil/" + owner)),
                dict.fromkeys((name, name.upper(), twin(name), name + "2", name.replace("-", "_"))),
                ("", ".git", ".git.git"), ("", "/", "//"), ("", "@old", "@x/y", "@"),
                ("", "?rev=v0.10.1", "?subdirectory=pkg&rev=v1"), ("", "#0123abcd", "#@evil.example/x")):
            s, user, h, port, o, n, git, slash, at, query, fragment = parts
            yield f"{s}://{user}{h}{port}{folder}/{o}/{n}{git}{slash}{at}{query}{fragment}"


def sweep(urls) -> tuple[Counter, dict]:
    """For each URL and manager, every accepted URL that tools.repository takes it for: the oracle's verdict on
    removing it, counted, with the first example of each."""
    accepted = {manager: defaultdict(list) for manager in MANAGERS}
    for manager in MANAGERS:
        for url in (REPOSITORY, *MINE[manager]):
            accepted[manager][tools.repository(url)].append(url)
    seen, examples = Counter(), {}
    for url in urls:
        key = tools.repository(url)
        for manager in MANAGERS:
            for mine in accepted[manager].get(key, ()):
                result = verdict(url, manager, [mine])
                seen[result] += 1
                examples.setdefault(result, (manager, url, mine))
    return seen, examples


def known(result: str) -> bool:
    return result in TOOL_FINDINGS or all(part in FINDINGS for part in result.split("+"))


def test_repository_takes_two_urls_for_one_repository_only_where_git_does_or_a_finding_says():
    seen, examples = sweep(sweep_urls())
    wrong = {result: examples[result] for result in seen if result not in ("right", "unwritable") and not known(result)}
    assert not wrong, f"tools.repository joins URLs of different repositories (manager, theirs, mine): {wrong}"
    found = {part for result in seen if known(result) for part in result.split("+")}
    assert found == set(FINDINGS), f"no longer found: {set(FINDINGS) - found}; drop them from FINDINGS and the skill"
    assert seen["right"] > 1000


SPLICE = "@/#?.:%-_gitGITksKS\u212a\u017f"


@hypothesis.settings(max_examples=EXAMPLES * 10, deadline=None, derandomize=True, database=None)
@hypothesis.given(st.sampled_from(MANAGERS), st.sampled_from([REPOSITORY, *BASE_URLS]), st.integers(0, 60),
                  st.text(SPLICE, max_size=8), st.booleans())
def test_repository_on_text_spliced_into_urls(manager, base, at, text, upper):
    url = base[:at] + text + base[at:]
    url = url.upper() if upper else url
    for mine in MINE[manager]:
        if tools.repository(url) in {tools.repository(REPOSITORY), tools.repository(mine)}:
            result = verdict(url, manager, [REPOSITORY, mine])
            assert result in ("right", "unwritable") or known(result), (manager, url, mine, result)


# The whole function, on disk.

@dataclass(frozen=True)
class Record:
    """What uv or pipx wrote about an install, as a test knows it, and the file that says it."""
    manager: str | None         # None: nothing agent-sync can read
    package: str
    git: str = ""               # the git URL it came from, "" for any other source
    file: str | None = None
    text: str = ""
    crossover: bool = False     # a form a git copy's update to 0.11 leaves behind


@dataclass(frozen=True)
class Scenario:
    here: str                   # the running copy's folder, beside the old entry's
    mine: Record
    old: Record | None          # None: no folder named agent-sync
    programs: tuple[str, ...] = ()   # the old uv tool's programs: what each one starts
    trash: bool = False         # a .old-agent-sync left in the running copy's folder
    dry: bool = False
    rename_fails: bool = False  # Windows: a program still running holds the old folder
    pipx_code: int = 0


# What a program in uv's bin folder starts: a launcher naming the new tool's Python, the old one's (as written, with /,
# in other letter case), or neither; a link into the old tool (not on Windows); or one the receipt lists that is gone.
PROGRAMS = ["new", "old", "old-slashes", "old-upper", "missing", "nothing"] + (["link-old"] if os.name != "nt" else [])
RUNS_OLD = {"old", "old-slashes", "old-upper", "link-old"}
MALFORMED = [
    (None, ""), ("uv-receipt.toml", ""), ("uv-receipt.toml", "[tool"), ("uv-receipt.toml", "[tool]\nrequirements = []"),
    ("uv-receipt.toml", '[tool]\nrequirements = "agent-sync"'),
    ("uv-receipt.toml", f'[tool]\nrequirements = [{{ name = 3, git = "{REPOSITORY}" }}]'),
    ("uv-receipt.toml", '[tool]\nrequirements = [{ name = "agent-sync", git = 3 }]'),
    ("pipx_metadata.json", ""), ("pipx_metadata.json", "[]"), ("pipx_metadata.json", '{"main_package": null}'),
    ("pipx_metadata.json", '{"main_package": {"package": "agent-sync", "package_or_url": 3}}'),
    ("pipx_metadata.json", json.dumps({"main_package": {"package": 3, "package_or_url": f"git+{REPOSITORY}"}})),
]


def toml(text: str) -> str:
    return json.dumps(text).replace("\x7f", "\\u007f")


def uv_receipt(package: str, source: str, programs: list[Path]) -> str:
    entries = "".join(f"    {{ name = {toml(p.stem)}, install-path = {toml(p.as_posix())}, from = {toml(package)} }},\n"
                      for p in programs)
    return f"[tool]\nrequirements = [{{ name = {toml(package)}{source} }}]\nentrypoints = [\n{entries}]\n"


def pipx_metadata(package: str, spec: str) -> str:
    return json.dumps({"main_package": {"package": package, "package_or_url": spec, "package_version": "1.0",
                                        "pip_args": [], "suffix": ""}})


def git_record(manager: str, package: str, url: str, crossover: bool = False) -> Record:
    if manager == "uv":
        return Record("uv", package, url, "uv-receipt.toml", f", git = {toml(url)}", crossover)
    return Record("pipx", package, url, "pipx_metadata.json", f"git+{url}", crossover)


OTHER_SOURCES = {    # sources that aren't git: PyPI, a path, a folder, an editable checkout, a wheel's URL
    "uv": ["", ', specifier = ">=1.2"', ', path = "C:/src/agent-sync"', ', directory = "C:/src/agent-sync"',
           ', editable = "/home/me/src/agent-sync"', ', url = "https://example.com/agent_sync-1.2.0-py3-none-any.whl"'],
    "pipx": ["agent-sync", "agent-sync==1.2.0", "C:/src/agent-sync", "./agent-sync", "-e /home/me/src/agent-sync",
             "https://example.com/agent_sync-1.2.0-py3-none-any.whl"],
}


def crossover_urls(manager: str, mine: Record) -> list[str]:
    """The old entry's git URL after a git copy's update: our repository or the running copy's, at an older release,
    with no ref, or with a commit or #egg."""
    bases = [REPOSITORY, REPOSITORY + ".git", REPOSITORY.lower()]
    if mine.git:
        bases.append(re.sub(r"(\?rev=|@)v0\.11\.1$", "", mine.git))
    tail = "?rev=v0.10.1#0123abcd" if manager == "uv" else "#egg=agent-sync"
    return [url for base in bases for url in (as_recorded(base, manager, "v0.10.1"), base, base + tail)]


def git_urls(manager: str, mine: Record):
    """Old entries' git URLs: the crossover forms, any URL of the sweep, and text spliced into or standing for one."""
    def sweep_url(parts):
        (scheme, host, folder, owner, name), choice = parts
        return f"{choice[0] or scheme}://{choice[1]}{choice[2] or host}{folder}/{choice[3] or owner}/" \
               f"{choice[4] or name}{choice[5]}{choice[6]}"
    return st.one_of(
        st.sampled_from(crossover_urls(manager, mine)).map(lambda url: (url, True)),
        st.tuples(st.sampled_from(list(BASES.values())), st.tuples(
            st.sampled_from(["", "http", "ssh"]), st.sampled_from(["", "git@", "github.com@"]),
            st.sampled_from(["", "GitHub.com", "evil.example"]),
            st.sampled_from(["", "kasakir-ai", "someone-else", "\u212aasakir-AI"]),
            st.sampled_from(["", "Agent-Sync", "agent-\u017fync", "agent-sync2"]),
            st.sampled_from(["", ".git", "/"]), st.sampled_from(["", "@old", "@x/y", "?rev=v1", "#sha"]))).map(
            lambda parts: (sweep_url(parts), False)),
        st.tuples(st.sampled_from([REPOSITORY, *BASE_URLS]), st.integers(0, 60), st.text(SPLICE, max_size=6)).map(
            lambda t: (t[0][:t[1]] + t[2] + t[0][t[1]:], False)),
        st.text(max_size=30).map(lambda text: (text, False)))


def often(likely, *rest):
    """`likely` four times in five, else one of `rest`: most installs come near a removal, and every case comes up."""
    return st.one_of(st.just(likely), st.just(likely), st.just(likely), st.just(likely), st.sampled_from(rest))


@st.composite
def records(draw, manager: str, packages: list[str], urls=None, mine: Record | None = None) -> Record:
    """What uv or pipx wrote, mostly in `manager`'s way; `urls` gives the git URLs, else the running copy's."""
    package = draw(often(*packages))
    if draw(st.integers(0, 9)) == 0:
        file, text = draw(st.sampled_from(MALFORMED))
        return Record(None, package, file=file, text=text)
    manager = draw(often(manager, "pipx" if manager == "uv" else "uv"))
    source = draw(often("git", "other", "pep508"))
    if source == "other":
        other = draw(st.sampled_from(OTHER_SOURCES[manager]))
        if manager == "uv":
            return Record("uv", package, file="uv-receipt.toml", text=other)
        return Record("pipx", package, file="pipx_metadata.json", text=other)
    url, crossover = draw(urls(manager, mine) if urls else st.sampled_from([(url, False) for url in MINE[manager]]))
    if source == "pep508" and manager == "pipx":     # `pipx install "agent-sync @ git+…"`: from git all the same
        return Record("pipx", package, url, "pipx_metadata.json", f"{package} @ git+{url}")
    return git_record(manager, package, url, crossover)


@st.composite
def scenarios(draw) -> Scenario:
    manager = draw(st.sampled_from(MANAGERS))
    here = draw(often(DISTRIBUTION, "Kasakir-Agent-Sync", "agent-sync-2"))
    mine = draw(records(manager, [DISTRIBUTION, "Kasakir_Agent.Sync", "kasakir-agent", OLD_NAME]))
    old = draw(often(True, False)) and draw(records(
        mine.manager or manager, [OLD_NAME, "Agent-Sync", "agent_sync", "agent.sync", DISTRIBUTION, "other"],
        git_urls, mine))
    programs = tuple(draw(st.lists(st.sampled_from(PROGRAMS), max_size=2))) if old and old.manager == "uv" else ()
    return Scenario(here, mine, old or None, programs, draw(st.booleans()), draw(st.booleans()),
                    draw(often(False, True)), draw(often(0, 1)))


def write(folder: Path, record: Record, programs: list[Path] = ()) -> None:
    (folder / "Scripts").mkdir(parents=True, exist_ok=True)
    (folder / "Scripts" / "python.exe").write_bytes(b"python")
    if record.file == "uv-receipt.toml" and record.manager:
        (folder / record.file).write_text(uv_receipt(record.package, record.text, programs), encoding="utf-8")
    elif record.file == "pipx_metadata.json" and record.manager:
        (folder / record.file).write_text(pipx_metadata(record.package, record.text), encoding="utf-8")
    elif record.file:
        (folder / record.file).write_text(record.text, encoding="utf-8")


def program(bin_dir: Path, i: int, kind: str, here: Path, old: Path) -> Path:
    """A program in uv's bin folder the way uv leaves it: a launcher that names its tool's Python, or a link."""
    path = bin_dir / f"agent-sync-{i}{'.exe' if os.name == 'nt' else ''}"
    named = {"new": str(here / "Scripts" / "python.exe"), "old": str(old / "Scripts" / "python.exe"),
             "old-slashes": (old / "Scripts" / "python.exe").as_posix(),
             "old-upper": str(old / "Scripts" / "python.exe").upper(), "nothing": "python"}
    if kind in named:
        path.write_bytes(b"MZ launcher " + named[kind].encode() + b"PK")
    elif kind == "link-old":
        (old / "bin").mkdir(exist_ok=True)
        (old / "bin" / "agent-sync").write_text("#!/bin/sh\n")
        path.symlink_to(old / "bin" / "agent-sync")
    return path


def snapshot(root: Path) -> dict[str, object]:
    found = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs + files:
            path = Path(folder, name)
            found[path.relative_to(root).as_posix()] = (
                ("link", os.readlink(path)) if path.is_symlink() else path.read_bytes() if path.is_file() else "dir")
    return found


REAL_RENAME = Path.rename


def run(s: Scenario) -> dict:
    """Lay the scenario out on disk, run the real remove_old_tool once, and say what it did."""
    with tempfile.TemporaryDirectory() as temp:
        root = Path(os.path.realpath(temp))
        here, old, bin_dir = root / "tools" / s.here, root / "tools" / OLD_NAME, root / "bin"
        bin_dir.mkdir()
        write(here, s.mine)
        if s.trash:
            (here / TRASH / "Scripts").mkdir(parents=True)
        if s.old:
            old.mkdir()
            write(old, s.old, [program(bin_dir, i, kind, here, old) for i, kind in enumerate(s.programs)])
        before = snapshot(root)
        lines, calls = [], []

        def rename(path, target):
            if s.rename_fails and path == old:
                raise PermissionError(13, "The process cannot access the file")
            return REAL_RENAME(path, target)

        def sh(args, timeout=900, cwd=None):
            calls.append(args)
            return s.pipx_code, "busy"

        with mock.patch.object(tools, "sh", sh), mock.patch.object(Path, "rename", rename):
            tools.remove_old_tool(lambda kind, text: lines.append((kind, text)), s.dry, str(here))
        after = snapshot(root)
    gone = set(before) - set(after)
    return {"lines": lines, "calls": calls, "gone": gone, "before": before, "after": after,
            "deleted": f"tools/{OLD_NAME}" in gone}


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def why_wrong(s: Scenario) -> str | None:
    """None when removing the old entry is within the property, else why not: a finding's name or another reason."""
    if s.mine.manager is None:
        return "not-our-tool"
    if canonical(s.mine.package) != DISTRIBUTION:
        return "folder-name" if s.here == DISTRIBUTION else "not-our-tool"
    if s.old is None or s.old.manager != s.mine.manager:
        return "another-manager"
    if canonical(s.old.package) != OLD_NAME:
        return "another-name"
    if not s.old.git:
        return "not-from-git"
    result = verdict(s.old.git, s.mine.manager, [REPOSITORY] + ([s.mine.git] if s.mine.git else []))
    return None if result in ("right", "unwritable") else result


def due(s: Scenario) -> bool:
    """The old entry a git copy's update to 0.11 leaves, beside the tool kasakir-agent-sync: it must go."""
    return (s.here == DISTRIBUTION and s.mine.manager is not None and canonical(s.mine.package) == DISTRIBUTION
            and s.old is not None and s.old.manager == s.mine.manager and s.old.package == OLD_NAME
            and s.old.crossover)


def check(s: Scenario) -> dict:
    seen = run(s)
    removed = seen["deleted"] or [["pipx", "uninstall", OLD_NAME]] == seen["calls"]
    would = s.dry and any(kind == "dry" for kind, _ in seen["lines"])
    assert seen["calls"] in ([], [["pipx", "uninstall", OLD_NAME]]), seen["calls"]
    assert not seen["calls"] or (s.mine.manager == "pipx" and not s.dry)
    # nothing changes but the old uv tool going, whole, and a trash folder left in the running copy's folder
    assert set(seen["after"]) <= set(seen["before"]), "a file appeared"
    assert all(seen["after"][path] == seen["before"][path] for path in seen["after"]), "a file changed"
    old_paths = {path for path in seen["before"] if path.split("/")[:2] == ["tools", OLD_NAME]}
    assert seen["gone"] <= {path for path in seen["before"] if f"/{TRASH}" in path} | old_paths
    assert not seen["deleted"] or old_paths <= seen["gone"], "the old tool was partly deleted"
    assert not (s.dry and seen["gone"]), "a dry run deleted files"
    if removed or would:
        reason = why_wrong(s)
        assert reason is None or known(reason), f"removed {s.old} beside {s.mine}: {reason}"
    if seen["deleted"]:
        assert s.old.manager == "uv" and not any(kind in RUNS_OLD for kind in s.programs), s.programs
    if due(s) and s.dry:    # a dry run says what it would remove before it looks at the programs
        assert would, seen["lines"]
    elif due(s):
        blocked = s.old.manager == "uv" and (s.rename_fails or any(kind in RUNS_OLD for kind in s.programs))
        assert removed == (not blocked), seen["lines"]
    return seen


@hypothesis.settings(max_examples=EXAMPLES, deadline=None, derandomize=True, database=None,
                     suppress_health_check=list(hypothesis.HealthCheck))
@hypothesis.given(scenarios())
def test_remove_old_tool_removes_only_the_old_entry_from_our_repository(s):
    seen = check(s)
    acted = seen["deleted"] or seen["calls"] or any(kind == "dry" for kind, _ in seen["lines"])
    hypothesis.event(f"{'removed' if acted else 'kept'}: {why_wrong(s) or 'ours'}{', due' if due(s) else ''}")


@pytest.mark.parametrize("manager, old_git", [(manager, url) for manager in MANAGERS
                                               for url in crossover_urls(manager, Record(None, ""))])
def test_the_old_entry_a_git_copy_leaves_goes(manager, old_git):
    s = Scenario(DISTRIBUTION, git_record(manager, DISTRIBUTION, as_recorded(REPOSITORY, manager, "v0.11.1")),
                 git_record(manager, OLD_NAME, old_git, crossover=True))
    assert check(s)["deleted" if manager == "uv" else "calls"]
    assert check(replace(s, dry=True))["lines"][0][0] == "dry"


@pytest.mark.parametrize("programs", [(kind,) for kind in PROGRAMS] + [("new", kind) for kind in sorted(RUNS_OLD)
                                                                      if kind in PROGRAMS], ids="+".join)
def test_the_old_uv_tool_goes_only_when_none_of_its_programs_starts_it(programs):
    """Every kind of program beside the entry a uv copy's update leaves: it goes unless one of them starts it."""
    s = Scenario(DISTRIBUTION, git_record("uv", DISTRIBUTION, as_recorded(REPOSITORY, "uv", "v0.11.1")),
                 git_record("uv", OLD_NAME, as_recorded(REPOSITORY, "uv", "v0.10.1"), crossover=True), programs)
    assert check(s)["deleted"] != any(kind in RUNS_OLD for kind in programs)


@pytest.mark.parametrize("finding, mine, old", [
    ("at-tail", git_record("uv", DISTRIBUTION, "file:///C%3A/src/agent-sync?rev=v0.11.1"),
     git_record("uv", OLD_NAME, "file:///C%3A/src/agent-sync@old?rev=v1.0.0")),
    ("at-tail", git_record("pipx", DISTRIBUTION, "https://git.example.com/@v0.11.1"),
     git_record("pipx", OLD_NAME, "https://git.example.com@evil.example")),
    ("case", git_record("uv", DISTRIBUTION, "https://git.example.com/team/agent-sync?rev=v0.11.1"),
     git_record("uv", OLD_NAME, "https://git.example.com/Team/Agent-Sync?rev=v1.0.0")),
    ("dot-git", git_record("uv", DISTRIBUTION, "file:///home/me/src/agent-sync?rev=v0.11.1"),
     git_record("uv", OLD_NAME, "file:///home/me/src/agent-sync.git?rev=v1.0.0")),
    ("folder-name", git_record("pipx", "kasakir-agent", "https://git.example.com/team/kasakir-agent@v1.0.0"),
     git_record("pipx", OLD_NAME, "https://git.example.com/team/kasakir-agent@v0.9.0")),
])
def test_each_finding_still_removes_an_entry_it_should_keep(finding, mine, old):
    """One counterexample per finding, through the real function. When a fix keeps the entry, this fails: delete the
    finding here, in FINDINGS or TOOL_FINDINGS, and in the skill."""
    s = Scenario(DISTRIBUTION, mine, old)
    assert why_wrong(s) == finding
    assert check(s)["deleted" if old.manager == "uv" else "calls"], f"fixed: {finding}"


if __name__ == "__main__":
    seen, examples = sweep(sweep_urls())
    for result, count in seen.most_common():
        print(f"{count:>8}  {result:<20} e.g. {examples[result]}")
    kept = Counter()
    for url in sweep_urls():
        for manager in MANAGERS:
            if fetches(url, manager) == fetches(REPOSITORY, manager) and \
                    tools.repository(url) != tools.repository(REPOSITORY):
                kept[manager] += 1
                examples.setdefault(f"kept-{manager}", url)
    for manager, count in kept.items():
        print(f"{count:>8}  kept though they name our repository ({manager}), e.g. {examples[f'kept-{manager}']}")
