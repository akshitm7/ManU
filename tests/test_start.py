import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


@pytest.mark.skipif(sys.platform != "win32", reason="Windows launcher")
def test_failed_install_is_tried_again(tmp_path):
    """pythonw.exe exists before the packages do, so it must not count as installed."""
    shutil.copy(ROOT / "start.cmd", tmp_path)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "setup.ps1").write_text(
        "Add-Content (Join-Path $env:USERPROFILE 'tries.txt') 'x'\n"
        "New-Item -Force -ItemType File (Join-Path $env:USERPROFILE '.united\\venv\\Scripts\\pythonw.exe') | Out-Null\n"
        "exit 1\n")
    for _ in range(2):
        r = subprocess.run(["cmd", "/c", str(tmp_path / "start.cmd")], env={**os.environ, "USERPROFILE": str(tmp_path)},
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        assert r.returncode == 1 and "Setup did not finish" in r.stdout
    assert (tmp_path / "tries.txt").read_text().split() == ["x", "x"]
