"""dc 17 (FP-COPY-1): a save seeds `user_ts` with copies of the network's own input series
(`user_timeseries._backup_network_ts_to_user_ts`), and recipe v2 hashed them a second time in the tail, so the
first save after a solve read the solve "Out of date". Recipe v3 drops a stored series that is an exact copy of
the network's column for the same component, attribute and asset, over an index equal to the snapshots (GK B
B1-B3); anything else stays in the tail."""

from __future__ import annotations

import json
import subprocess
import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd
import pypsa
import pytest

from services import workflow_tools as W
from services.user_timeseries import _backup_network_ts_to_user_ts

BACKEND = Path(__file__).resolve().parents[1]


def _network():
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.add("Bus", "b")
    n.add(
        "Load",
        "site",
        bus="b",
        p_set=pd.Series([1.0, 2.0, 3.0, 4.0], index=n.snapshots),
    )
    n.add(
        "Generator",
        "pv",
        bus="b",
        p_nom=5.0,
        p_max_pu=pd.Series([0.0, 0.5, 1.0, 0.25], index=n.snapshots),
    )
    n.add("Generator", "grid", bus="b", p_nom=10.0, marginal_cost=50.0)
    return n


def _ctx(user_ts=None):
    return types.SimpleNamespace(
        network=_network(),
        solver_state={"solver_config": {}},
        user_ts={} if user_ts is None else user_ts,
        storage_dir=None,
    )


def _digests(ctx, exact):
    return W._input_digests(ctx, (exact,), W.INPUT_RECIPES)


def test_v3_is_the_newest_recipe_and_narrows_v2():
    assert [r.version for r in W.INPUT_RECIPES][:2] == [3, 2]
    assert [r.version for r in W.vouching_recipes()] == [3, 2, 1]
    assert W.INPUT_RECIPES[0].config is W.INPUT_RECIPES[1].config


@pytest.mark.parametrize("exact", [False, True])
def test_a_save_seeding_user_ts_leaves_the_solve_current(exact):
    """The dc 17 reproduction without the app: stamp, seed `user_ts` as a save does, read again."""
    ctx = _ctx()
    before = _digests(ctx, exact)
    stamp = W._network_input_fingerprint(ctx, exact=exact)
    _backup_network_ts_to_user_ts(ctx.network, store=ctx.user_ts)
    assert sorted(ctx.user_ts) == [
        ("generators", "p_max_pu", "pv"),
        ("loads", "p_set", "site"),
    ]
    after = _digests(ctx, exact)
    assert after[(exact, 2)] != before[(exact, 2)]  # v2 counts the copies twice
    assert after[(exact, 3)] == before[(exact, 3)] == stamp
    # A stamp written under v2 before the save (master today) vouches through v3's digest.
    for recorded in (stamp, before[(exact, 2)]):
        assert W.matching_input_fingerprint(ctx, recorded, exact=exact) == recorded


@pytest.mark.parametrize("exact", [False, True])
def test_an_input_edit_after_the_save_still_reads_stale(exact):
    ctx = _ctx()
    _backup_network_ts_to_user_ts(ctx.network, store=ctx.user_ts)
    stamp = W._network_input_fingerprint(ctx, exact=exact)
    ctx.network.loads_t.p_set.loc[ctx.network.snapshots[0], "site"] = (
        9.0  # the network column moves
    )
    assert W.matching_input_fingerprint(ctx, stamp, exact=exact) != stamp
    ctx = _ctx()
    _backup_network_ts_to_user_ts(ctx.network, store=ctx.user_ts)
    stamp = W._network_input_fingerprint(ctx, exact=exact)
    ctx.user_ts[("loads", "p_set", "site")] = (
        ctx.user_ts[("loads", "p_set", "site")] * 2
    )  # an upload
    assert W.matching_input_fingerprint(ctx, stamp, exact=exact) != stamp


def _kept(series_for, key):
    n = _network()
    return W._keep_unless_network_copy(n, key, series_for(n))


