# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The figures of the shipped templates are locked (task 25, slice 1).

A change that moves a template's figure has to say so: it fails here until the lock file is written anew, and the
diff of that file is the before and after for the review.

Three locks, each a JSON file under ``tests/fixtures/template_figures/``:

* ``inputs.json``: what goes into the solve, read from the project the app makes of each template, without a solve:
  every unit with its values, the solver settings and the island file. It runs with the quick tests.
* ``solved.json``: cost, CO2, energy and the sizes built, from the solve (``live_solve`` and ``slow``).
* ``study.json``: the Energy Hub study's verdict, hours without supply and cost, per stage where there are stages
  (``test_template_study_lock.py``, a file of its own so that the full run can work on both at once).

Write a lock anew, from ``pypsa-gui/backend``::

    TEMPLATE_LOCK_WRITE=1 python -m pytest tests/test_template_figures_lock.py -k inputs
    TEMPLATE_LOCK_WRITE=1 python -m pytest tests/test_template_figures_lock.py -k solved
    TEMPLATE_LOCK_WRITE=1 python -m pytest tests/test_template_study_lock.py
"""

from __future__ import annotations

import dataclasses
import json
import math
import os
import pathlib

import numpy as np
import pytest

# By name, so that a change to any file that builds a template selects this lock on its own pull request
# (scripts/coord/affected-tests.py goes by the imports).
from project_templates import (  # noqa: F401
    eh_ammonia,
    eh_concentrator,
    eh_ipp,
    eh_site,
    eh_staged_hubs,
    eh_templates,
)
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


def _value(x):
    """One fixed value of a unit, as JSON holds it; what is not finite is named ("nan", "inf", "-inf")."""
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    if isinstance(x, (int, float, np.number)):
        return _kept(x) if math.isfinite(x) else str(float(x))
    return str(x)


def _series(values) -> dict:
    """A series in figures that see a changed amount, a changed order and a changed spread."""
    v = np.asarray(values, dtype=float)
    ok = np.isfinite(v)
    out = {
        "sum": _kept(v[ok].sum()),
        "sum_by_place": _kept((v * np.arange(1, len(v) + 1) / len(v))[ok].sum()),
        "sum_of_squares": _kept((v[ok] ** 2).sum()),
    }
    for name, there in (("nan", np.isnan(v)), ("inf", v == np.inf), ("-inf", v == -np.inf)):  # fmt: skip
        if there.any():
            out[name] = int(there.sum())
    return out


def _units(c) -> dict:
    """Per unit of a kind of component every value that is not the one PyPSA gives by itself: text such as its bus,
    numbers, and its series. An empty cell of a column that PyPSA does not know says nothing."""
    usual = c.defaults["default"]
    out: dict = {}
    for unit, row in c.static.iterrows():
        out[str(unit)] = {
            str(col): _value(x)
            for col, x in sorted(row.items())
            if (
                _value(x) != _value(usual[col])
                if col in usual.index
                else _value(x) not in ("", "nan", "None", "<NA>")
            )
        }
    for attr, df in sorted(c.dynamic.items()):
        for unit in df.columns:
            out.setdefault(str(unit), {})[f"{attr} by time step"] = _series(df[unit])
    return out


def _plain(x):
    """Settings as JSON holds them, without what is as it comes in ``SolverConfig()``, so that a new setting moves no
    lock until a template sets it, and in the island file without what is empty; a long list of numbers as a series."""
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        usual = type(x)()
        return {f.name: _plain(v) for f in sorted(dataclasses.fields(x), key=lambda f: f.name)
                if (v := getattr(x, f.name)) != getattr(usual, f.name)}  # fmt: skip
    if isinstance(x, dict):
        full = {str(k): v for k, v in x.items() if v is not None and v not in ("", [], {})}  # fmt: skip
        return {k: _plain(v) for k, v in sorted(full.items())}
    if isinstance(x, (list, tuple)):
        numbers = all(isinstance(v, (int, float)) for v in x)
        return _series(x) if numbers and len(x) > 48 else [_plain(v) for v in x]
    return _value(x)


def inputs_of(n, cfg, island) -> dict:
    """What the solve gets: the time steps, every unit with its values, the solver settings and the island file."""
    weights = n.snapshot_weightings
    out: dict = {
        "snapshots": [len(n.snapshots), str(n.snapshots[0]), str(n.snapshots[-1])],
        "periods": [int(p) for p in n.investment_periods],
        "hours": {c: _series(weights[c]) for c in weights.columns},
        "settings": _plain(cfg),
        "island": _plain(island),
    }
    if len(n.investment_periods):
        years = n.investment_period_weightings
        out["period_weights"] = {c: [_kept(v) for v in years[c]] for c in years.columns}
    for name in COMPONENTS:
        if not n.c[name].static.empty:
            out[name] = _units(n.c[name])
    return out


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
        lock = {t: v for t, v in lock.items() if t in _templates()} | {tid: found}
        LOCKS.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(sorted(lock.items())), indent=1) + "\n")
        pytest.skip(f"written to {name}, not compared")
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
    with F.open_as_project(tid, client, bound_ctx, monkeypatch, tmp_path) as (n, cfg):
        found = inputs_of(n, cfg, eh_templates.ISLAND_CONFIG.get(tid))
    _locked("inputs.json", tid, found)


#: Two runs gave the same figures; 0.01 % and what rounding leaves (energy is kept to 0.1 MWh, a size to 0.001 MW)
#: is room for another machine. The solver's gap bounds the cost alone: if only energy or sizes move and inputs and
#: cost do not, it is another plan of the same cost.
SOLVED = {
    "cost_total": (1e-4, 0.0),
    "co2_t": (1e-4, 0.0),
    "mwh": (1e-4, 0.2),
    "built": (1e-4, 0.002),
}
#: What the figures script adds about the run, not about the template.
RUN_ONLY = ("commit", "changed_files", "seconds")


def _alike_as_one(mwh: dict, units: dict) -> dict:
    """Energy with interchangeable generators summed: how equal units share their work is the solver's free choice."""
    alike: dict[str, list[str]] = {}
    for g in mwh:
        alike.setdefault(json.dumps(units.get(g, g), sort_keys=True), []).append(g)
    return {" + ".join(gs): round(sum(mwh[g] for g in gs), 1) for gs in alike.values()}


