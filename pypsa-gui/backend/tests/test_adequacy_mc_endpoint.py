"""
GET/POST /results/mc (Phase 6 Task 6): the sequential-MC study surface.

Driven over the REAL HTTP stack with an authenticated TestClient — never by
calling the handler functions directly. That distinction has already earned
its keep once on this router: a direct-call test cannot see a missing
``HTTPException`` import (the name only resolves when the raise executes
through the app's exception middleware), and it bypasses auth, CSRF and the
per-session project context that the worker thread's state writes have to
agree with.

The MC endpoint is asynchronous by construction — a ten-asset ELCC study is
minutes of arithmetic — so every test here drives POST → poll → payload, with
a tiny network (2 units, 24 h) and small draw counts at a FIXED seed so the
assertions are stable rather than merely usually true.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest

from services.adequacy import study_rules
from services.adequacy.elcc import MAX_ELCC_ASSETS
from services.adequacy.enough_draws import MAX_LOOP_DRAWS
from services.adequacy.lole_verdict import MIN_LOOK
from services.adequacy.mc import MAX_DRAWS, mc_warning

# Small enough that a full ELCC bisection is a couple of seconds, large enough
# that the LOLE of this fixture is many multiples of the resolution floor.
DRAWS = 32
SEED = 7
# A CoV no 32-draw batch will miss, so the adaptive loop stops after one batch
# and `n_samples` is a pinned constant rather than a race with the sampler.
COV = 1.0

ELCC_ROW_KEYS = {
    "kind",
    "name",
    "nameplate_mw",
    "elcc_mw",
    "elcc_share",
    "status",
    "reason",
    "baseline_lole_h",
    "baseline_lole_ci",
}


def _network() -> pypsa.Network:
    """100 MW of flat load against two 60 MW units at q = 0.1.

    Either unit alone is 40 MW short, so P(shortfall) per hour is
    1 − 0.9² = 0.19 and the horizon LOLE (~4.6 h) sits two orders of magnitude
    above the 32-draw resolution floor (1/32 h) — i.e. ELCC is identifiable.
    """
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.snapshot_weightings.loc[:, :] = 1.0
    n.add("Carrier", "gas")
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=100.0)
    for g in ("g1", "g2"):
        n.add(
            "Generator",
            g,
            bus="b",
            carrier="gas",
            p_nom=60.0,
            outage_rate_value=0.1,
            outage_rate_basis="EFORd",
            mttr_hours=24.0,
        )
    return n


def _mixed_network() -> pypsa.Network:
    """One asset of EACH ELCC kind, plus the three things that must not appear.

    * ``g1`` / ``g2`` — explicit occurrence data → occurrence-bearing units
      (kind "generator"), 60 MW each so the tie-break by name is exercised.
    * ``batt`` — a StorageUnit at the electrical bus → kind "storage_unit".
    * ``wind`` — a ``p_max_pu`` SERIES and no occurrence data (carrier "wind"
      is deliberately absent from ``occurrence.CARRIER_DEFAULTS``) → must-take,
      kind "vre" at its PEAK contribution 0.8 × 200 = 160 MW.
    * ``__voll_b`` — the LP's VoLL slack. A slack is not an asset, and
      ``_resolve`` would 404 on it: it is neither in the sampled fleet nor in
      ``vre_profiles``.
    * ``dead`` — must-take with an all-zero profile: peak contribution 0, so
      there is no credit to measure and the bracket [0, 0] is degenerate.
    * ``h2gen`` — a generator on a NON-electrical bus, out of scope entirely.
    """
    n = _network()
    n.add("Carrier", "wind")
    n.add("Carrier", "load_shedding")
    n.add("Carrier", "battery")
    n.add("Carrier", "H2")

    # Mostly becalmed, one windy hour: the residual stays deep enough for the
    # fleet to shed, so the baseline LOLE is identifiable rather than zero.
    profile = pd.Series(0.1, index=n.snapshots)
    profile.iloc[12] = 0.8
    n.add("Generator", "wind", bus="b", carrier="wind", p_nom=200.0, p_max_pu=profile)
    n.add(
        "Generator",
        "dead",
        bus="b",
        carrier="wind",
        p_nom=90.0,
        p_max_pu=pd.Series(0.0, index=n.snapshots),
    )
    n.add(
        "Generator",
        "__voll_b",
        bus="b",
        carrier="load_shedding",
        p_nom=9999.0,
        marginal_cost=4000.0,
    )

    n.add(
        "StorageUnit",
        "batt",
        bus="b",
        carrier="battery",
        p_nom=50.0,
        max_hours=4.0,
        efficiency_store=0.95,
        efficiency_dispatch=0.95,
    )

    n.add("Bus", "h2bus", carrier="H2")
    n.add(
        "Generator",
        "h2gen",
        bus="h2bus",
        carrier="gas",
        p_nom=500.0,
        outage_rate_value=0.05,
        outage_rate_basis="EFORd",
        mttr_hours=12.0,
    )
    return n


def _no_candidates_network() -> pypsa.Network:
    """Load and a slack only — nothing an ELCC study could ever price."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=6, freq="h"))
    n.snapshot_weightings.loc[:, :] = 1.0
    n.add("Carrier", "load_shedding")
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=100.0)
    n.add(
        "Generator",
        "__voll_b",
        bus="b",
        carrier="load_shedding",
        p_nom=9999.0,
        marginal_cost=4000.0,
    )
    return n


def _barren_network() -> pypsa.Network:
    """The same shape with NO resolvable occurrence data — nothing to sample."""
    n = _network()
    for g in ("g1", "g2"):
        n.generators.at[g, "outage_rate_value"] = float("nan")
        n.generators.at[g, "carrier"] = "unobtainium"  # no library default
    return n


def _inconsistent_pair_network() -> pypsa.Network:
    """q = 0.95 with a 1 h MTTR — implied MTTF ≈ 0.05 h, under one timestep.

    ``transition_probs`` refuses the pair rather than clamping it (spec §2.2):
    a clamped chain simulates a DIFFERENT unavailability than the one entered,
    in the optimistic direction, with nothing said.
    """
    n = _network()
    n.generators.at["g1", "outage_rate_value"] = 0.95
    n.generators.at["g1", "mttr_hours"] = 1.0
    return n


