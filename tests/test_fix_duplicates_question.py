"""`fix_duplicates` unset: upkeep asks once whether to remove exact duplicates. Yes saves true and No saves false,
so it is never asked again; with no answer the setting stays unset and nothing is removed."""
import pytest

from agent_sync import cli, duplicates, notify
from agent_sync.config import config_path, load
from tests.test_duplicates import loose_copy, package

QUESTION = cli.DUPLICATES.question


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setattr(cli, "online", lambda: True)
    monkeypatch.setattr(cli.tools, "skills", lambda *args: (0, "test"))
    monkeypatch.setattr(cli.membership, "available", lambda _: {})
    monkeypatch.setattr(cli, "update_skills", lambda *args: None)
    monkeypatch.setattr(notify, "in_terminal", lambda: True)
    config = config_path(tmp_path)
    config.parent.mkdir(parents=True)
    base = ('agents = ["claude", "codex"]\nskill_packages = []\nmirror_roles = false\nmirror_skills = false\n'
            "mirror_mcp = false\nstatus_line = false\nupdate_plugins = false\nupdate_clis = false\n"
            "update_mcp_programs = false\nupdate_self = false\nnotify = false\n")
    config.write_text(base)
    package(tmp_path, "someone/skills", ["grilling"])
    loose_copy(tmp_path, "grilling")
    prompts: list[str] = []

    def run(reply: str | BaseException = "") -> list[str]:
        """One upkeep run that answers the question with `reply` (an exception: no answer); returns the questions
        it asked."""
        prompts.clear()

        def ask(prompt):
            prompts.append(prompt)
            if not prompt.startswith(QUESTION):
                return ""
            if isinstance(reply, BaseException):
                raise reply
            return reply
        monkeypatch.setattr("builtins.input", ask)
        assert cli.main(["run", "--force"]) == 0
        return [prompt for prompt in prompts if prompt.startswith(QUESTION)]

    return tmp_path, config, base, run


def copy_kept(home) -> bool:
    return (home / ".codex/skills/grilling-copy").is_dir()


def test_yes_saves_true_and_removes_the_copy(setup):
    home, _, _, run = setup
    assert len(run("y")) == 1
    assert load(home=home).fix_duplicates is True and not copy_kept(home)
    assert run("n") == []


def test_no_saves_false_and_never_asks_again(setup):
    home, _, _, run = setup
    assert len(run("n")) == 1
    assert load(home=home).fix_duplicates is False and copy_kept(home)
    assert run("y") == [] and run("y") == []
    assert load(home=home).fix_duplicates is False and copy_kept(home)


def test_no_answer_stays_unset_removes_nothing_and_warns(setup, capsys):
    home, _, _, run = setup
    capsys.readouterr()
    assert len(run(EOFError())) == 1
    assert load(home=home).fix_duplicates is None and copy_kept(home)
    out = capsys.readouterr().out
    assert cli.DUPLICATES.title in out
    assert "Warning: Removing exact duplicates is waiting for your choice" in out      # with the run's warnings
    assert "WARN  Removing exact duplicates is waiting" in load(home=home).log_file.read_text(encoding="utf-8")
    assert len(run("y")) == 1                       # asked again next run
    assert load(home=home).fix_duplicates is True and not copy_kept(home)


@pytest.mark.parametrize("option, value", [("--approve", True), ("--keep", False)])
def test_the_inbox_buttons_save_the_answer(setup, option, value):
    home, _, _, run = setup
    run(EOFError())
    assert cli.main(["pending", option, duplicates.SETTING]) == 0
    assert load(home=home).fix_duplicates is value
    assert run("y") == []
    assert copy_kept(home) is not value


def test_the_inbox_question_has_turn_on_and_leave_it_off_buttons(setup, monkeypatch):
    _, config, base, run = setup
    config.write_text(base.replace("notify = false", "notify = true"))
    posted = []
    monkeypatch.setattr(cli.notify, "find_command", lambda name: name)
    monkeypatch.setattr(cli.notify, "_post_inbox", lambda command, cfg, log, body, digest: posted.append(body))
    monkeypatch.setattr(cli.notify, "_channel", lambda cfg: None)
    assert run() == []
    body = next(body for body in posted if cli.DUPLICATES.title in body)
    assert f"## {cli.DUPLICATES.title}" in body and "backs the copy up first" in body
    assert ":::run\nTurn on" in body and ":::run\nLeave it off" in body
    assert f"agent-sync pending --approve {duplicates.SETTING}" in body
    assert f"agent-sync pending --keep {duplicates.SETTING}" in body


@pytest.mark.parametrize("value", [True, False])
def test_an_explicit_setting_never_asks(setup, value):
    home, config, base, run = setup
    config.write_text(base + f"fix_duplicates = {str(value).lower()}\n")
    assert run() == []
    assert copy_kept(home) is not value


def test_a_dry_run_and_inventory_never_ask(setup, monkeypatch, capsys):
    home, _, _, _ = setup
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail(f"asked: {prompt}"))
    assert cli.main(["run", "--dry-run"]) == 0
    assert f"Would ask: {QUESTION}" in capsys.readouterr().out
    assert cli.main(["inventory"]) == 0
    assert copy_kept(home) and load(home=home).fix_duplicates is None
    assert "wait for your answer" in capsys.readouterr().out


@pytest.mark.parametrize("option, value", [("--approve", True), ("--keep", False)])
def test_the_answer_works_before_any_run_asked(setup, option, value):
    home, _, _, _ = setup
    assert cli.main(["pending", option, duplicates.SETTING]) == 0
    cfg = load(home=home)
    assert cfg.fix_duplicates is value and cfg.keep_installed == []


def test_an_answer_already_set_is_not_accepted_again(setup):
    home, config, base, _ = setup
    config.write_text(base + "fix_duplicates = true\n")
    assert cli.main(["pending", "--keep", duplicates.SETTING]) == 1
    assert load(home=home).fix_duplicates is True
