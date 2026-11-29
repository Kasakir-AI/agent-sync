"""Every text file agent-sync reads or writes names its encoding, and every one it writes names its line ending.
Without an encoding, Windows uses the console code page (cp1252): a note with an em dash or an emoji fails to read,
and what is written can't be read back on macOS. Without a line ending, Windows writes \\r\\n.

Every read accepts a UTF-8 byte order mark (`utf-8-sig`, which reads plain UTF-8 the same): Notepad and Windows
PowerShell 5's `Out-File` start a file with one, and `json.loads` and `tomllib` refuse it. Every write is plain
`utf-8`, without the mark, as the agents write their own files."""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCES = sorted([*(ROOT / "agent_sync").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")])
TEMP_FILES = ("NamedTemporaryFile", "TemporaryFile", "SpooledTemporaryFile")
READ, WRITE = "utf-8-sig", "utf-8"
UTF8 = {"utf-8", "utf8", "utf_8", "u8"}      # how Python spells plain UTF-8, in any case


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


def encoding_of(call: ast.Call, position: int | None = None) -> str | None:
    """The encoding the call names, lowercased, as a keyword or at `position`; None when it names none."""
    node = next((kw.value for kw in call.keywords if kw.arg == "encoding"),
                call.args[position] if position is not None and len(call.args) > position else None)
    return node.value.lower() if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def bom_problem(call: ast.Call) -> str | None:
    """Why the call would refuse a file that starts with a byte order mark, or None."""
    func = call.func
    if not isinstance(func, ast.Attribute):
        return None
    if func.attr == "decode" and encoding_of(call, 0) in (None, *UTF8):     # bytes.decode() is plain UTF-8
        return f"decodes without accepting a byte order mark (use {READ!r})"
    if func.attr == "load" and isinstance(func.value, ast.Name) and func.value.id == "tomllib":
        return f"tomllib.load reads plain UTF-8 (use tomllib.loads of a {READ!r} read)"
    return None


def unportable(path: Path, root: Path = ROOT) -> list[str]:
    found = []
    for call in ast.walk(ast.parse(path.read_text(encoding=READ), str(path))):
        if not isinstance(call, ast.Call):
            continue
        where = f"{path.relative_to(root).as_posix()}:{call.lineno}:"
        text, writes = text_call(call)
        named = {kw.arg for kw in call.keywords}
        missing = [arg for arg, needed in (("encoding", text), ("newline", text and writes))
                   if needed and arg not in named]
        if missing:
            found.append(f"{where} no {' or '.join(missing)}: {ast.unparse(call)[:80]}")
        elif text and (encoding_of(call) == READ if writes else encoding_of(call) in UTF8):
            # another encoding is a choice of its own: schtasks reads its task file as UTF-16
            found.append(f"{where} {'writes' if writes else 'reads'} with {encoding_of(call)!r}, not "
                         f"{WRITE if writes else READ!r}: {ast.unparse(call)[:80]}")
        if problem := bom_problem(call):
            found.append(f"{where} {problem}: {ast.unparse(call)[:80]}")
    return found


@pytest.mark.parametrize("path", SOURCES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_text_files_name_their_encoding_and_line_ending(path):
    assert unportable(path) == []


def test_the_check_finds_what_is_missing(tmp_path):
    sample = tmp_path / "sample.py"
    sample.write_text("\n".join((
        "p.read_text()",                                                        # 1: no encoding
        "p.read_text(encoding='utf-8-sig')",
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


def test_the_check_finds_a_read_that_refuses_a_byte_order_mark(tmp_path):
    sample = tmp_path / "sample.py"
    sample.write_text("\n".join((
        "p.read_text(encoding='utf-8')",                                        # 1: plain UTF-8 read
        "open(f, encoding='UTF-8')",                                            # 2: plain UTF-8 read
        "p.write_text(t, encoding='utf-8-sig', newline='\\n')",                 # 3: writes the mark
        "data.decode()",                                                        # 4: plain UTF-8
        "data.decode('utf-8')",                                                 # 5: plain UTF-8
        "data.decode('utf-8-sig')",
        "data.decode(errors='replace')",                                        # 7: plain UTF-8
        "data.decode('ascii')",
        "tomllib.load(file)",                                                   # 9: plain UTF-8
        "tomllib.loads(p.read_text(encoding='utf-8-sig'))",
        "json.loads(data)",
    )) + "\n", encoding="utf-8")
    assert [line.split(":", 3)[1:3] for line in unportable(sample, tmp_path)] == [
        ["1", " reads with 'utf-8', not 'utf-8-sig'"],
        ["2", " reads with 'utf-8', not 'utf-8-sig'"],
        ["3", " writes with 'utf-8-sig', not 'utf-8'"],
        ["4", " decodes without accepting a byte order mark (use 'utf-8-sig')"],
        ["5", " decodes without accepting a byte order mark (use 'utf-8-sig')"],
        ["7", " decodes without accepting a byte order mark (use 'utf-8-sig')"],
        ["9", " tomllib.load reads plain UTF-8 (use tomllib.loads of a 'utf-8-sig' read)"],
    ]
