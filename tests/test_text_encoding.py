"""Every text file agent-sync reads or writes names its encoding, and every one it writes names its line ending.
Without an encoding, Windows uses the console code page (cp1252): a note with an em dash or an emoji fails to read,
and what is written can't be read back on macOS. Without a line ending, Windows writes \\r\\n."""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCES = sorted([*(ROOT / "agent_sync").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")])
TEMP_FILES = ("NamedTemporaryFile", "TemporaryFile", "SpooledTemporaryFile")


def mode_of(call: ast.Call, position: int, default: str) -> str | None:
    """The call's mode argument as written, `default` when it has none, or None when it isn't a plain string."""
    node = next((kw.value for kw in call.keywords if kw.arg == "mode"),
                call.args[position] if len(call.args) > position else None)
    if node is None:
        return default
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def text_call(call: ast.Call) -> tuple[bool, bool]:
    """Whether the call opens a file as text, and whether it writes."""
    func = call.func
    name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
    if not isinstance(func, ast.Attribute) and name in ("read_text", "write_text"):
        return False, False             # a function of that name, not a file's method
    if name == "read_text":             # Path's first argument is the encoding; importlib.metadata's is a file name,
        return not call.args, False     # which it reads as UTF-8 itself
    if name == "write_text":            # Path's second argument is the encoding
        return len(call.args) < 2, True
    if name == "open":                  # builtin open(file, mode) and Path.open(mode)
        method = isinstance(func, ast.Attribute) and not (isinstance(func.value, ast.Name)
                                                          and func.value.id in ("os", "io"))
        mode = mode_of(call, 0 if method else 1, "r")
    elif name == "fdopen":
        mode = mode_of(call, 1, "r")
    elif name in TEMP_FILES:
        mode = mode_of(call, 0, "w+b")
    else:
        return False, False
    if mode is None or "b" in mode:
        return False, False
    return True, any(flag in mode for flag in "wax+")


def unportable(path: Path, root: Path = ROOT) -> list[str]:
    found = []
    for call in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
        if not isinstance(call, ast.Call):
            continue
        text, writes = text_call(call)
        named = {kw.arg for kw in call.keywords}
        missing = [arg for arg, needed in (("encoding", text), ("newline", text and writes))
                   if needed and arg not in named]
        if missing:
            found.append(f"{path.relative_to(root).as_posix()}:{call.lineno}: no {' or '.join(missing)}: "
                         f"{ast.unparse(call)[:80]}")
    return found


@pytest.mark.parametrize("path", SOURCES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_text_files_name_their_encoding_and_line_ending(path):
    assert unportable(path) == []


def test_the_check_finds_what_is_missing(tmp_path):
    sample = tmp_path / "sample.py"
    sample.write_text("\n".join((
        "p.read_text()",                                                        # 1: no encoding
        "p.read_text(encoding='utf-8')",
        "p.write_text(t, encoding='utf-8')",                                    # 3: no newline
        "open(f, 'wb')",
        "open(f)",                                                              # 5: no encoding
        "os.fdopen(fd, 'a', encoding='utf-8', newline='\\n')",
        "tempfile.NamedTemporaryFile(mode='w')",                                # 7: no encoding or newline
        "tempfile.NamedTemporaryFile()",
        "metadata.distribution('x').read_text('direct_url.json')",
        "write_text(rewrite)",
        "p.open('r+', encoding='utf-8')",                                       # 11: no newline
    )) + "\n", encoding="utf-8")
    assert [line.split(":", 2)[1:] for line in unportable(sample, tmp_path)] == [
        ["1", " no encoding: p.read_text()"],
        ["3", " no newline: p.write_text(t, encoding='utf-8')"],
        ["5", " no encoding: open(f)"],
        ["7", " no encoding or newline: tempfile.NamedTemporaryFile(mode='w')"],
        ["11", " no newline: p.open('r+', encoding='utf-8')"],
    ]
