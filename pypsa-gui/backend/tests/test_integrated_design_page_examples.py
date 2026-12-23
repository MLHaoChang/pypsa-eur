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