def test_only_an_exact_copy_of_the_same_column_leaves_the_tail():
    load = ("loads", "p_set", "site")
    assert not _kept(lambda n: n.loads_t.p_set["site"].copy(), load)
    # B1 exact equality: one value off by an ulp, or the same numbers in another dtype, stay.
    assert _kept(
        lambda n: n.loads_t.p_set["site"] + np.array([0, 0, 0, np.spacing(4.0)]), load
    )
    assert _kept(lambda n: n.loads_t.p_set["site"].astype("float32"), load)
    # B2 the whole index equals the snapshots: a shorter or shifted copy stays.
    assert _kept(lambda n: n.loads_t.p_set["site"].iloc[:3], load)
    assert _kept(
        lambda n: n.loads_t.p_set["site"].set_axis(n.snapshots + pd.Timedelta("1h")),
        load,
    )
    # B3 the same component, attribute and asset: another asset's, attribute's or component's column stays.
    pv = lambda n: n.generators_t.p_max_pu["pv"].copy()  # noqa: E731
    assert not _kept(pv, ("generators", "p_max_pu", "pv"))
    assert _kept(pv, ("generators", "p_max_pu", "grid"))
    assert _kept(pv, ("generators", "p_min_pu", "pv"))
    assert _kept(pv, ("stores", "p_max_pu", "pv"))
    # A key of another shape, or an attribute the walk does not hash (a solver output), stays.
    assert _kept(pv, ("generators", "pv"))
    assert _kept(pv, ("generators", "p", "pv"))


def test_the_copy_rule_reads_the_walks_own_attribute_list(monkeypatch):
    """GK B C1: one source. An extra Link port's efficiency series is hashed by the walk once a row uses the
    port, which a hand-written attribute list would miss; and an attribute taken out of the walk's list
    (`_hashed_series`) leaves the walk and stops being dropped at once."""
    n = _network()
    n.add("Bus", "h")
    n.add(
        "Link",
        "boiler",
        bus0="b",
        bus1="h",
        bus2="b",
        p_nom=1.0,
        efficiency2=pd.Series([0.1, 0.2, 0.3, 0.4], index=n.snapshots),
    )
    assert "efficiency2" in W._hashed_series(n.components.links)
    assert not W._keep_unless_network_copy(
        n, ("links", "efficiency2", "boiler"), n.links_t.efficiency2["boiler"].copy()
    )
    ctx = _ctx()
    ctx.user_ts[("loads", "p_set", "site")] = ctx.network.loads_t.p_set["site"].copy()
    before = W._network_input_fingerprint(ctx)
    real = W._hashed_series
    monkeypatch.setattr(
        W,
        "_hashed_series",
        lambda component, unused=None: [
            a for a in real(component, unused) if a != "p_set"
        ],
    )
    assert W._keep_unless_network_copy(
        ctx.network,
        ("loads", "p_set", "site"),
        ctx.network.loads_t.p_set["site"].copy(),
    )
    assert W._network_input_fingerprint(ctx) != before


# GK B C4: v3 is frozen. These are the series attributes whose exact copies v3 drops (PyPSA's input series,
# read through `_hashed_series` on a network with no extra Link ports in use); a change to this set, or to
# the B1-B3 conditions pinned by the tests here, needs a new recipe in front, never a changed v3.
V3_DROPS_ON = {
    "buses": ["v_mag_pu_set"],
    "generators": [
        "efficiency",
        "marginal_cost",
        "marginal_cost_quadratic",
        "p_max_pu",
        "p_min_pu",
        "p_set",
        "q_set",
        "ramp_limit_down",
        "ramp_limit_up",
        "stand_by_cost",
    ],
    "lines": ["s_max_pu"],
    "links": [
        "efficiency",
        "marginal_cost",
        "marginal_cost_quadratic",
        "p_max_pu",
        "p_min_pu",
        "p_set",
        "ramp_limit_down",
        "ramp_limit_up",
        "stand_by_cost",
    ],
    "loads": ["p_set", "q_set"],
    "storage_units": [
        "efficiency_dispatch",
        "efficiency_store",
        "inflow",
        "marginal_cost",
        "marginal_cost_quadratic",
        "marginal_cost_storage",
        "p_dispatch_set",
        "p_max_pu",
        "p_min_pu",
        "p_set",
        "p_store_set",
        "q_set",
        "spill_cost",
        "standing_loss",
        "state_of_charge_set",
    ],
    "stores": [
        "e_max_pu",
        "e_min_pu",
        "e_set",
        "marginal_cost",
        "marginal_cost_quadratic",
        "marginal_cost_storage",
        "p_set",
        "q_set",
        "standing_loss",
    ],
    "transformers": ["s_max_pu"],
}