@contextmanager
def _fake_running(state: dict, key: str):
    """Park a REAL live daemon thread under ``state[key]``.

    The 409 guards test ``thread.is_alive()``, not just the status string —
    a sentinel dict alone would prove nothing about the guard that ships.
    """
    release = threading.Event()
    t = threading.Thread(target=release.wait, daemon=True, name=f"fake-{key}")
    t.start()
    state[key] = {
        "status": "running",
        "result": None,
        "rows": [],
        "points": [],
        "error": None,
        "started_at": time.time(),
        "thread": t,
    }
    try:
        yield
    finally:
        release.set()
        t.join(timeout=5)
        state.pop(key, None)


def _poll(client, timeout: float = 300.0) -> dict:
    deadline = time.time() + timeout
    body: dict | None = None
    while time.time() < deadline:
        r = client.get("/api/results/mc")
        assert r.status_code == 200, r.text
        body = r.json()
        if body.get("status") in ("done", "failed", "aborted"):
            return body
        time.sleep(0.05)
    raise AssertionError(f"the MC run never finished: {body!r}")


# ── ★ 204 before any run ──────────────────────────────────────────────────


def test_get_mc_is_204_before_any_run(client, install_network):
    """★ Bite: serve 200 with an empty body instead of 204.

    204 is the "never run" signal the panel branches on; a 200 with a falsy
    body renders as a completed study with no numbers in it.
    """
    install_network(_network())
    r = client.get("/api/results/mc")
    assert r.status_code == 204, r.text
    assert r.content == b""


# ── ★ the run itself ──────────────────────────────────────────────────────


