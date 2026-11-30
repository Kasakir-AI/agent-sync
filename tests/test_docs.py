"""The documents match the code: scripts/check_docs.py finds nothing, and it does find what it is there to find."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).parents[1]


def load_check():
    spec = importlib.util.spec_from_file_location("check_docs", ROOT / "scripts/check_docs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_documents_match_the_code():
    assert load_check().problems() == []


def test_the_check_finds_a_made_up_command_flag_or_setting(tmp_path, monkeypatch):
    check = load_check()
    known = check.commands()
    assert check.check_command(["run", "--dry-run"], known) is None
    assert check.check_command(["skill", "install", "--global", "docker-expert"], known) is None
    assert "no command 'sync'" in check.check_command(["sync"], known)
    assert "has no --fast" in check.check_command(["run", "--fast"], known)
    assert "no command 'skill bogus'" in check.check_command(["skill", "bogus"], known)
    assert check.check_command(["agents", "add", "gemini"], known) is None      # a positional, not a command
    doc = tmp_path / "doc.md"
    doc.write_text("Set `mirror_everything` and run `agent-sync review --all`. See [it](missing.md).\n"
                   "Run `agent-sync restore <name> --bogus`, see [here](#nowhere).\n\n"
                   "| `backup_days` | `14` | how long backups stay |\n| `mirror_memory` | `true` | share |\n",
                   encoding="utf-8", newline="\n")
    monkeypatch.setattr(check, "documents", lambda: [doc])
    monkeypatch.setattr(check, "ROOT", ROOT)
    found = "\n".join(check.problems())
    assert "`mirror_everything` is not a setting" in found
    assert "`agent-sync review` has no --all" in found
    assert "the link missing.md leads to no file" in found
    assert "`agent-sync restore` has no --bogus" in found
    assert "the link #nowhere leads to no heading" in found
    assert "`backup_days` defaults to 30, not `14`" in found
    assert "`mirror_memory` defaults to None, not `true`" in found


def test_a_number_the_code_changed_fails_until_the_documents_say_it(monkeypatch):
    check = load_check()
    pattern = r"\b45 days"
    monkeypatch.setattr(check, "FACTS", [(pattern, ["README.md"])])
    assert f"README.md: no {pattern!r}, the code's number" in check.problems()
