# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The figures of the shipped templates are locked (task 25, slice 1).

A change that moves a template's figure has to say so: it fails here until the lock file is written anew, and the
diff of that file is the before and after for the review.

Three locks, each a JSON file under ``tests/fixtures/template_figures/``:

* ``inputs.json``: what goes into the solve, read from the project the app makes of each template, without a solve.
  It runs with the quick tests.
* ``solved.json``: cost, CO2, energy and the sizes built, from the solve (``live_solve`` and ``slow``).
* ``study.json``: the Energy Hub study's verdict, hours without supply and cost, per stage where there are stages
  (``test_template_study_lock.py``, a file of its own so that the full run can work on both at once).

Write a lock anew, from ``pypsa-gui/backend``::

    TEMPLATE_LOCK_WRITE=1 python -m pytest tests/test_template_figures_lock.py -k inputs
    TEMPLATE_LOCK_WRITE=1 python -m pytest tests/test_template_figures_lock.py -k solved
    TEMPLATE_LOCK_WRITE=1 python -m pytest tests/test_template_study_lock.py
"""

from __future__ import annotations

import json
import math
import os
import pathlib

import numpy as np
import pandas as pd
import pytest

from tests import template_figures as F

LOCKS = pathlib.Path(__file__).parent / "fixtures" / "template_figures"
WRITE = os.environ.get("TEMPLATE_LOCK_WRITE") == "1"
#: Figures are kept to this many significant digits.
DIGITS = 9
COMPONENTS = ("Bus", "Carrier", "Generator", "Load", "Link", "Line", "Transformer", "StorageUnit", "Store",
              "GlobalConstraint")  # fmt: skip


def _templates() -> list[str]:
    from project_templates import eh_templates as T

    return sorted(T.BUILDERS)


def _kept(x: float) -> float:
    x = float(x)
    return x if x == 0.0 or not math.isfinite(x) else float(f"{x:.{DIGITS}g}")


def _sums(df: pd.DataFrame) -> dict[str, float]:
    """Per numeric column the sum of its finite values, and how many are not finite; columns of zeros are left out."""
    out: dict[str, float] = {}
    for col in sorted(map(str, df.columns)):
        values = pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=float)
        if df[col].dtype == object and np.isnan(values).all():
            continue
        finite = np.isfinite(values)
        if total := _kept(values[finite].sum()):
            out[col] = total
        if endless := int(np.isinf(values).sum()):
            out[f"{col}:endless"] = endless
    return out


def inputs_of(n) -> dict:
    """What the solve reads of the network: its time steps and, per kind of component, how many there are and the
    sum of every number they carry, fixed and by time step."""
    weights = n.snapshot_weightings
    out: dict = {
        "snapshots": len(n.snapshots),
        "periods": [int(p) for p in n.investment_periods],
        "hours": {c: _kept(weights[c].sum()) for c in weights.columns},
    }
    if len(n.investment_periods):
        years = n.investment_period_weightings
        out["period_weights"] = {c: [_kept(v) for v in years[c]] for c in years.columns}
    for name in COMPONENTS:
        c = n.c[name]
        if c.static.empty:
            continue
        by_time = {
            attr: _sums(df) for attr, df in sorted(c.dynamic.items()) if not df.empty
        }
        out[name] = {
            "count": len(c.static),
            "names": hash_of(sorted(map(str, c.static.index))),
            "fixed": _sums(c.static),
            "by_time_step": {
                attr: _kept(sum(s.values())) for attr, s in by_time.items() if s
            },
        }
    return out


def hash_of(names: list[str]) -> str:
    import hashlib

    return hashlib.sha256("\n".join(names).encode()).hexdigest()[:16]


def _differences(
    old, new, where: str = "", rel: float = 10.0 ** (1 - DIGITS), slack: float = 0.0
) -> list[str]:
    """Each figure that differs between two locks, as ``where: old -> new``. Numbers may differ by ``rel`` of their
    size or by ``slack``."""
    if isinstance(old, dict) and isinstance(new, dict):
        return [
            d
            for k in sorted({*old, *new})
            for d in _differences(old.get(k), new.get(k), f"{where}/{k}", rel, slack)
        ]
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [
            d
            for i, (a, b) in enumerate(zip(old, new))
            for d in _differences(a, b, f"{where}[{i}]", rel, slack)
        ]
    numbers = all(
        isinstance(x, (int, float)) and not isinstance(x, bool) for x in (old, new)
    )
    if numbers and math.isclose(old, new, rel_tol=rel, abs_tol=slack):
        return []
    return [] if old == new else [f"{where}: {old!r} -> {new!r}"]


def _locked(name: str, tid: str, found: dict, allowed: dict | None = None) -> None:
    """Hold ``found`` against the lock ``name`` for ``tid``, or write it there (``TEMPLATE_LOCK_WRITE=1``).
    ``allowed`` gives per top key of ``found`` the ``(rel, slack)`` a figure under it may differ by."""
    path = LOCKS / name
    lock = json.loads(path.read_text()) if path.exists() else {}
    if WRITE:
        lock[tid] = found
        LOCKS.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(sorted(lock.items())), indent=1) + "\n")
        return
    assert tid in lock, (
        f"{tid} has no figures in {path.name}: write the lock anew (see this file's head)"
    )
    old = lock[tid]
    moved = [
        d
        for k in sorted({*old, *found})
        for d in _differences(old.get(k), found.get(k), f"/{k}", *(allowed or {}).get(k, ()))
    ]  # fmt: skip
    assert not moved, (
        f"{len(moved)} figure(s) of {tid} moved against {path.name}. If that is meant, write the lock anew and "
        "show its diff in the pull request:\n" + "\n".join(moved[:40])
    )


@pytest.mark.parametrize("tid", _templates())
def test_the_inputs_of_a_template_are_as_locked(
    tid, client, tmp_projects_dir, bound_ctx, monkeypatch, tmp_path
):
    with F.open_as_project(tid, client, bound_ctx, monkeypatch, tmp_path) as (n, _cfg):
        found = inputs_of(n)
    _locked("inputs.json", tid, found)


#: A solve may stop at another plan within the solver's gap: 0.01 % of a figure, and what rounding leaves
#: (energy is kept to 0.1 MWh, a size to 0.001 MW).
SOLVED = {
    "cost_total": (1e-4, 0.0),
    "co2_t": (1e-4, 0.0),
    "mwh": (1e-4, 0.2),
    "built": (1e-4, 0.002),
}
#: What the figures script adds about the run, not about the template.
RUN_ONLY = ("commit", "changed_files", "seconds")


@pytest.mark.live_solve
@pytest.mark.slow
@pytest.mark.parametrize("tid", _templates())
def test_the_solved_figures_of_a_template_are_as_locked(
    tid, client, tmp_projects_dir, bound_ctx, monkeypatch, tmp_path
):
    """Cost, CO2, energy and the sizes built, as ``template_figures.py solve`` writes them. About a minute and a half
    a template on four cores."""
    out = tmp_path / "figures"
    out.mkdir()
    monkeypatch.setenv("FIGURES_OUT", str(out))
    F.test_solve(tid, client, tmp_projects_dir, bound_ctx, monkeypatch, tmp_path)
    found = json.loads((out / f"{tid}.json").read_text())
    _locked(
        "solved.json",
        tid,
        {k: v for k, v in found.items() if k not in RUN_ONLY},
        SOLVED,
    )


def test_the_lock_holds_every_template_and_no_other():
    """A new template comes with its figures, and one that is gone takes them along."""
    for name in ("inputs.json", "solved.json", "study.json"):
        assert sorted(json.loads((LOCKS / name).read_text())) == _templates()


def test_a_moved_figure_is_named_with_its_place():
    old = {"Generator": {"count": 2, "fixed": {"p_nom": 40.0, "capital_cost": 1.0}}}
    new = {
        "Generator": {
            "count": 2,
            "fixed": {"p_nom": 41.0, "capital_cost": 1.0 + 1e-12},
        },
        "Store": {"count": 1},
    }
    assert _differences(old, new) == [
        "/Generator/fixed/p_nom: 40.0 -> 41.0",
        "/Store: None -> {'count': 1}",
    ]


def test_a_size_is_held_closer_than_an_energy(tmp_path, monkeypatch):
    """0.15 MW more of a unit is a moved figure; 0.15 MWh over the years is rounding."""
    monkeypatch.setattr(f"{__name__}.LOCKS", tmp_path)
    monkeypatch.setattr(f"{__name__}.WRITE", False)
    old = {"mwh": {"pv": 1.0}, "built": {"pv": 1.0}}
    (tmp_path / "solved.json").write_text(json.dumps({"t": old}))
    _locked("solved.json", "t", {**old, "mwh": {"pv": 1.15}}, SOLVED)
    with pytest.raises(AssertionError, match="/built/pv: 1.0 -> 1.15"):
        _locked("solved.json", "t", {**old, "built": {"pv": 1.15}}, SOLVED)