def test_post_runs_in_a_worker_and_serves_the_sibling_payload(
    client, install_network, session_state
):
    """★ Bite: leak the worker-thread handle into the GET payload.

    ``_state["mc"]`` carries a Thread; serving the dict unfiltered either
    500s on serialization or ships a non-JSON object to the panel.

    Also pins "VoLL NOT required" (spec §4): the installed solver config
    carries voll = 0, on which the sweep and the frontier both 422 — the MC
    reports hours and MWh, not euros, so a missing VoLL cannot make it wrong.
    """
    install_network(_network())
    cfg = session_state(client).get("solver_config")
    assert float(getattr(cfg, "voll", 0.0) or 0.0) == 0.0

    r = client.post(
        "/api/results/mc", json={"draws": DRAWS, "seed": SEED, "cov_target": COV}
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "running"

    body = _poll(client)
    assert body["status"] == "done", body
    assert "thread" not in body
    assert body["error"] is None
    assert isinstance(body.get("started_at"), float)
    assert body[study_rules.KEY] == study_rules.mark()[study_rules.KEY]

    res = body["result"]
    assert res["engine"] == "mc"
    assert res["fidelity"] == "sequential_mc"
    # Its generators can fail together (E4-40).
    shared = SimpleNamespace(starts=SimpleNamespace(groups=[1]))
    assert res["warning"] == mc_warning(shared)
    assert "apart from the failures that units share" in res["warning"]
    assert res["elcc"] == []

    m = res["metrics"]
    assert set(m) >= {
        "lole_hours",
        "lole_ci",
        "eue_mwh",
        "eue_ci",
        "by_period",
        "n_samples",
        "converged",
        "time_basis",
        "horizon_years",
        "resolution_floor_h",
        "warning",
    }
    # CIs cross the wire as 2-element JSON arrays, not tuples.
    assert isinstance(m["lole_ci"], list) and len(m["lole_ci"]) == 2
    assert isinstance(m["eue_ci"], list) and len(m["eue_ci"]) == 2
    assert m["lole_ci"][0] <= m["lole_hours"] <= m["lole_ci"][1]
    assert m["eue_ci"][0] <= m["eue_mwh"] <= m["eue_ci"][1]
    # No goal: by the first look, of at least 500 draws, the error is within COV.
    assert m["n_samples"] == MIN_LOOK
    assert m["converged"] is True
    assert m["time_basis"] == "hours_per_horizon"
    assert m["horizon_years"] == pytest.approx(24.0 / 8760.0)
    assert m["resolution_floor_h"] == pytest.approx(1.0 / MIN_LOOK)
    assert set(m["by_period"]) == {"ALL"}
    # 2 × 60 MW at q=0.1 against 100 MW: P(short) = 1 − 0.81 per hour, so the
    # 24 h horizon LOLE is ~4.6 h. A wide band — the point is that it is
    # neither zero nor the whole horizon.
    assert 2.0 < m["lole_hours"] < 8.0
    assert m["eue_mwh"] > 0.0


# ── ★ the mutual-exclusion mesh ───────────────────────────────────────────


def test_a_run_stopped_in_its_first_batch_is_stopped_without_a_result(
    client, install_network, session_state, monkeypatch
):
    from services.adequacy import mc

    install_network(_network())
    real = mc._simulate_blocks

    def stopped(inputs, **kw):
        kw["stop_event"].set()
        return real(inputs, **kw)

    monkeypatch.setattr(mc, "_simulate_blocks", stopped)
    r = client.post("/api/results/mc", json={"draws": DRAWS, "seed": SEED})
    assert r.status_code == 200, r.text
    body = _poll(client)
    assert (body["status"], body["result"]) == ("aborted", None)
    assert "before its first batch" in body["error"]


def test_409_mesh_between_mc_frontier_sweep_and_solve(
    client, install_network, session_state
):
    """★ Bite: drop the mc check from ``post_frontier``.

    The mesh has to be registered in BOTH directions: an MC study and a
    frontier study each hold the same network for minutes, and the loser of an
    unguarded race silently reads a network the other one is mutating.
    """
    install_network(_network())
    st = session_state(client)

    with _fake_running(st, "mc"):
        r = client.post("/api/results/mc", json={})
        assert r.status_code == 409, r.text
        assert "MC" in r.json()["detail"] or "mc" in r.json()["detail"]
        # …and the OTHER two studies must now refuse while mc runs. Both would
        # otherwise fall through to their VoLL 422, which is why the assert
        # names 409 explicitly.
        rf = client.post("/api/results/frontier", json={})
        assert rf.status_code == 409, rf.text
        rs = client.post("/api/results/fmea_sweep", json={"scenarios": []})
        assert rs.status_code == 409, rs.text

    with _fake_running(st, "frontier"):
        r = client.post("/api/results/mc", json={})
        assert r.status_code == 409, r.text

    with _fake_running(st, "fmea_sweep"):
        r = client.post("/api/results/mc", json={})
        assert r.status_code == 409, r.text

    # A foreground solve is a LIVE worker thread, not a status string: the
    # whole-branch review (S4) found the studies gating on the string, which
    # `/abort` flips to "aborted" while the worker runs on. The gate is
    # `_solver_in_flight()` now, so the fake solve must carry a thread.
    release = threading.Event()
    worker = threading.Thread(target=release.wait, daemon=True)
    worker.start()
    st["status"] = "running"
    st["thread"] = worker
    try:
        r = client.post("/api/results/mc", json={})
        assert r.status_code == 409, r.text
    finally:
        release.set()
        st["status"] = "idle"
        st["thread"] = None


# ── ★ nothing to sample ───────────────────────────────────────────────────


def test_422_when_no_unit_carries_occurrence_data(client, install_network):
    """★ Bite: skip the emptiness check.

    An empty fleet samples a constant zero capacity and reports the whole
    horizon as loss-of-load — a catastrophic-looking number produced by
    missing input data, not by the system.
    """
    install_network(_barren_network())
    r = client.post("/api/results/mc", json={"draws": 8, "cov_target": COV})
    assert r.status_code == 422, r.text
    assert "nothing to sample" in r.json()["detail"]


# ── the §2.2 inconsistent pair, surfaced synchronously ────────────────────


def test_422_for_an_inconsistent_unavailability_mttr_pair(client, install_network):
    """Bite: drop the ``transition_probs`` pre-flight loop in ``post_mc``.

    The pair is a property of the SNAPSHOT alone, so there is no reason to
    discover it a batch into a background run and report it as a failed study
    (the bitten variant returns 200/"running" and the 422 becomes an error
    string minutes later). The message has to name the unit — "inconsistent"
    with no name is unactionable in a fleet of 32.
    """
    install_network(_inconsistent_pair_network())
    r = client.post("/api/results/mc", json={"draws": 8, "cov_target": COV})
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert "g1" in detail and "MTTF" in detail
    assert client.get("/api/results/mc").status_code == 204


# ── ★ request validation ──────────────────────────────────────────────────


def test_404_for_an_unknown_elcc_asset_at_post_time(client, install_network):
    """★ Bite: drop the synchronous ``_resolve`` pre-check in ``post_mc``.

    Unknown assets are caught SYNCHRONOUSLY: a typo must not cost the user
    seven minutes of spinner before failing. Without the pre-check the POST
    returns 200/"running" and the KeyError surfaces minutes later as a failed
    study, which is why this test asserts the 404 AND that no run was started.
    """
    install_network(_network())
    r = client.post(
        "/api/results/mc",
        json={
            "draws": 8,
            "cov_target": COV,
            "elcc_assets": [{"kind": "generator", "name": "not_a_generator"}],
        },
    )
    assert r.status_code == 404, r.text
    assert "not_a_generator" in r.json()["detail"]
    # …and nothing was started.
    assert client.get("/api/results/mc").status_code == 204


def test_422_when_more_than_the_cap_of_elcc_assets_is_asked_for(
    client, install_network
):
    """★ Bite: drop the ELCC-asset cap enforcement."""
    install_network(_network())
    assets = [{"kind": "generator", "name": "g1"}] * (MAX_ELCC_ASSETS + 1)
    r = client.post(
        "/api/results/mc", json={"draws": 8, "cov_target": COV, "elcc_assets": assets}
    )
    assert r.status_code == 422, r.text
    assert str(MAX_ELCC_ASSETS) in r.json()["detail"]
    assert client.get("/api/results/mc").status_code == 204


def test_422_when_draws_exceed_the_engine_cap(client, install_network):
    """★ Bite: drop the draws cap enforcement."""
    install_network(_network())
    r = client.post("/api/results/mc", json={"draws": MAX_DRAWS + 1})
    assert r.status_code == 422, r.text
    assert str(MAX_DRAWS) in r.json()["detail"]
    assert client.get("/api/results/mc").status_code == 204


def test_422_for_an_unknown_elcc_kind(client, install_network):
    install_network(_network())
    r = client.post(
        "/api/results/mc",
        json={
            "draws": 8,
            "cov_target": COV,
            "elcc_assets": [{"kind": "transformer", "name": "g1"}],
        },
    )
    assert r.status_code == 422, r.text


# ── the ELCC happy path ───────────────────────────────────────────────────


def test_elcc_row_carries_exactly_the_nine_contract_keys(client, install_network):
    install_network(_network())
    r = client.post(
        "/api/results/mc",
        json={
            "draws": DRAWS,
            "seed": SEED,
            "cov_target": COV,
            "elcc_assets": [{"kind": "generator", "name": "g1"}],
        },
    )
    assert r.status_code == 200, r.text

    body = _poll(client)
    assert body["status"] == "done", body
    rows = body["result"]["elcc"]
    assert len(rows) == 1
    row = rows[0]
    assert set(row) == ELCC_ROW_KEYS
    assert row["kind"] == "generator"
    assert row["name"] == "g1"
    assert row["status"] == "ok"
    assert row["reason"] is None
    assert row["nameplate_mw"] == pytest.approx(60.0)
    # A last-in credit lives inside the bracket [0, nameplate] by construction.
    assert 0.0 <= row["elcc_mw"] <= 60.0
    assert row["elcc_share"] == pytest.approx(row["elcc_mw"] / 60.0)
    # Its own simulation, of the draws the request named (E4-32).
    assert body["result"]["elcc_draws"] == DRAWS
    assert row["baseline_lole_h"] == pytest.approx(4.56, rel=0.5)  # 0.19 x 24 h
    assert len(row["baseline_lole_ci"]) == 2


# ── GET /results/mc/elcc_candidates — what the picker may ask for ──────────
#
# This endpoint exists for ONE reason: `elcc_assets` was API-only, so a user
# could not request an ELCC study from the UI without guessing asset names and
# kinds out of the network editor. Its whole contract is AGREEMENT — every
# candidate it lists must be one `POST /results/mc` accepts, because a picker
# that offers a name the run then 404s on is worse than no picker at all.

CANDIDATE_KEYS = {"kind", "name", "nameplate_mw"}


def _candidates(client) -> dict:
    r = client.get("/api/results/mc/elcc_candidates")
    assert r.status_code == 200, r.text
    return r.json()


def test_elcc_candidates_enumerate_the_three_kinds(client, install_network):
    """★ Bite: drop the "vre" branch from the enumeration.

    The must-take generators are the half of the fleet a user is MOST likely
    to want a credit for — a wind farm's ELCC is the number the whole study
    exists to produce — and they are also the half no other surface lists
    (they are, by construction, absent from the COPT unit table). With the
    branch dropped the picker silently offers thermal and storage only, and
    the omission is invisible: the response is still well-formed.

    Membership is pinned in BOTH directions here: the three assets that must
    appear, and the three that must not (a slack, a zero-profile must-take,
    and a generator at a non-electrical bus).
    """
    install_network(_mixed_network())
    body = _candidates(client)
    assets = body["assets"]
    for a in assets:
        assert set(a) == CANDIDATE_KEYS, a
    by_name = {a["name"]: a for a in assets}

    assert by_name["g1"]["kind"] == "generator"
    assert by_name["g1"]["nameplate_mw"] == pytest.approx(60.0)
    assert by_name["g2"]["kind"] == "generator"

    assert by_name["batt"]["kind"] == "storage_unit"
    assert by_name["batt"]["nameplate_mw"] == pytest.approx(50.0)

    # The vre nameplate is the PEAK must-take contribution over the horizon
    # (profile × capacity), exactly `elcc._resolve`'s bracket top — not the
    # installed 200 MW, which the bisection never prices.
    assert by_name["wind"]["kind"] == "vre"
    assert by_name["wind"]["nameplate_mw"] == pytest.approx(0.8 * 200.0)

    assert "__voll_b" not in by_name  # a slack is not an asset
    assert "dead" not in by_name  # zero peak → no credit to measure
    assert "h2gen" not in by_name  # non-electrical bus, out of scope
    assert set(by_name) == {"g1", "g2", "batt", "wind"}


def test_elcc_candidates_echo_the_cap_and_sort_by_nameplate_then_name(
    client, install_network
):
    """The picker's cap comes FROM THE PAYLOAD, and the order is pinned.

    Descending nameplate puts the assets whose credit moves the answer at the
    top of a checkbox list the user may only tick ten of; ties break by name
    so the list is stable across requests rather than dependent on the
    component frames' insertion order.
    """
    install_network(_mixed_network())
    body = _candidates(client)
    assert body["max_assets"] == MAX_ELCC_ASSETS
    assert [(a["name"], a["nameplate_mw"]) for a in body["assets"]] == [
        ("wind", 160.0),
        ("g1", 60.0),
        ("g2", 60.0),
        ("batt", 50.0),
    ]


def test_elcc_candidates_is_200_with_an_empty_list_when_nothing_qualifies(
    client, install_network
):
    """200 + `[]`, never 204.

    An empty candidates list is an ANSWER — "this network has no asset whose
    capacity credit could be measured" — and the panel renders an explanatory
    line from it. A 204 collapses that into the same "no data" the client uses
    for "never fetched", and the picker would render a bare empty box.
    """
    install_network(_no_candidates_network())
    r = client.get("/api/results/mc/elcc_candidates")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["assets"] == []
    assert body["max_assets"] == MAX_ELCC_ASSETS


def test_a_slack_generator_cannot_be_priced_as_vre(client, install_network):
    """kind="vre" must reject names that are not must-take generators.

    The hole this pins (found during the candidates task): ``snapshot_inputs``
    used to build a ``vre_profiles`` entry for WHATEVER names the request
    asked, with no slack/electrical/must-take test — so ``{"kind": "vre",
    "name": "__voll_b"}`` was accepted and a 9999 MW LP slack was priced as
    wind: its "profile" (static p_max_pu × p_nom) un-netted into the residual
    as if it were generation the system could count on. The candidates
    endpoint never OFFERS it, but the run must also refuse it when asked
    directly — agreement has to hold in both directions or the 404 is just a
    UI convention.

    Bite (verified): restore the unfiltered ``for name in vre_assets`` loop in
    ``snapshot_inputs`` — this POST then returns 200 and the test fails.
    """
    install_network(_mixed_network())
    r = client.post(
        "/api/results/mc",
        json={"draws": 8, "elcc_assets": [{"kind": "vre", "name": "__voll_b"}]},
    )
    assert r.status_code == 404, r.text
    assert "__voll_b" in r.json()["detail"]

    # The non-electrical generator is equally not must-take on the electrical
    # system, whatever its p_max_pu says.
    r2 = client.post(
        "/api/results/mc",
        json={"draws": 8, "elcc_assets": [{"kind": "vre", "name": "h2gen"}]},
    )
    assert r2.status_code == 404, r2.text


def test_every_candidate_is_accepted_by_the_run_that_prices_it(client, install_network):
    """★ Bite: let the enumeration also list a slack generator (any asset
    `_resolve` rejects — a slack is neither in the sampled fleet nor in
    `vre_profiles`, so it is a KeyError → 404).

    THE reason this endpoint exists. The candidates are posted back VERBATIM
    as `elcc_assets` and the study must accept every one of them and price it:
    a picker that offers an asset the run refuses turns a two-click study into
    a 404 the user cannot act on, and the failure is silent until they try.

    "Prices it" means the row RESOLVES — it comes back with the nine contract
    keys and a legal status. A refusal status ("unidentifiable") is a
    resolved row; a failed run, or a missing row, is not.
    """
    install_network(_mixed_network())
    body = _candidates(client)
    assets = [{"kind": a["kind"], "name": a["name"]} for a in body["assets"]]
    assert 0 < len(assets) <= body["max_assets"]

    r = client.post(
        "/api/results/mc",
        json={"draws": DRAWS, "seed": SEED, "cov_target": COV, "elcc_assets": assets},
    )
    assert r.status_code == 200, r.text

    done = _poll(client)
    assert done["status"] == "done", done
    assert done["error"] is None
    rows = done["result"]["elcc"]
    assert [(r_["kind"], r_["name"]) for r_ in rows] == [
        (a["kind"], a["name"]) for a in assets
    ]
    for row in rows:
        assert set(row) == ELCC_ROW_KEYS, row
        # Phase 12e widened this union with `aborted` (a bisection stopped by
        # `/results/mc/abort`), and this set was not widened with it
        # (shipped-code review, finding 18). It cannot trip on this fixture —
        # nothing aborts here — but a set that silently lags the union is
        # exactly how the NEXT status ships unasserted.
        assert row["status"] in {"ok", "unidentifiable", "not_bracketed", "aborted"}
        assert row["nameplate_mw"] > 0.0


# ── Walkthrough asset-investment 01/07/08: goal verdict, draws, installed ──


def _set_goal(**fields):
    import dataclasses

    from services.pypsa_service import PyPSAService

    state = PyPSAService.get_solver_state()
    state["solver_config"] = dataclasses.replace(state["solver_config"], **fields)


def test_mc_result_carries_the_goal_verdict_and_its_draw_budget(
    client, install_network
):
    """The Expert MC reads the project's one goal and judges its LOLE with
    `lole_verdict` (01); the result names the draws it may take (08)."""
    install_network(_network())
    # ~4.6 h on a 24 h horizon. 8,760 h/yr is 24 h on this horizon: a pass;
    # 1 h/yr is 0.0027 h on it: a miss.
    _set_goal(target_lole_h=8760.0)
    assert (
        client.post(
            "/api/results/mc", json={"draws": DRAWS, "seed": SEED, "cov_target": COV}
        ).status_code
        == 200
    )
    body = _poll(client)
    assert body["status"] == "done", body
    goal = body["result"]["goal"]
    assert goal["target_lole_h"] == pytest.approx(8760.0)
    assert goal["target_source"] == "stored"
    assert goal["verdict"] == "pass"
    assert body["result"]["draws"] == {
        "first_batch": DRAWS,
        "max": MAX_LOOP_DRAWS,
        "cov_target": COV,
    }
    assert body["goal_sources"]["target_lole_h"] == "stored"
    # Draws the request named are its own; omitted, they are the goal's.
    assert body["goal_sources"]["mc_draws"] == "override"


def test_mc_result_misses_a_goal_below_its_lole(client, install_network):
    install_network(_network())
    _set_goal(target_lole_h=1.0)  # 0.0027 h on the 24 h horizon
    assert (
        client.post(
            "/api/results/mc", json={"draws": DRAWS, "seed": SEED, "cov_target": COV}
        ).status_code
        == 200
    )
    body = _poll(client)
    assert body["status"] == "done", body
    assert body["result"]["goal"]["verdict"] == "miss"
    assert body["result"]["goal"]["target_lole_h"] == pytest.approx(1.0)


def test_mc_result_has_no_verdict_without_a_goal(client, install_network):
    install_network(_network())
    _set_goal(target_lole_h=None, site_archetype="strong_grid")
    assert (
        client.post(
            "/api/results/mc", json={"draws": DRAWS, "seed": SEED, "cov_target": COV}
        ).status_code
        == 200
    )
    body = _poll(client)
    assert body["status"] == "done", body
    assert body["result"]["goal"] is None


def test_vre_elcc_rows_have_the_installed_capacity_beside_the_peak(
    client, install_network
):
    """A vre row's `nameplate_mw` is its peak output (0.8 × 200 = 160 MW);
    the installed 200 MW rides beside the rows (07). Rows keep their nine
    contract keys."""
    install_network(_mixed_network())
    assert (
        client.post(
            "/api/results/mc",
            json={
                "draws": DRAWS,
                "seed": SEED,
                "cov_target": COV,
                "elcc_assets": [{"kind": "vre", "name": "wind"}],
            },
        ).status_code
        == 200
    )
    body = _poll(client)
    assert body["status"] == "done", body
    row = body["result"]["elcc"][0]
    assert set(row) == ELCC_ROW_KEYS
    assert row["nameplate_mw"] == pytest.approx(160.0)
    assert body["result"]["elcc_installed"] == {
        "wind": {"mw": pytest.approx(200.0), "basis": "p_nom"}
    }


def test_mc_judges_an_unset_goal_against_the_site_types_and_says_so(
    client, install_network
):
    """GK A 30 A2: no goal set on a weak-grid site: the verdict is against
    the site type's assumed 3 h/yr, and the result says it was assumed."""
    install_network(_network())
    _set_goal(target_lole_h=None, site_archetype="weak_flexible")
    assert (
        client.post(
            "/api/results/mc", json={"draws": DRAWS, "seed": SEED, "cov_target": COV}
        ).status_code
        == 200
    )
    body = _poll(client)
    assert body["status"] == "done", body
    goal = body["result"]["goal"]
    assert (goal["target_lole_h"], goal["target_source"]) == (3.0, "default")
    assert goal["verdict"] == "miss"  # 4 h on 24 h is far above 3 h/yr


def test_mc_without_draws_takes_the_goals_and_names_its_source(client, install_network):
    install_network(_network())
    _set_goal(mc_draws=DRAWS)
    assert (
        client.post(
            "/api/results/mc", json={"seed": SEED, "cov_target": COV}
        ).status_code
        == 200
    )
    body = _poll(client)
    assert body["status"] == "done", body
    assert body["goal_sources"]["mc_draws"] == "stored"
    assert body["result"]["draws"]["first_batch"] == DRAWS


def test_installed_is_the_capacity_the_mc_draws_with_its_basis():
    """GK A 30 A6 / GK B3 1: `mw` is `copt.solved_capacity` (the size the MC
    samples), and `basis` names the figure it is. An extendable unit the
    solve declined, or one no solve has sized (PyPSA's 0.0 default), is 0 MW
    `not_built`, never its p_nom. A unit with no finite size reads null; an
    unknown name is None."""
    import pandas as pd
    import pypsa

    from services.adequacy.copt import solved_capacity
    from services.adequacy.mc_loop_runner import _installed

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "b")
    n.add("Generator", "wind", bus="b", p_nom=4.0, p_nom_extendable=True)
    n.add("Generator", "fixed", bus="b", p_nom=5.0)
    # Unsolved: p_nom_opt is PyPSA's 0.0 default.
    assert _installed(n, "wind") == {"mw": 0.0, "basis": "not_built"}
    assert _installed(n, "fixed") == {"mw": 5.0, "basis": "p_nom"}
    n.generators.loc["wind", "p_nom_opt"] = 6.0
    n.generators.loc["fixed", "p_nom_opt"] = 5.0
    n._objective = 1.0
    assert _installed(n, "wind") == {"mw": 6.0, "basis": "p_nom_opt"}
    assert _installed(n, "fixed") == {"mw": 5.0, "basis": "p_nom_opt"}
    # Declined by the solve: 0 MW, not the 4 MW nameplate.
    n.generators.loc["wind", "p_nom_opt"] = 0.0
    assert _installed(n, "wind") == {"mw": 0.0, "basis": "not_built"}
    # No solved size at all: the MC's p_nom fallback, named as such.
    n.generators.loc["wind", "p_nom_opt"] = float("nan")
    assert _installed(n, "wind") == {"mw": 4.0, "basis": "p_nom"}
    # Nothing finite: null, with the figure it would have read.
    n.generators.loc["fixed", ["p_nom", "p_nom_opt"]] = [float("inf"), float("nan")]
    assert _installed(n, "fixed") == {"mw": None, "basis": "p_nom"}
    # Every finite answer is the MC's own capacity, never a second rule.
    for name in ("wind", "fixed"):
        got = _installed(n, name)["mw"]
        if got is not None:
            assert got == solved_capacity(n.generators.loc[name])
    assert _installed(n, "nope") is None


