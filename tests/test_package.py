import hashlib
import importlib.util
import io
import re
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

from agent_sync import __version__

ROOT = Path(__file__).parents[1]
REPO = "https://github.com/Kasakir-AI/agent-sync/blob/main/"


def test_readme_links_work_from_pypi():
    """PyPI shows README.md as the project page, where a link relative to the repository leads nowhere."""
    links = re.findall(r"\]\(([^)\s]+)\)", (ROOT / "README.md").read_text(encoding="utf-8"))
    assert links
    assert [link for link in links if not link.startswith(("https://", "#"))] == []
    missing = [link for link in links if link.startswith(REPO) and not (ROOT / link.removeprefix(REPO)).exists()]
    assert missing == []


def load_release():
    spec = importlib.util.spec_from_file_location("release", ROOT / "scripts/release.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def built(dist: Path, version: str, *, name="kasakir-agent-sync", files=("review.html", "skill_catalog.json")):
    stem = f"{name.replace('-', '_')}-{version}"
    dist.mkdir()
    with zipfile.ZipFile(dist / f"{stem}-py3-none-any.whl", "w") as wheel:
        wheel.writestr(f"{stem}.dist-info/METADATA", f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n")
        for file in files:
            wheel.writestr(f"agent_sync/{file}", "x")
    with tarfile.open(dist / f"{stem}.tar.gz", "w:gz") as sdist:
        for file in ("pyproject.toml", *files):
            info = tarfile.TarInfo(f"{stem}/agent_sync/{file}" if file in files else f"{stem}/{file}")
            sdist.addfile(info, io.BytesIO())


def test_a_release_tag_must_name_the_version_it_builds(tmp_path):
    release = load_release()
    built(tmp_path / "dist", __version__)
    assert release.check(f"v{__version__}", tmp_path / "dist") == []
    assert release.check("v99.0.0", tmp_path / "dist") == [
        f"the tag v99.0.0 is not v{__version__}, the version in agent_sync/__init__.py"]


@pytest.mark.parametrize("broken", ["old name", "no catalog"])
def test_a_release_needs_both_files_under_the_published_name_with_the_runtime_files(tmp_path, broken):
    release = load_release()
    built(tmp_path / "dist", __version__, **({"name": "agent-sync"} if broken == "old name" else
                                              {"files": ("review.html",)}))
    assert release.check(f"v{__version__}", tmp_path / "dist")
    assert release.main(["check", f"v{__version__}", str(tmp_path / "dist")]) == 1


def test_release_notes_are_the_versions_changelog_section(tmp_path):
    release = load_release()
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("# Changelog\n\n## Unreleased\n\n- next\n\n## 1.2.0 (2026-11-28)\n\n**Big**\n\n- one\n"
                         "- two\n\n## 1.1.0 (2026-11-01)\n\n- older\n")
    assert release.notes("v1.2.0", changelog) == "**Big**\n\n- one\n- two"
    assert release.notes("v1.1.0", changelog) == "- older"
    assert release.notes("v1.3.0", changelog) == ""
    assert release.notes("v0.10.1").startswith("**")         # the real changelog's last release


TAP = "https://github.com/Kasakir-AI/agent-sync/archive/refs/tags"
# The head of the tap's Formula/agent-sync.rb, with a resource, whose url and sha256 are its own
FORMULA = f"""class AgentSync < Formula
  include Language::Python::Virtualenv

  desc "Keep AI coding agents in step: skills, plugins, MCP servers, memory and CLIs"
  homepage "https://github.com/Kasakir-AI/agent-sync"
  url "{TAP}/v0.10.1.tar.gz"
  sha256 "{'e' * 64}"
  license "MIT"

  depends_on "python@3.14"

  resource "helper" do
    url "https://files.pythonhosted.org/packages/helper-1.0.tar.gz"
    sha256 "{'1' * 64}"
  end
end
"""


def test_the_formula_moves_to_the_release_archive_and_keeps_the_rest(tmp_path):
    release = load_release()
    path = tmp_path / "agent-sync.rb"
    path.write_bytes(FORMULA.encode())
    assert release.main(["formula", str(path), f"{TAP}/v0.11.1.tar.gz", "a" * 64]) == 0
    assert path.read_bytes().decode() == FORMULA.replace(f"{TAP}/v0.10.1", f"{TAP}/v0.11.1").replace("e" * 64,
                                                                                                    "a" * 64)


def test_a_formula_already_at_the_release_is_left_as_it_is(tmp_path):
    release = load_release()
    path = tmp_path / "agent-sync.rb"
    path.write_bytes(FORMULA.encode())
    before = path.stat().st_mtime_ns
    assert release.formula(path, f"{TAP}/v0.10.1.tar.gz", "e" * 64) == []
    assert path.stat().st_mtime_ns == before and path.read_bytes().decode() == FORMULA


def release_jobs() -> tuple[str, dict[str, str]]:
    """release.yml's text, and each job's lines (those under `jobs:`, two spaces in) by its name."""
    text = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8-sig")
    jobs = text.split("\njobs:\n", 1)[1]
    return text, dict(re.findall(r"^  ([\w-]+):\n((?:(?:    .*)?\n)*)", jobs, re.MULTILINE))


def test_the_tap_moves_only_after_pypi_takes_the_release_and_only_with_its_own_key():
    text, jobs = release_jobs()
    assert set(jobs) == {"build", "publish", "homebrew"}
    homebrew = jobs["homebrew"]
    for line in ("needs: publish", "environment: homebrew", "permissions: {}"):
        assert f"\n    {line}\n" in f"\n{homebrew}"
    assert [name for name, job in jobs.items() if "HOMEBREW_TAP_DEPLOY_KEY" in job] == ["homebrew"]
    install, test, push = (homebrew.index(step) for step in ("brew install --build-from-source", "brew test",
                                                             "git -C \"$TAP\" push"))
    assert install < test < push
    actions = re.findall(r"uses: (\S+)", text)
    pinned = re.compile(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}")      # owner/repo[/path]@commit
    assert actions and [action for action in actions if not pinned.fullmatch(action)] == []


def test_the_github_release_is_never_made_by_the_workflow():
    """The maintainer's account makes the GitHub release, with the run's `dist` artifact: a release by
    github-actions[bot] would credit a bot."""
    text, jobs = release_jobs()
    assert "contents: write" not in text and "gh release" not in text
    assert "name: dist" in jobs["build"]


@pytest.mark.parametrize("url, sha256, text, problem", [
    (f"{TAP}/v0.11.1.zip", "a" * 64, FORMULA, "is not the https URL of a .tar.gz"),
    (f"{TAP}/v0.11.1.tar.gz", "A" * 64, FORMULA, "is not a SHA-256 in hex"),
    (f"{TAP}/v0.11.1.tar.gz", "a" * 63, FORMULA, "is not a SHA-256 in hex"),
    (f"{TAP}/v0.11.1.tar.gz", "a" * 64, FORMULA.replace("  url", "  # url", 1), 'has 0 lines `  url "..."`'),
    (f"{TAP}/v0.11.1.tar.gz", "a" * 64, FORMULA + f'  sha256 "{"b" * 64}"\n', 'has 2 lines `  sha256 "..."`'),
])
def test_a_formula_the_release_cant_name_is_not_written(tmp_path, url, sha256, text, problem):
    release = load_release()
    path = tmp_path / "agent-sync.rb"
    path.write_bytes(text.encode())
    problems = release.formula(path, url, sha256)
    assert len(problems) == 1 and problem in problems[0]
    assert path.read_bytes().decode() == text
    assert release.main(["formula", str(path), url, sha256]) == 1


def fake_gh(monkeypatch, release, *, files=None, run_passes=True, author="Kasakir-AI", login="Kasakir-AI",
            run_tree="t1", pypi=None):
    """A stand-in for gh: one release workflow run whose `dist` holds `files`; records what was released."""
    made = {}

    def gh(*args):
        match args:
            case ("repo", "view", *_):
                return '{"nameWithOwner": "Kasakir-AI/agent-sync", "owner": {"login": "Kasakir-AI"}}'
            case ("api", "repos/Kasakir-AI/agent-sync/contents/CHANGELOG.md?ref=v0.11.1", *_):
                return (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
            case ("api", "user", *_):
                return login + "\n"
            case ("run", "view", "7", *_):
                return '{"headSha": "abc", "event": "push", "workflowName": "release"}'
            case ("api", "repos/Kasakir-AI/agent-sync/commits/abc", *_):
                return run_tree + "\n"
            case ("api", "repos/Kasakir-AI/agent-sync/commits/v0.11.1", *_):
                return "t1\n"
            case ("run", "list", *_):
                return '[{"databaseId": 7}]'
            case ("run", "watch", "7", "--exit-status"):
                if not run_passes:
                    raise subprocess.CalledProcessError(1, ["gh", *args])
                return ""
            case ("run", "download", "7", "--name", "dist", "--dir", folder):
                Path(folder).mkdir()
                for name in files or ():
                    (Path(folder) / name).write_bytes(name.encode())
                return ""
            case ("release", "create", tag, *rest):
                made["tag"], made["args"] = tag, rest
                made["files"] = {Path(p).name: Path(p).read_bytes() for p in rest if Path(p).parent.name == "dist"}
                return ""
            case ("release", "view", *_):
                return author + "\n"
        raise AssertionError(args)

    monkeypatch.setattr(release, "gh", gh)
    monkeypatch.setattr(release, "pypi_sums", lambda version: pypi or {
        name: hashlib.sha256(name.encode()).hexdigest() for name in DIST_0_11_1})
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    return made


DIST_0_11_1 = ["kasakir_agent_sync-0.11.1-py3-none-any.whl", "kasakir_agent_sync-0.11.1.tar.gz"]


def test_publish_makes_the_release_with_the_runs_files_and_their_sums(monkeypatch):
    release = load_release()
    made = fake_gh(monkeypatch, release, files=DIST_0_11_1)
    assert release.main(["publish", "v0.11.1"]) == 0
    assert made["tag"] == "v0.11.1" and "--verify-tag" in made["args"]
    assert sorted(made["files"]) == sorted([*DIST_0_11_1, "SHA256SUMS"])
    sums = made["files"]["SHA256SUMS"].decode().splitlines()
    assert sums == [f"{hashlib.sha256(name.encode()).hexdigest()}  {name}" for name in sorted(DIST_0_11_1)]


@pytest.mark.parametrize("setup, problem", [
    ({"env": True}, "never from a workflow"),
    ({"run_passes": False}, "did not pass"),
    ({"files": DIST_0_11_1[:1]}, "not ['kasakir_agent_sync-0.11.1-py3-none-any.whl'"),
    ({"author": "github-actions[bot]"}, "made by github-actions[bot], not Kasakir-AI"),
    ({"login": "someone-else"}, "signed in as someone-else, not Kasakir-AI"),
    ({"run_tree": "t0"}, "is not a release workflow run of v0.11.1's files"),
    ({"pypi": {"other.whl": "0"}}, "are not the ones PyPI has for 0.11.1"),
])
def test_publish_refuses_a_workflow_a_failed_run_other_files_and_a_bot(monkeypatch, capsys, setup, problem):
    release = load_release()
    fake_gh(monkeypatch, release, files=setup.get("files", DIST_0_11_1), run_passes=setup.get("run_passes", True),
            author=setup.get("author", "Kasakir-AI"), login=setup.get("login", "Kasakir-AI"),
            run_tree=setup.get("run_tree", "t1"), pypi=setup.get("pypi"))
    if setup.get("env"):
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert release.main(["publish", "v0.11.1"]) == 1
    assert problem in capsys.readouterr().err


def test_readme_says_when_pypi_shows_an_older_readme(monkeypatch, capsys):
    release = load_release()
    current = (ROOT / "README.md").read_text(encoding="utf-8")
    monkeypatch.setattr(release, "pypi_readme", lambda: ("0.11.2", current))
    assert release.main(["readme"]) == 0
    monkeypatch.setattr(release, "pypi_readme", lambda: ("0.11.2", current + "older text"))
    assert release.main(["readme"]) == 1
    assert "shows the README of 0.11.2" in capsys.readouterr().err
