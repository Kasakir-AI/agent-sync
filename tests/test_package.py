import importlib.util
import io
import re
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