# ── units on an assumed range (ASSUMED-RANGE-1) ───────────────────────────


def _ranged(*names, bad=(20.0, 60.0), failed_starts=True):
    """Either unit carries the load alone; a unit without a range never fails."""
    n = _network()
    if not failed_starts:
        n.generators["start_failure_rate"] = 0.0
    n.generators["p_nom"] = 120.0
    n.generators["outage_rate_value"] = 0.0
    for g in names:
        n.generators.loc[g, "outage_rate_value"] = float("nan")
        n.generators.loc[g, "outage_range"] = "own"
        n.generators.loc[g, ["failures_per_year_good", "repair_hours_good"]] = 0.01, 5.0
        n.generators.loc[g, ["failures_per_year_bad", "repair_hours_bad"]] = bad
    return n


def _check(client, install_network, n, target=8.76):
    install_network(n)
    _set_goal(target_lole_h=target)
    r = client.post(
        "/api/results/mc", json={"draws": 200, "seed": 5, "cov_target": COV}
    )
    assert r.status_code == 200, r.text
    body = _poll(client)
    assert body["status"] == "done", body
    return body["result"]


def test_a_pass_of_the_check_that_rests_on_a_battery_without_data_is_held(
    client, install_network
):
    """GK A2: through ``start_mc``, not only ``hold_check``."""
    n = _ranged()  # both units never fail, so the goal is met
    assert _check(client, install_network, n)["goal"]["verdict"] == "pass"
    n = _ranged()
    n.add("StorageUnit", "batt", bus="b", p_nom=10.0, max_hours=2.0)
    result = _check(client, install_network, n)
    assert result["goal"]["verdict"] == "not_confident"
    assert result["goal"]["confident"] is False
    missing = result["no_failure_data"]
    assert missing["names"] == ["batt"] and missing["holds"] is True
    assert missing["text"].startswith(
        "Reliability goal not decided. The goal is reached if “batt” never fails"
    )


