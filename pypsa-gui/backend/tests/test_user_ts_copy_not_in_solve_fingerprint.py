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
    n.add("Load", "site", bus="b", p_set=pd.Series([1.0, 2.0, 3.0, 4.0], index=n.snapshots))
    n.add("Generator", "pv", bus="b", p_nom=5.0,
          p_max_pu=pd.Series([0.0, 0.5, 1.0, 0.25], index=n.snapshots))
    n.add("Generator", "grid", bus="b", p_nom=10.0, marginal_cost=50.0)
    return n


def _ctx(user_ts=None):
    return types.SimpleNamespace(network=_network(), solver_state={"solver_config": {}},
                                 user_ts={} if user_ts is None else user_ts, storage_dir=None)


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
    assert sorted(ctx.user_ts) == [("generators", "p_max_pu", "pv"), ("loads", "p_set", "site")]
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
    ctx.network.loads_t.p_set.loc[ctx.network.snapshots[0], "site"] = 9.0  # the network column moves
    assert W.matching_input_fingerprint(ctx, stamp, exact=exact) != stamp
    ctx = _ctx()
    _backup_network_ts_to_user_ts(ctx.network, store=ctx.user_ts)
    stamp = W._network_input_fingerprint(ctx, exact=exact)
    ctx.user_ts[("loads", "p_set", "site")] = ctx.user_ts[("loads", "p_set", "site")] * 2  # an upload
    assert W.matching_input_fingerprint(ctx, stamp, exact=exact) != stamp


def _kept(series_for, key):
    n = _network()
    return W._keep_unless_network_copy(n, key, series_for(n))


def test_only_an_exact_copy_of_the_same_column_leaves_the_tail():
    load = ("loads", "p_set", "site")
    assert not _kept(lambda n: n.loads_t.p_set["site"].copy(), load)
    # B1 exact equality: one value off by an ulp, or the same numbers in another dtype, stay.
    assert _kept(lambda n: n.loads_t.p_set["site"] + np.array([0, 0, 0, np.spacing(4.0)]), load)
    assert _kept(lambda n: n.loads_t.p_set["site"].astype("float32"), load)
    # B2 the whole index equals the snapshots: a shorter or shifted copy stays.
    assert _kept(lambda n: n.loads_t.p_set["site"].iloc[:3], load)
    assert _kept(lambda n: n.loads_t.p_set["site"].set_axis(n.snapshots + pd.Timedelta("1h")), load)
    # B3 the same component, attribute and asset: another asset's, attribute's or component's column stays.
    pv = lambda n: n.generators_t.p_max_pu["pv"].copy()  # noqa: E731
    assert not _kept(pv, ("generators", "p_max_pu", "pv"))
    assert _kept(pv, ("generators", "p_max_pu", "grid"))
    assert _kept(pv, ("generators", "p_min_pu", "pv"))
    assert _kept(pv, ("stores", "p_max_pu", "pv"))
    # A key of another shape, or an attribute the walk does not hash (a solver output), stays.
    assert _kept(pv, ("generators", "pv"))
    assert _kept(pv, ("generators", "p", "pv"))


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
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=True)
    count, stamps, read = json.loads(out.stdout.strip().splitlines()[-1])
    assert count == 2 and read == stamps


def test_the_first_save_of_a_template_project_leaves_its_inputs_current(client, session_ctx):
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
    assert [W.matching_input_fingerprint(ctx, s, exact=e) for s, e in zip(stamps, (False, True))] == stamps
    assert [W._network_input_fingerprint(ctx, exact=exact) for exact in (False, True)] == stamps
