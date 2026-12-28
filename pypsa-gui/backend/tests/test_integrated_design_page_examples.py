# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The answers the page is tested on (``frontend/src/pages/results/__fixtures__/integratedDesign.json``) are what
``words.view`` gives today. To write them again after a change of the words:

    python -m tests.test_integrated_design_page_examples
"""

import dataclasses
import json
from pathlib import Path

import pytest
from services.integrated_design import contracts as C
from services.integrated_design import inputs as I
from services.integrated_design import store as S
from services.integrated_design import words as W

from tests import test_integrated_design_contracts as M
from tests import test_integrated_design_words as X

EXAMPLES = (
    Path(__file__).resolve().parents[2]
    / "frontend/src/pages/results/__fixtures__/integratedDesign.json"
)

#: Longer than a name may be on the page, which cuts it.
LONG = "Low-carbon product for the long-term customers at the northern terminal, delivered by pipeline and by truck"


def _switchgear_decides() -> C.Result:
    sized = (X.SWITCHGEAR, X.BREAKER)
    first = M.row(M.NOTHING, M.index(36.6, 34.0, 40.0, sized=sized))
    rest = [M.row(u, M.index(0.04, 0.01, 3.065, sized=sized)) for u in M.SETS[1:]]
    base = M.baseline(C.FIRST_DIMENSIONED, "its assets", first)
    return M.result(up=M.upgrade((first, *rest), C.UNDECIDED, 1), baseline=base)


def _many_inputs() -> C.Result:
    inputs = tuple(
        C.InputValue(f"i{k}", f"Input {k}", float(k), "MW", source=X.LIBRARY)
        for k in range(60)
    )
    return M.result(inputs=inputs)


def _grid_checks() -> C.Result:
    """Every kind of row: a failure with its remedy, not decided, not made, passes on what they rest, no meaning."""
    volt = dict(unit="pu", low_limit=0.95, high_limit=1.05)
    found = (
        ("Fault level at the main switchboard", C.FAIL, "above the rating of the switchgear",
         dict(value=26.4, high_limit=25.0, unit="kA", remedy="switchgear of 31.5 kA", assumed=("grid fault level",))),
        ("Voltage after a generator trip", C.OPEN, "no controller data", dict(assumed=None)),
        ("Harmonic voltage", C.NOT_RUN, "no harmonic model", {}),
        ("Voltage in normal operation", C.PASS, "", dict(value=0.950004, assumed=("cable length", "transformer impedance"), **volt)),
        ("Reactive power at the grid connection", C.PASS, "", dict(value=0.97, low_limit=0.95, assumed=None)),
        ("Loading of the cables", C.PASS, "", dict(value=81.0, high_limit=100.0, unit="%", assumed=())),
        ("Frequency on export", C.DOES_NOT_APPLY, "the site does not export", {}),
        ("Export limit", C.DOES_NOT_APPLY, "the site does not export", {}),
    )  # fmt: skip
    checks = tuple(
        C.Check(f"c{i}", label, status, why, "campus study", M.CALC, **{"assumed": (), **kw})
        for i, (label, status, why, kw) in enumerate(found)
    )  # fmt: skip
    return M.result(compliance=M.compliance(M.design(M.G), C.FAIL, checks=checks))


def _no_price() -> C.Result:
    """Two units, one of them and one asset of the first dimensioning without a price."""
    first = (
        C.Dimensioned("Transformer", 40.0, "MVA", 2.0, M.CALC),
        C.Dimensioned("Switchboard", 1.0, "pc", None, M.CALC),
    )
    ranges = (X.MISS, X.MISS, X.MISS, X.HIT, X.HIT, X.HIT)
    sets = tuple(
        M.row(
            u,
            M.index(*r),
            capex=4.0 * u.counts.get("b", 0),
            unpriced=("g",) if "g" in u.counts else (),
            sizes=C.sizes_id(first),
        )
        for u, r in zip((M.NOTHING, M.B, M.G, M.GB, M.GG, M.GGB), ranges)
    )
    base = M.baseline(C.FIRST_DIMENSIONED, "its assets", sets[0], first)
    up = M.upgrade(sets, C.UNDECIDED, 3)
    return M.result(up=up, candidates=M.FREE, baseline=base)


def _curve(monkeypatch) -> C.Result:
    """Nine sets: one breaks a rule of the project, some are beaten by others, and one is better for more money."""
    price = {"g": 6.2e6, "b": 2.4e6}
    monkeypatch.setattr(M, "PRICE", price)
    ranges = (
        ({}, (9.0, 8.1, 10.2)), ({"b": 1}, (5.1, 4.6, 5.7)), ({"b": 2}, (3.9, 3.5, 4.4)),
        ({"g": 1}, (2.2, 1.9, 2.6)), ({"g": 1, "b": 1}, (1.4, 1.1, 1.8)), ({"g": 1, "b": 2}, (1.3, 1.0, 1.7)),
        ({"g": 2}, (1.6, 1.3, 2.0)), ({"g": 2, "b": 1}, (0.6, 0.4, 0.9)), ({"g": 2, "b": 2}, (0.5, 0.3, 0.8)),
    )  # fmt: skip
    alone = C.LimitCheck("island", C.BROKEN, "one unit cannot start alone")
    held = C.LimitCheck("island", C.HELD, "")
    sets = tuple(
        M.row(C.UnitSet(u), M.index(*r), limits=(alone if u == {"g": 1} else held,))
        for u, r in ranges
    )
    up = M.upgrade(sets, C.PROVEN, 4, without_limits=3, of=9)
    return M.result(up=up, candidates=(M.candidate("g"), M.candidate("b")), limits=(X.ISLAND,))  # fmt: skip


def _not_judged() -> C.Result:
    """A site without upgrades whose goal was not judged, a figure that never was, and one not calculated."""
    help_ = C.Beside("battery", "With the battery’s help", 0.7, 0.2, 1.1)
    good = M.index(*X.HIT, beside=(help_,))
    energy = M.not_judged("eens", unit="MWh/yr")
    every = M.not_judged(
        subject=C.ALL_LOAD, state=C.NOT_RUN, reason="only the critical load was asked for"
    )  # fmt: skip
    sets = tuple(
        M.row(u, good if u.counts else M.not_judged(), energy, every) for u in M.SETS
    )
    return M.result(up=M.upgrade(sets, C.UNDECIDED, 1))


def _told(r: C.Result, *args, **kw) -> dict:
    """In words, with a name of its own for each unit on offer."""
    names = {"g": "Gas engine", "b": "Diesel generator"}
    named = (
        dataclasses.replace(c, label=names.get(c.id, c.label)) for c in r.candidates
    )
    return X.told(dataclasses.replace(r, candidates=tuple(named)), *args, **kw)


def examples(monkeypatch) -> dict:
    def template(name):
        with monkeypatch.context() as m:
            return X.example(name, m)

    plain = M.row

    def row(units, *indices, **kw):
        """A set with a yearly cost, higher for a set that costs more."""
        x = plain(units, *indices, **kw)
        parts = {C.CAPITAL: 0.8 + x.capex_eur / 10, C.FIXED_OM: 1.0}
        yearly = dict(annual_cost_eur=sum(parts.values()), annual_parts=parts)
        return dataclasses.replace(x, **yearly)

    monkeypatch.setattr(M, "row", row)
    changed = (S.Changed("load.it_load", "IT load", "MW", 55.0, 60.0, True),)
    missed = M.result(M.rows(*[X.MISS] * 6), C.UNREACHABLE, 0)
    where = M.design(M.G)
    bad = C.Check(
        "f",
        "Fault level",
        C.FAIL,
        "Above the rating.",
        "campus study",
        M.CALC,
        assumed=(),
    )
    failed = M.compliance(where, C.FAIL, checks=(bad,))
    fault = dataclasses.replace(X.SWITCHGEAR, adds=0.01)
    out = {
        "none": W.view(S.Design(S.NONE)),
        "unreadable": W.view(S.Design(S.UNREADABLE)),
        "other_version": W.view(
            S.Design(S.UNREADABLE, problem=S.STORED_BY_ANOTHER_VERSION)
        ),
        "reached": _told(M.result()),
        "validated": _told(M.valid()),
        "not_reached": _told(missed),
        "check_fails": _told(M.result(compliance=failed)),
        "grid_checks": _told(_grid_checks()),
        "no_price": _told(_no_price()),
        "not_judged": _told(_not_judged()),
        "no_upgrade": _told(template("eh_datacenter")),
        "no_failure_data": _told(X.held_back(template("eh_datacenter"))),
        "two_goals_staged": _told(X.held_back(template("eh_concentrator_staged"))),
        "export": _told(X.held_back(template("eh_ipp_hybrid"))),
        "switchgear_decides": _told(_switchgear_decides()),
        "long_name": _told(X.of_a_product(LONG, 0.982, (fault,))),
        "many_inputs": _told(_many_inputs()),
        "out_of_date": _told(
            M.result(), S.OUT_OF_DATE, because=("input:load.it_load",), changed=changed
        ),
        "app_updated": _told(M.result(), S.OUT_OF_DATE, because=(f"pin:{I.RULES}",)),
        "unknown": _told(M.result(), S.UNKNOWN),
    }
    with monkeypatch.context() as m:
        out["curve"] = _told(_curve(m))
    goal = C.Goal(C.CAPEX)
    sets = (M.row(M.NOTHING, M.index(*X.MISS), goal=goal),)
    up = M.upgrade(sets, C.NO_GOAL, 0, goal, limit=C.SearchLimit(1, "10 s a set"))
    out["no_goal"] = _told(M.result(up=up, goal=goal))
    return out


def test_the_page_is_tested_on_what_the_backend_says(monkeypatch):
    now = json.loads(json.dumps(examples(monkeypatch)))
    kept = json.loads(EXAMPLES.read_text(encoding="utf-8"))
    assert kept == now, "write the examples again (module docstring)"


if __name__ == "__main__":
    with pytest.MonkeyPatch.context() as m:
        text = json.dumps(examples(m), indent=1, ensure_ascii=False)
    EXAMPLES.write_text(text + "\n", encoding="utf-8")