def test_the_check_says_nothing_of_ranges_without_one(client, install_network):
    assert "assumed_ranges" not in _check(client, install_network, _ranged())


def test_the_check_names_the_unit_whose_range_decides(client, install_network):
    n = _ranged("g1")
    n.remove("Generator", "g2")
    result = _check(client, install_network, n, target=100.0)
    assert result["goal"]["verdict"] == "not_confident"
    said = result["assumed_ranges"]
    assert said["cause"] == "units" and said["deciding"] == [["g1"]]
    assert said["good_case"]["lole_h_per_year"] < 100.0
    assert said["bad_case"]["lole_h_per_year"] > 100.0
    # The figures shown are those of the bad case.
    assert result["metrics"]["lole_hours"] * 365 == pytest.approx(
        said["bad_case"]["lole_h_per_year"]
    )


def test_the_check_reaches_the_goal_only_at_the_bad_ends_too(client, install_network):
    result = _check(client, install_network, _ranged("g1"))
    assert result["goal"]["verdict"] == "pass"
    assert result["assumed_ranges"]["cause"] is None
    assert [u["name"] for u in result["assumed_ranges"]["units"]] == ["g1"]


def test_the_check_shows_the_average_of_a_plants_joint_failures(
    client, install_network
):
    """A plant of four units through the whole check (E4-56): both cases differ and the hours shown are neither's."""
    n = _ranged()
    n.remove("Generator", "g2")
    n.loads["p_set"] = 60.0
    n.loads_t["p_set"] = n.loads_t["p_set"].iloc[:, :0]
    for column, value in {"p_nom_mod": 30.0, "outage_rate_value": 0.2,
                          "outage_rate_basis": "FOR", "mttr_hours": 4.0}.items():  # fmt: skip
        n.generators[column] = value
    result = _check(client, install_network, n, target=100.0)
    said = result["assumed_ranges"]
    assert said["plants"] == [{"name": "g1", "units": 4, "good": "low", "bad": "high"}]
    shown = result["metrics"]["lole_hours"] * 365
    good, average, bad = (
        said[k]["lole_h_per_year"] for k in ("good_case", "average_case", "bad_case")
    )
    assert shown == pytest.approx(average) and len({good, average, bad}) == 3
    assert bad > good


