"""GK A R2: a reader of a mix fork's copy exempts the names ``mix.apply_mix`` removed (``n.meta[REMOVED_META]``)
and reads them as "not built in this mix", never a refusal; the same reference on a network without the
meta key is refused exactly as before."""

from __future__ import annotations

import json
import queue

import pytest

from services.solver import contingency_dispatch as cd
from services.solver import reserve_products as RP
from services.solver import scuc
from services.solver.island import island_extra_functionality
from services.solver.runtime import ValidationRefused
from services.study_chain import mix
from tests import test_contingency_dispatch as TCD
from tests import test_contingency_dispatch_wiring as TCW
from tests import test_island_rows as TIR
from tests import test_reserve_products as TRP
from tests import test_scuc as TS


def _mark(n, *pairs):
    n.meta = {**(n.meta or {}), mix.REMOVED_META: [list(p) for p in pairs]}
    return n


def _lines(q):
    out = []
    while not q.empty():
        out.append(str(q.get()))
    return out


# ── SCUC ─────────────────────────────────────────────────────────────────────


def test_scuc_a_removed_loss_is_not_built_not_refused():
    cfg = {**TS.ON, "scuc_contingencies": ["g1", "gone"]}
    plain = TS._fleet()
    assert [c for _, c, _, _ in scuc.issues(plain, cfg)] == ["scuc_contingency_unknown"]
    with pytest.raises(ValidationRefused):
        scuc._wrap_with_scuc(plain, None, cfg)

    n = _mark(TS._fleet(), ("Generator", "gone"))
    assert scuc.issues(n, cfg) == []
    assert scuc.contingencies(n, cfg) == [("Generator", "g1")]
    q = queue.Queue()
    scuc._wrap_with_scuc(n, None, cfg, q)
    assert any(f"losses to cover gone: {mix.NOT_BUILT}" in x for x in _lines(q))
    # every listed loss removed: none to cover, never the automatic list
    only = {**TS.ON, "scuc_contingencies": ["gone"]}
    assert scuc.issues(n, only) == [] and scuc.contingencies(n, only) == []


# ── reserve products ─────────────────────────────────────────────────────────


def _refused(n, products, floors):
    with pytest.raises(RP.ReserveRefusal) as exc:
        RP._wrap_with_reserve_products(
            n, None, TRP._cfg(products), backup=(floors, frozenset({TRP.STRING}))
        )
    return exc.value.kind


def test_reserve_a_removed_storage_is_not_built_not_refused():
    floors = {TRP.STRING: 20.0}
    p = TRP._product(storages=[TRP.STRING, "bess_new"])
    plain = TRP._site()
    TRP._bind(plain, [p], {p.id: 1.0})
    assert _refused(plain, [p], floors) == RP.NOT_ELIGIBLE

    n = _mark(TRP._site(), ("StorageUnit", "bess_new"))
    TRP._bind(n, [p], {p.id: 1.0})
    the_plan = RP.plan(n, [p], floors, frozenset({TRP.STRING}))
    assert the_plan["on"] == {p.id: [TRP.STRING]}
    assert any("bess_new" in x and mix.NOT_BUILT in x for x in the_plan["not_built"])
    q = queue.Queue()
    assert (
        RP._wrap_with_reserve_products(
            n,
            None,
            TRP._cfg([p]),
            backup=(floors, frozenset({TRP.STRING})),
            log_queue=q,
        )
        is not None
    )
    assert any(mix.NOT_BUILT in x for x in _lines(q))
    # a product whose every storage is removed carries nothing and adds no rows
    only = TRP._product(storages=["bess_new"])
    assert (
        RP._wrap_with_reserve_products(
            n, None, TRP._cfg([only]), backup=(floors, frozenset({TRP.STRING}))
        )
        is None
    )


def test_reserve_plan_without_the_meta_key_has_no_not_built_entry():
    p = TRP._product()
    n = TRP._site()
    TRP._bind(n, [p], {p.id: 1.0})
    assert "not_built" not in RP.plan(
        n, [p], {TRP.STRING: 20.0}, frozenset({TRP.STRING})
    )


# ── contingency co-optimisation ──────────────────────────────────────────────


def _scenario(outaged):
    return TCD._bad(outaged=outaged)


