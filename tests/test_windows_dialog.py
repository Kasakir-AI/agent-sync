"""The Windows dialog's PowerShell script, run for real on Windows: it opens, lays out to a sensible size, and
reports the button clicked and the items checked. Each run saves a picture of the window; set
AGENT_SYNC_DIALOG_SHOTS to a folder to keep them (CI uploads that folder)."""
import os
import struct
import subprocess
from pathlib import Path

import pytest

from agent_sync import notify
from agent_sync.config import Config
from agent_sync.log import Log

pytestmark = pytest.mark.windows("runs Windows PowerShell and Windows Forms")
POPEN = subprocess.Popen        # the real one: conftest stops other tests from opening dialogs, which these must

SHOW = "[void]$form.ShowDialog()"
# Half a second after the window shows: save its picture, check the items named, then click the button named (or
# press Esc when none is). Script-scope variables, because a timer's handler runs after Shown's scope is gone.
DRIVE = r"""
$form.Add_Shown({
    $script:timer = New-Object System.Windows.Forms.Timer -Property @{ Interval = 500 }
    $script:timer.Add_Tick({
        $script:timer.Stop()
        $bitmap = New-Object System.Drawing.Bitmap $form.Width, $form.Height
        $form.DrawToBitmap($bitmap, (New-Object System.Drawing.Rectangle 0, 0, $form.Width, $form.Height))
        $bitmap.Save($env:AGENT_SYNC_SHOT)
        foreach ($index in ($env:AGENT_SYNC_CHECK -split ',' | Where-Object { $_ })) {
            $list.SetItemChecked([int]$index, $true) }
        $button = @($row.Controls | Where-Object { $_.Text -eq $env:AGENT_SYNC_CLICK })
        if ($button.Count) { $button[0].PerformClick() } else { $form.Close() }
    })
    $script:timer.Start()
})
"""


def png_size(path: Path) -> tuple[int, int]:
    return struct.unpack(">II", path.read_bytes()[16:24])


@pytest.mark.parametrize("name,title,text,buttons,default,items,check,click,expected", [
    ("removals", "3 changes to approve", notify.REMOVAL_PROMPT, [notify.APPROVE, notify.KEEP], notify.APPROVE,
     ["remove skill old-helper from Codex", "upgrade npm 11.6.0 -> 12.2.3 (a new major version)",
      "remove the MCP server stale-files from Claude Code, whose program is gone"],
     "0,2", notify.APPROVE, (notify.APPROVE, [0, 2])),
    ("removals-kept", "1 change to approve", notify.REMOVAL_PROMPT, [notify.APPROVE, notify.KEEP], notify.APPROVE,
     ["remove skill old-helper from Codex"], "0", notify.KEEP, (notify.KEEP, [0])),
    ("warnings", "agent-sync: 20 new warnings", "\n".join(f"warning {i}: something to read" for i in range(20)),
     ["OK"], "OK", None, "", "OK", ("OK", [])),
    ("question", "agent-sync: share memory notes?",
     "Share memory between the agents?\n\nPrivate notes stay where they are.", ["Share", "Don't share"],
     "Don't share", None, "", "Don't share", ("Don't share", [])),
    ("question-escape", "agent-sync: share memory notes?", "Share memory between the agents?",
     ["Share", "Don't share"], "Don't share", None, "", "", (None, [])),
])
def test_the_dialog_shows_and_reports_what_was_clicked(tmp_path, monkeypatch, name, title, text, buttons, default,
                                                        items, check, click, expected):
    assert SHOW in notify.WINDOWS_DIALOG
    monkeypatch.setattr(subprocess, "Popen", POPEN)
    monkeypatch.setattr(notify, "WINDOWS_DIALOG", notify.WINDOWS_DIALOG.replace(SHOW, DRIVE + SHOW))
    shots = Path(os.environ.get("AGENT_SYNC_DIALOG_SHOTS") or tmp_path)
    shots.mkdir(parents=True, exist_ok=True)
    shot = shots / f"{name}.png"
    monkeypatch.setenv("AGENT_SYNC_SHOT", str(shot))
    monkeypatch.setenv("AGENT_SYNC_CHECK", check)
    monkeypatch.setenv("AGENT_SYNC_CLICK", click)
    log = Log(Config(home=tmp_path).log_file)
    assert notify._windows_dialog(log, title, text, buttons, default, items) == expected
    width, height = png_size(shot)
    assert 440 <= width <= 2400 and 150 <= height <= 2100, (width, height)     # 100% to 300% scaling