# GK B C4: v3's digests of the v1 fixture (`tests/fixtures/input_fingerprint_v1/`, whose stored pv series is an
# exact copy of the network's column and whose other two are not), written when v3 shipped. A change to v3's
# conditions that moves either form fails here; it needs a new recipe in front.
V3_FIXTURE_DIGESTS = {
    False: "d920f2d1a39b1e74cd7e028243ac3068f34985076577d2b17a561dbf34381cb0",
    True: "43c453c796f14feca49029e63870e64f5bbe548f82ed09cc621c93dba6a6e040",
}


def test_v3_digests_of_the_v1_fixture_are_pinned():
    from tests.test_input_recipes import fixture_ctx

    digests = W._input_digests(fixture_ctx(), (False, True), W.INPUT_RECIPES)
    assert {exact: digests[(exact, 3)] for exact in (False, True)} == V3_FIXTURE_DIGESTS
    assert all(
        digests[(exact, 3)] != digests[(exact, 2)] for exact in (False, True)
    )  # the pv copy left


def test_v3_drops_copies_of_a_pinned_attribute_set():
    n = pypsa.Network()
    components = [n.components[name] for name in sorted(n.all_components)]
    found = {c.list_name: W._hashed_series(c) for c in components}
    assert {k: v for k, v in found.items() if v} == V3_DROPS_ON


LOAD = ("loads", "p_set", "site")


def _duplicated_column(n):
    p = n.loads_t.p_set
    n.loads_t.p_set = pd.concat([p, p], axis=1)
    assert not n.loads_t.p_set.columns.is_unique
    return LOAD, p["site"].copy()


def _nan_copy(n):
    n.loads_t.p_set.loc[n.snapshots[1], "site"] = np.nan
    return LOAD, n.loads_t.p_set["site"].copy()


def _zero_copy(n):
    n.loads_t.p_set.loc[n.snapshots[0], "site"] = 0.0
    return LOAD, n.loads_t.p_set["site"].copy()


def _signed_zero(n):
    key, s = _zero_copy(n)
    s.iloc[0] = -0.0
    return key, s


def _object_dtype(n):
    n.loads_t.p_set = n.loads_t.p_set.astype(
        object
    )  # its bytes are pointers, not values
    return LOAD, n.loads_t.p_set["site"].copy()


def _same_bytes_other_dtype(n):
    n.loads_t.p_set["site"] = 0.0  # int64 zeros and float64 zeros share every byte
    zeros = pd.Series(np.zeros(len(n.snapshots), dtype="int64"), index=n.snapshots)
    assert zeros.to_numpy().tobytes() == n.loads_t.p_set["site"].to_numpy().tobytes()
    return LOAD, zeros


def _network_column_off_the_snapshots(n):
    shifted = n.loads_t.p_set.set_axis(n.snapshots + pd.Timedelta("1h"))
    n.loads_t.p_set = shifted
    assert not n.loads_t.p_set.index.equals(n.snapshots)
    return LOAD, shifted["site"].set_axis(n.snapshots)


def _unknown_component(n):
    return ("widgets", "p_set", "site"), n.loads_t.p_set["site"].copy()


def _non_text_component(n):
    return (1, "p_set", "site"), n.loads_t.p_set["site"].copy()


