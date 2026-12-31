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


def _templates():
    from project_templates import eh_templates as T

    return sorted(T.BUILDERS)


@pytest.mark.parametrize("tid", _templates())
def test_every_template_can_be_measured(
    tid, client, tmp_projects_dir, bound_ctx, monkeypatch, tmp_path
):
    """Each opens as a project with its prices bound: what `solve` needs before it solves."""
    from tests import template_figures as F

    with F.open_as_project(tid, client, bound_ctx, monkeypatch, tmp_path) as (n, _cfg):
        assert len(n.buses) > 0
    checked = client.post("/api/simulation/preflight").json()
    binding = [
        i for i in checked.get("issues", []) if "binding" in str(i.get("code", ""))
    ]
    assert binding == [], (tid, binding)