def test_a_fleet_at_other_ends():
    from services.adequacy import range_certificate as RC
    from services.adequacy.assumed_ranges import End
    from services.adequacy.link_supply import sampled_fleet

    n = _ranged("g1", "g2")
    ends = {("generators", "g1"): End(1.0, 10.0), ("generators", "g2"): None}
    at = {u.name: u for u in sampled_fleet(RC.network_at(n, ends)).units}
    assert (at["g1"].q, at["g1"].mttr_hours) == (10 / 8760, 10.0)
    assert at["g2"].q == 0.0 and at["g2"].mttr_hours > 0.0


def test_the_other_ends_keep_the_projects_common_cause_groups(tmp_path):
    """The group takes its share of the rate of the case, not of the bad one."""
    from services.adequacy import mc_loop_runner as M
    from services.adequacy import range_certificate as RC
    from services.adequacy import ram_inputs
    from services.adequacy.assumed_ranges import End
    from services.adequacy.link_supply import sampled_fleet

    group = {"name": "same fuel", "kind": "gas_supply", "members": ["g1", "g2"]}
    ram_inputs.save_groups(tmp_path, 0, [{**group, "beta": 0.1}], lambda g: None)
    n = _ranged("g1", "g2")
    fleet = sampled_fleet(n)
    steps = M._ram_steps(n, str(tmp_path))
    as_run, _block, _basis = M._common_cause(n, fleet, str(tmp_path))
    assert steps(fleet) == as_run and len(as_run.common_cause) == 1

    end = End(1.0, 10.0)
    keys = [("generators", "g1"), ("generators", "g2")]
    case = steps(sampled_fleet(RC.network_at(n, dict.fromkeys(keys, end))))
    assert case.units[0].q < end.out
    assert case.common_cause[0].q < as_run.common_cause[0].q