def _tz_aware_copy(n):
    return LOAD, n.loads_t.p_set["site"].set_axis(n.snapshots.tz_localize("UTC"))


@pytest.mark.parametrize(
    ("case", "kept"),
    [
        (_duplicated_column, True),  # B3: one column, unambiguous
        (_nan_copy, False),  # equal bytes, NaN included, drop
        (_zero_copy, False),
        (_signed_zero, True),
        (_object_dtype, True),
        (_same_bytes_other_dtype, True),
        (_network_column_off_the_snapshots, True),
        (_unknown_component, True),
        (_non_text_component, True),
        (_tz_aware_copy, True),
    ],
    ids=lambda v: getattr(v, "__name__", str(v)).lstrip("_"),
)
def test_a_boundary_reads_stale_unless_bytes_and_indexes_match(case, kept):
    """GK B C3, one case each."""
    n = _network()
    key, series = case(n)
    assert W._keep_unless_network_copy(n, key, series) is kept


@pytest.mark.parametrize("exact", [False, True])
def test_a_multi_period_network_drops_its_copies_and_keeps_a_flat_index(exact):
    ctx = _ctx()
    n = ctx.network
    n.set_investment_periods([2030])
    assert isinstance(n.snapshots, pd.MultiIndex)
    stamp = W._network_input_fingerprint(ctx, exact=exact)
    _backup_network_ts_to_user_ts(n, store=ctx.user_ts)
    assert (
        ctx.user_ts and W.matching_input_fingerprint(ctx, stamp, exact=exact) == stamp
    )
    flat = n.loads_t.p_set["site"].droplevel(0)
    assert W._keep_unless_network_copy(n, ("loads", "p_set", "site"), flat)


def test_v3_hashes_a_store_without_copies_as_v2_does():
    """A store holding only uploads that differ from the network keeps every tail line under v3."""
    ctx = _ctx()
    ctx.user_ts[("loads", "p_set", "site")] = ctx.network.loads_t.p_set["site"] + 1.0
    for exact in (False, True):
        d = _digests(ctx, exact)
        assert d[(exact, 3)] == d[(exact, 2)]


def test_the_save_leaves_the_solve_current_in_a_fresh_process():
    """GK B B5: no state carried in from other tests (the walk caches, PyPSA's process-wide defaults)."""
    code = (
        "import sys; sys.path.insert(0, '.');"
        "from tests.test_user_ts_copy_not_in_solve_fingerprint import _ctx;"
        "from services import workflow_tools as W;"
        "from services.user_timeseries import _backup_network_ts_to_user_ts as seed;"
        "import json; c = _ctx(); s = [W._network_input_fingerprint(c, exact=e) for e in (False, True)];"
        "seed(c.network, store=c.user_ts);"
        "print(json.dumps([len(c.user_ts), s, [W.matching_input_fingerprint(c, s[i], exact=e) for i, e in "
        "enumerate((False, True))]]))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=True,
    )
    count, stamps, read = json.loads(out.stdout.strip().splitlines()[-1])
    assert count == 2 and read == stamps


def test_the_first_save_of_a_template_project_leaves_its_inputs_current(
    client, session_ctx
):
    """The dc 17 path through the app: a fresh template project's store is empty until its first save, which
    seeds the template's own profiles (the queue worker saves after every solve)."""
    name = "DC copy save"
    r = client.post("/api/projects/from_template/eh_datacenter", params={"name": name})
    assert r.status_code == 200, r.text
    ctx = session_ctx(client)
    assert not ctx.user_ts
    stamps = [W._network_input_fingerprint(ctx, exact=exact) for exact in (False, True)]
    assert client.post(f"/api/projects/{name}").status_code == 200
    assert ctx.user_ts  # the save seeded the template's profiles
    assert [
        W.matching_input_fingerprint(ctx, s, exact=e)
        for s, e in zip(stamps, (False, True))
    ] == stamps
    assert [
        W._network_input_fingerprint(ctx, exact=exact) for exact in (False, True)
    ] == stamps
