# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""``template_figures.py`` is run by hand, so this keeps it working."""

import json
import pathlib
import subprocess
import sys

import pytest

SCRIPT = pathlib.Path(__file__).with_name("template_figures.py")


def _run(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True
    )


@pytest.mark.live_solve
def test_it_writes_the_figures_and_where_they_came_from(tmp_path):
    done = _run("solve", tmp_path, "eh_microgrid")
    assert done.returncode == 0, done.stdout[-2000:]
    found = json.loads((tmp_path / "eh_microgrid.json").read_text())
    assert (found["template"], found["basis"]) == ("eh_microgrid", "a year")
    assert len(found["commit"]) == 40 and found["defaults_pack"]
    assert found["cost_total"] > 0 and sum(found["mwh"].values()) > 0
    assert (tmp_path / "eh_microgrid.nc").exists()


def test_an_unknown_template_is_refused_by_name(tmp_path):
    done = _run("study", tmp_path, "eh_nowhere")
    assert done.returncode == 2 and "no template eh_nowhere" in done.stderr