def _undrawn_connection() -> pypsa.Network:
    """100 MW behind one connection that is out for 500 h once in 1,000 years: 2,000 draws of a week hold no such
    outage, so the simulation alone sees no shortfall, while the outage is worth 0.01 h."""
    n = _network()
    n.remove("Generator", ["g1", "g2"])
    n.set_snapshots(pd.date_range("2030-01-01", periods=168, freq="h"))
    n.add(
        "Generator",
        "connection",
        bus="b",
        carrier="gas",
        p_nom=100.0,
        outage_rate_value=0.00005,
        outage_rate_basis="FOR",
        mttr_hours=500.0,
        start_failure_rate=0.0,
    )
    n.loads["p_set"] = 100.0
    return n


def test_an_outage_no_draw_holds_keeps_the_check_from_saying_reached(
    client, install_network, monkeypatch
):
    """Through the endpoint, so that a merge that drops the rule there is seen (second pass (18))."""
    monkeypatch.setattr("services.adequacy.enough_draws.MAX_LOOP_DRAWS", MIN_LOOK)
    install_network(_undrawn_connection())
    _set_goal(target_lole_h=0.005 * 8760 / 168)  # 0.005 h in the week
    r = client.post(
        "/api/results/mc", json={"draws": 200, "seed": 5, "cov_target": COV}
    )
    assert r.status_code == 200, r.text
    result = _poll(client)["result"]
    metrics, goal = result["metrics"], result["goal"]
    assert metrics["lole_hours"] == 0.0 and metrics["lole_ci"][1] > 0.005
    assert [r["name"] for r in metrics["rare_outages"]] == ["connection"]
    assert goal["verdict"] == "not_confident" and goal["confident"] is False
    assert goal["held_by"] == ["connection"]


def test_the_cases_of_the_check_stop_at_the_draws_of_the_studys_cases(
    client, install_network, monkeypatch
):
    """At most 64,000 for the two cases and 4,000 for those that say which unit decides, or once the goal is missed.
    A site without assumed data keeps the full 256,000."""
    from services.adequacy import range_certificate as R
    from services.adequacy import site_shortfall

    asked, draw = [], site_shortfall.draw

    def spy(*args, **kw):
        asked.append((kw.get("limit"), kw.get("miss_limit")))
        return draw(*args, **kw)

    monkeypatch.setattr(site_shortfall, "draw", spy)
    result = _check(client, install_network, _ranged("g1", "g2"), target=100.0)
    assert result["assumed_ranges"]["cause"] == "units"
    assert asked[:2] == [(64_000, 4_000)] * 2
    assert asked[2:] and set(asked[2:]) == {(4_000, 4_000)}
    assert (R.CASE_DRAWS, R.SIDE_DRAWS, R.MISS_DRAWS) == (64_000, 4_000, 4_000)
    assert result["draws"]["max"] == 64_000
    asked.clear()
    assert _check(client, install_network, _ranged())["draws"]["max"] == 256_000
    assert asked == [(None, None)]


def test_a_case_that_ends_at_its_limit_without_a_decision_is_not_decided(
    client, install_network, monkeypatch
):
    """The goal lies on the hours themselves, so no number of draws tells: 500 are too few, and the tab says so."""
    from services.adequacy import range_certificate as R

    monkeypatch.setattr(R, "CASE_DRAWS", 500)
    n = _ranged("g1", bad=(20.0, 60.0))
    n.generators.loc["g1", ["failures_per_year_good", "repair_hours_good"]] = 20.0, 60.0
    n.remove("Generator", "g2")
    goal = 20.0 * 60.0  # hours out of service a year
    result = _check(client, install_network, n, target=goal)
    assert result["metrics"]["n_samples"] <= 500 == result["draws"]["max"]
    assert result["goal"]["verdict"] == "not_confident"
    assert result["goal"]["confident"] is False
    assert result["assumed_ranges"]["cause"] == "draws"
    low, high = (x * 365 for x in result["metrics"]["lole_ci"])
    assert low < goal < high


def test_every_case_of_the_check_is_simulated_as_the_first_one(
    client, install_network, monkeypatch
):
    """The same draws, the project's groups and windows, and the one rule for a goal, at both ends."""
    from services.adequacy import enough_draws, mc
    from services.adequacy import mc_loop_runner as M

    ran, judged, stepped = [], [], []
    simulate, rule, steps_of = mc.mc_adequacy, enough_draws.draw_plan, M._ram_steps

    def spy_run(fleet, **kw):
        ran.append((fleet, kw["seed"].entropy, kw["draws"]))
        return simulate(fleet, **kw)

    def spy_rule(run, fleet=None, target=None, **kw):
        if "either" not in kw:  # the rule's own call for one of the two battery results
            return rule(run, **kw)
        judged.append(
            (
                fleet,
                target,
                {k: kw[k] for k in ("seed", "first", "every_stage", "either")},
            )
        )
        return rule(run, fleet, target, **kw)

    def spy_steps(n, project_dir):
        steps = steps_of(n, project_dir)
        return lambda fleet: stepped.append(steps(fleet)) or stepped[-1]

    monkeypatch.setattr(mc, "mc_adequacy", spy_run)
    monkeypatch.setattr(enough_draws, "draw_plan", spy_rule)
    monkeypatch.setattr(M, "_ram_steps", spy_steps)
    # Without failed starts, which take a run of their own (E4-40).
    n = _ranged("g1", failed_starts=False)
    result = _check(client, install_network, n)
    assert result["assumed_ranges"]["cause"] is None
    assert len(ran) == 2 and {(seed, draws) for _f, seed, draws in ran} == {(5, 500)}
    assert [f for f, _t, _kw in judged] == [f for f, _s, _d in ran]
    assert judged[0][1:] == judged[1][1:]
    assert judged[0][2] == {
        "seed": 5,
        "first": 200,
        "every_stage": True,
        "either": True,
    }
    assert stepped == [ran[1][0]]