def test_contingency_a_removed_pair_and_critical_load_are_exempt():
    sc = [_scenario((("Link", "import"), ("Generator", "gone")))]
    plain = TCD._site()
    got = cd.issues(plain, sc, ["dc", "ghost"], TCD.VOLL)
    assert "critical_loads: not in the network: ['ghost']" in got
    assert any("'gone' is not a participating Generator" in x for x in got)

    n = _mark(TCD._site(), ("Generator", "gone"), ("Load", "ghost"))
    assert cd.issues(n, sc, ["dc", "ghost"], TCD.VOLL) == []


def test_contingency_entries_drop_removed_outages():
    entries = [
        {
            "kind": "grid_loss",
            "name": "two",
            "frequency_per_year": 1.0,
            "duration_h": 1.0,
            "outaged": [["Link", "import"], ["Generator", "gone"]],
        },
        {
            "kind": "grid_loss",
            "name": "none",
            "frequency_per_year": 1.0,
            "duration_h": 1.0,
            "outaged": [["Generator", "gone"]],
        },
    ]
    plain = cd.scenarios_from_entries(TCD._site(), entries)
    assert [s.outaged for s in plain] == [
        (("Link", "import"), ("Generator", "gone")),
        (("Generator", "gone"),),
    ]
    n = _mark(TCD._site(), ("Generator", "gone"))
    got = cd.scenarios_from_entries(n, entries)
    assert [(s.name, s.outaged) for s in got] == [("two", (("Link", "import"),))]
    assert cd.not_built(n, entries) == ["gone"]
    assert cd.not_built(TCD._site(), entries) == []


def _three_member_project(tmp_path):
    from services.adequacy import ram_inputs as R

    n, storage = TCW._dc_project(tmp_path)
    R.save_groups(
        tmp_path,
        R.load_groups(tmp_path).version,
        [
            {
                "name": "gas",
                "kind": "gas_supply",
                "members": ["genset_1", "genset_2", "genset_3"],
                "beta": 0.1,
            }
        ],
        lambda g: None,
    )
    return n, storage


def test_common_cause_a_removed_member_is_not_outaged(tmp_path):
    n, storage = _three_member_project(tmp_path)
    island, groups = cd.project_inputs(storage)
    n.remove("Generator", "genset_3")
    # without the meta key the absent member is refused, as before
    with pytest.raises(cd.ContingencyDispatchError, match="^common cause groups: "):
        cd.resolve(n, [TCW.CC], island=island, groups=groups)

    _mark(n, ("Generator", "genset_3"))
    scenarios, _, sources = cd.resolve(n, [TCW.CC], island=island, groups=groups)
    assert [x[1] for x in scenarios[0].outaged] == ["genset_1", "genset_2"]
    assert set(sources[0]["members"]) == {"genset_1", "genset_2"}
    assert cd.not_built(n, [TCW.CC], island=island, groups=groups) == ["genset_3"]


def test_common_cause_a_group_cut_to_one_member_still_resolves(tmp_path):
    n, storage = TCW._dc_project(tmp_path)
    island, groups = cd.project_inputs(storage)
    n.remove("Generator", "genset_2")
    _mark(n, ("Generator", "genset_2"))
    scenarios, _, sources = cd.resolve(n, [TCW.CC], island=island, groups=groups)
    assert [x[1] for x in scenarios[0].outaged] == ["genset_1"]
    assert list(sources[0]["members"]) == ["genset_1"]


# ── island rows ──────────────────────────────────────────────────────────────


def _island_run(n):
    units = {
        "bess": dict(TIR._BESS),
        "crit": {"kind": "load", "critical": True},
        "g": TIR._genset(),
        "g9": TIR._genset(),
    }
    said = []
    n.optimize(
        solver_name="highs",
        extra_functionality=island_extra_functionality(
            TIR._island(units=units, k=0), emit=said.append
        ),
    )
    return n._island_facts, said


def test_island_a_removed_name_is_not_built_not_missing():
    facts, said = _island_run(TIR._net(gensets=[("g", 6.0)]))
    assert facts["missing"] == {"genset": ["g9"]} and "not_built" not in facts
    assert not any(mix.NOT_BUILT in s for s in said)

    facts, said = _island_run(
        _mark(TIR._net(gensets=[("g", 6.0)]), ("Generator", "g9"))
    )
    assert facts["missing"] == {} and facts["not_built"] == {"genset": ["g9"]}
    assert any("g9" in s and mix.NOT_BUILT in s for s in said)
    assert not any("which this network does not have" in s for s in said)


def test_removed_names_reads_the_meta_key_only():
    n = TCD._site()
    assert mix.removed_names(n) == frozenset()
    assert (
        json.dumps(sorted(mix.removed_names(_mark(n, ("Generator", "x"))))) == '["x"]'
    )