@pytest.mark.live_solve
@pytest.mark.slow
@pytest.mark.parametrize("tid", _templates())
def test_the_solved_figures_of_a_template_are_as_locked(
    tid, client, tmp_projects_dir, bound_ctx, monkeypatch, tmp_path
):
    """Cost, CO2, energy and the sizes built, as ``template_figures.py solve`` writes them. About 3.5 minutes for all
    nine on four cores."""
    out = tmp_path / "figures"
    out.mkdir()
    monkeypatch.setenv("FIGURES_OUT", str(out))
    F.test_solve(tid, client, tmp_projects_dir, bound_ctx, monkeypatch, tmp_path)
    found = json.loads((out / f"{tid}.json").read_text())
    found = {k: v for k, v in found.items() if k not in RUN_ONLY}
    units = json.loads((LOCKS / "inputs.json").read_text())[tid]["Generator"]
    found["mwh"] = _alike_as_one(found["mwh"], units)
    _locked("solved.json", tid, found, SOLVED)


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


def test_the_inputs_see_a_moved_unit_and_a_shifted_series():
    """A unit on another bus, two units that swap a value and a profile shifted by an hour all keep every sum."""
    import pypsa

    def site(bus="a", costs=(1.0, 2.0), shift=0, top=5.0):
        n = pypsa.Network(snapshots=range(4))
        n.add("Bus", ["a", "b"])
        n.add("Generator", ["g1", "g2"], bus="a", marginal_cost=list(costs))
        n.add("Store", "s", bus=bus)
        n.stores.loc["s", "e_initial"] = top
        n.add("Load", "l", bus="a", p_set=np.roll([1.0, 2.0, 3.0, 5.0], shift))
        return inputs_of(n, {"discount_rate": 0.07, "voll": None}, None)

    assert _differences(site(), site()) == []
    assert _differences(site(), site(bus="b")) == ["/Store/s/bus: 'a' -> 'b'"]
    assert len(_differences(site(), site(costs=(2.0, 1.0)))) == 2
    assert _differences(site(), site(shift=1)) == [
        "/Load/l/p_set by time step/sum_by_place: 8.5 -> 6.25"
    ]
    assert _differences(site(), site(top=np.nan)) == [
        "/Store/s/e_initial: 5.0 -> 'nan'"
    ]
    assert _differences(site()["settings"], {"discount_rate": 0.08}) == [
        "/discount_rate: 0.07 -> 0.08"
    ]


def test_an_empty_cell_of_the_apps_own_columns_moves_no_lock():
    """A column of the app that one unit fills comes empty on every other unit."""
    import pypsa

    def site(**own):
        n = pypsa.Network()
        n.add("Bus", "a")
        n.add("Generator", ["g1", "g2"], bus="a")
        for col, cells in own.items():
            n.generators[col] = cells
        return inputs_of(n, {}, None)["Generator"]

    assert site() == site(outage_range=["", None], repair_h=[np.nan, np.nan])
    assert _differences(site(), site(outage_range=["", "1-5 %"])) == [
        "/g2/outage_range: None -> '1-5 %'"
    ]


def test_a_setting_that_is_emptied_is_seen():
    """What is empty by itself is left out; what a template empties is not."""

    @dataclasses.dataclass
    class Settings:
        voll: float | None = 150.0
        carriers: list = dataclasses.field(default_factory=lambda: ["gas"])
        note: str | None = None

    usual = _plain(Settings())
    assert usual == {}
    assert _differences(usual, _plain(Settings(voll=None, carriers=[]))) == [
        "/carriers: None -> []",
        "/voll: None -> 'None'",
    ]


def test_equal_units_are_held_by_their_sum():
    units = {"g1": {"bus": "a"}, "g2": {"bus": "a"}, "pv": {"bus": "b"}}
    assert _alike_as_one({"g1": 0.1, "g2": 3.0, "pv": 2.0}, units) == {"g1 + g2": 3.1, "pv": 2.0}  # fmt: skip
