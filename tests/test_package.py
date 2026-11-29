import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
REPO = "https://github.com/Kasakir-AI/agent-sync/blob/main/"


def test_readme_links_work_from_pypi():
    """PyPI shows README.md as the project page, where a link relative to the repository leads nowhere."""
    links = re.findall(r"\]\(([^)\s]+)\)", (ROOT / "README.md").read_text(encoding="utf-8"))
    assert links
    assert [link for link in links if not link.startswith(("https://", "#"))] == []
    missing = [link for link in links if link.startswith(REPO) and not (ROOT / link.removeprefix(REPO)).exists()]
    assert missing == []