def test_the_other_ends_keep_the_projects_maintenance_windows(tmp_path, monkeypatch):
    from services.adequacy import mc_loop_runner as M
    from services.adequacy import ram_inputs
    from services.adequacy import range_certificate as RC
    from services.adequacy.assumed_ranges import End
    from services.adequacy.link_supply import sampled_fleet

    window = {"component": "g1", "start_h": 0, "end_h": 2}
    ram_inputs.save_windows(tmp_path, 0, [window], lambda w: None)
    n = _ranged("g1")
    ends = {("generators", "g1"): End(1.0, 10.0)}
    case = M._ram_steps(n, str(tmp_path))(sampled_fleet(RC.network_at(n, ends)))
    ((unit, out),) = case.planned_out
    assert case.units[unit].name == "g1" and out[:2].all() and not out[2:].any()


def test_a_battery_on_a_range_is_simulated_at_both_ends(client, install_network):
    n = _ranged()
    n.generators["p_nom"] = 1.0
    n.add("StorageUnit", "b1", bus="b", carrier="battery", p_nom=120.0, max_hours=100.0)
    n.storage_units["outage_rate_value"] = float("nan")
    n.storage_units["outage_range"] = "own"
    for col, v in (
        ("failures_per_year_good", 0.01),
        ("repair_hours_good", 5.0),
        ("failures_per_year_bad", 80.0),
        ("repair_hours_bad", 60.0),
    ):
        n.storage_units[col] = v
    said = _check(client, install_network, n, target=100.0)["assumed_ranges"]
    assert [u["name"] for u in said["units"]] == ["b1"]
    assert said["good_case"]["lole_h_per_year"] < said["bad_case"]["lole_h_per_year"]


def test_every_case_with_an_unknown_connection_is_simulated_with_both_battery_results(
    client, install_network, monkeypatch
):
    """BATTERY-RELIEF-2 (B5) beside a range: a case without the second result would read as a stopped run."""
    from services.adequacy import mc

    beside = []
    simulate = mc.mc_adequacy

    def spy(fleet, **kw):
        out = simulate(fleet, **kw)
        # The second result is drawn by itself, with the batteries counted the other way.
        if "battery_help" not in kw:
            beside.append((kw.get("beside"), out["batteries"].get("matters")))
        return out

    monkeypatch.setattr(mc, "mc_adequacy", spy)
    n = _ranged("g1")
    n.remove("Generator", "g2")
    n.add("StorageUnit", "batt", bus="b", p_nom=5.0, max_hours=2.0, outage_rate_value=0.0,
          outage_rate_basis="FOR", mttr_hours=1.0)  # fmt: skip
    n.buses["eh_poc"] = True
    result = _check(client, install_network, n, target=100.0)
    assert result["metrics"]["batteries"]["connection_unknown"]
    assert len(beside) > 1 and all(told for told, _matters in beside)
    assert any(matters for _told, matters in beside)
    assert "stopped" not in str(result["goal"]["settle_reason"])


@pytest.mark.parametrize(
    "target, said",
    [
        (8.76, "Reliability goal not decided: the run was stopped before every case"),
        (None, None),
    ],
)
def test_a_stop_between_the_two_cases_keeps_the_one_that_was_ready(
    client, install_network, monkeypatch, target, said
):
    """Before, the whole result was lost, the finished case with it."""
    from services.adequacy import enough_draws
    from services.adequacy.mc import BatchStopped

    rule, cases = enough_draws.draw_plan, []

    def one_case(run, fleet=None, target=None, **kw):
        if "either" in kw:
            cases.append(fleet)
            if len(cases) == 2:
                raise BatchStopped
        return rule(run, fleet, target, **kw) if fleet is not None else rule(run, **kw)

    monkeypatch.setattr(enough_draws, "draw_plan", one_case)
    n = _ranged("g1", failed_starts=False)
    result = _check(client, install_network, n, target)
    assert result["metrics"]["lole_hours"] is not None and len(cases) == 2
    if said is None:
        assert result["goal"] is None and result["metrics"]["stopped"] is True
    else:
        assert (
            result["goal"]["verdict"] == "not_confident"
            and result["goal"]["stopped"] is True
        )
        assert result["goal"]["undecided"].startswith(said)


def test_a_site_whose_hours_cannot_be_told_reads_not_decided(client, install_network):
    """E4-60: the study ends with the reason, not as failed and without any figure. "second" goes first and is empty
    after two hours of 5 MW above the 120 MW connections; the third hour needs 30 MW, and "bess" has 25."""
    from tests.test_adequacy_grid_connection import STATED, _site

    def study(load):
        n = _site(control=STATED, load=load)
        n.add("StorageUnit", "second", bus="site", carrier="battery", p_nom=5.0, max_hours=2.0)  # fmt: skip
        install_network(n)
        r = client.post("/api/results/mc", json={"draws": DRAWS, "seed": SEED, "elcc_assets": [{"kind": "storage_unit", "name": "bess"}]})  # fmt: skip
        assert r.status_code == 200, r.text
        return _poll(client)

    body = study([125.0, 125.0, 150.0] + [80.0] * 165)
    assert (body["status"], body["result"], body["error"]) == ("done", None, None)
    assert body["not_decided"].startswith(
        "Reliability goal not decided: only some batteries of this site react to a failure by themselves (“bess”)."
    )
    body = study(80.0)
    assert body["status"] == "done" and body.get("not_decided") is None
    assert body["result"]["metrics"]["lole_hours"] > 0.0
