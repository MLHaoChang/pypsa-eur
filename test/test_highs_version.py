# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The session hook installs the HiGHS that pixi.toml names. The lock, the pin files and the requirements are held to it
by pypsa-gui/backend/tests/test_desktop_environment.py.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_session_hook_installs_the_same_highs():
    pixi = (ROOT / "pixi.toml").read_text()
    hook = (ROOT / ".claude" / "hooks" / "session-start.sh").read_text()
    want = re.findall(r'^highspy = "==([\d.]+)"$', pixi, re.M)
    assert len(want) == 1
    assert re.findall(r'"highspy==([^"]+)"', hook) == want
