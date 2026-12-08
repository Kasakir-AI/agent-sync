"""`fix_duplicates` unset: upkeep asks once whether to remove exact duplicates, and removes nothing until yes."""
import pytest

from agent_sync import cli, duplicates, notify, pending
from agent_sync.config import config_path, load
from tests.test_duplicates import loose_copy, package

QUESTION = "Turn on removing exact duplicates"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setattr(cli, "online", lambda: True)
    monkeypatch.setattr(cli.tools, "skills", lambda *args: (0, "test"))
    monkeypatch.setattr(cli.membership, "available", lambda _: {})
    monkeypatch.setattr(cli, "update_skills", lambda *args: None)
    monkeypatch.setattr(notify.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(notify.sys.stdout, "isatty", lambda: True)
    config = config_path(tmp_path)
    config.parent.mkdir(parents=True)
    base = ('agents = ["claude", "codex"]\nskill_packages = []\nmirror_roles = false\nmirror_skills = false\n'
            "mirror_mcp = false\nstatus_line = false\nupdate_plugins = false\nupdate_clis = false\n"
            "update_mcp_programs = false\nupdate_self = false\nnotify = false\n")
    config.write_text(base)
    package(tmp_path, "someone/skills", ["grilling"])
    loose_copy(tmp_path, "grilling")
    prompts: list[str] = []

    def run(reply: str = "") -> list[str]:
        """One upkeep run that answers the question with `reply`; returns the questions it asked."""
        prompts.clear()

        def ask(prompt):
            prompts.append(prompt)
            return reply if prompt.startswith(QUESTION) else ""
        monkeypatch.setattr("builtins.input", ask)
        assert cli.main(["run", "--force"]) == 0
        return [prompt for prompt in prompts if prompt.startswith(QUESTION)]

    return tmp_path, config, base, run


def asked_key(home) -> bool:
    return duplicates.SETTING in pending.load(load(home=home).state_dir)


def test_unset_asks_and_removes_nothing(setup):
    home, _, _, run = setup
    assert len(run("n")) == 1
    assert (home / ".codex/skills/grilling-copy").is_dir()
    assert asked_key(home) and load(home=home).fix_duplicates is None


def test_approving_turns_it_on_and_removes_the_copy(setup):
    home, _, _, run = setup
    assert len(run("y")) == 1
    assert (home / ".codex/skills/grilling-copy").is_dir()          # like any approval: the next run does it
    assert run() == []
    assert not (home / ".codex/skills/grilling-copy").exists()
    assert load(home=home).fix_duplicates is True and not asked_key(home)


def test_the_inbox_approve_button_turns_it_on(setup):
    home, _, _, run = setup
    run()
    assert cli.main(["pending", "--approve", duplicates.SETTING]) == 0
    assert load(home=home).fix_duplicates is True and not asked_key(home)
    assert run() == []
    assert not (home / ".codex/skills/grilling-copy").exists()


def test_keeping_leaves_it_off_and_never_asks_again(setup):
    home, _, _, run = setup
    run()
    assert cli.main(["pending", "--keep", duplicates.SETTING]) == 0
    cfg = load(home=home)
    assert cfg.fix_duplicates is False and cfg.keep_installed == [] and not asked_key(home)
    assert run() == [] and run() == []
    assert (home / ".codex/skills/grilling-copy").is_dir()


@pytest.mark.parametrize("value", [True, False])
def test_an_explicit_setting_never_asks(setup, value):
    home, config, base, run = setup
    config.write_text(base + f"fix_duplicates = {str(value).lower()}\n")
    assert run() == []
    assert (home / ".codex/skills/grilling-copy").is_dir() is not value
    assert not asked_key(home)


def test_a_dry_run_and_inventory_never_ask(setup, monkeypatch, capsys):
    home, _, _, _ = setup
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail(f"asked: {prompt}"))
    assert cli.main(["run", "--dry-run"]) == 0
    assert cli.main(["inventory"]) == 0
    assert (home / ".codex/skills/grilling-copy").is_dir() and not asked_key(home)
    assert "wait for your answer" in capsys.readouterr().out


@pytest.mark.parametrize("option, value", [("--approve", True), ("--keep", False)])
def test_the_answer_works_before_any_run_asked(setup, option, value):
    home, _, _, _ = setup
    assert not asked_key(home)
    assert cli.main(["pending", option, duplicates.SETTING]) == 0
    assert load(home=home).fix_duplicates is value and not asked_key(home)


def test_an_answer_already_set_is_not_accepted_again(setup):
    home, config, base, _ = setup
    config.write_text(base + "fix_duplicates = true\n")
    assert cli.main(["pending", "--keep", duplicates.SETTING]) == 1
    assert load(home=home).fix_duplicates is True


def test_a_setting_made_after_the_question_drops_it(setup):
    home, config, base, run = setup
    run()
    assert asked_key(home)
    config.write_text(base + "fix_duplicates = false\n")
    assert run() == []
    assert not asked_key(home)
