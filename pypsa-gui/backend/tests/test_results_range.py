"""
The `from`/`to` contract on the /results/* series endpoints.

Solves a small network ONCE per module so the dispatch-freshness gate passes;
conftest's autouse `reset_backend` means the network must be re-installed per
test, which `solved_client` does.

Two coverage gaps found in review, both closed here without touching the
shared `tests/golden/fixture.py` (nine other test files depend on that
network's exact shape):

1. `store_dispatch` / `store_energy` / `transformers` have no `Store` /
   `Transformer` components on the golden network, so the four data-dependent
   parametrized tests always hit the 204 branch and skip — a copy-paste bug
   that declares `from_`/`to_` on the endpoint but forgets to forward them to
   `_serve_ts` would go undetected there. `_build_widened_network()` /
   `widened_client` add one of each, LOCALLY, to this file only.
2. Even with real data, a 204 on an endpoint the widened fixture GUARANTEES
   data for must fail the test, not skip it — `_expect_data` enforces that
   via `DATA_GUARANTEED_ENDPOINTS`. Skipping is reserved for the endpoints
   that genuinely have nothing to serve on this fixture (the three AC-PF
   endpoints, which need a `n.pf()` stage this module doesn't run).
3. The three AC-PF endpoints' forwarding still can't be exercised
   behaviourally (no PF stage = always 204), so a static check
   (`test_every_serve_ts_call_site_forwards_from_and_to`) reads
   `routers/results.py`'s AST and asserts every `_serve_ts(...)` call site
   literally contains `from_=from_, to_=to_` — catching the copy-paste bug
   with no dependency on fixture data at all.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.golden import fixture as gf

# Endpoints served by `_serve_ts`. Task 3 extends this to all sixteen.
SERVE_TS_ENDPOINTS = [
    "/api/results/generators",
    "/api/results/storage_dispatch",
    "/api/results/store_dispatch",
    "/api/results/store_energy",
    "/api/results/storage",
    "/api/results/lines",
    "/api/results/links",
    "/api/results/transformers",
    "/api/results/voltages",
    "/api/results/line_reactive",
    "/api/results/transformer_reactive",
]

# The subset of SERVE_TS_ENDPOINTS the WIDENED fixture (below) guarantees
# real dispatch on. A 204 from one of these is a regression (dispatch gate
# or `_result_df` broke), not a legitimate "no data" outcome — see
# `_expect_data`. The three AC-PF endpoints are deliberately excluded: they
# need a `n.pf()` stage this module doesn't run, so 204 stays a skip for them.
DATA_GUARANTEED_ENDPOINTS = [
    "/api/results/generators",
    "/api/results/storage_dispatch",
    "/api/results/store_dispatch",
    "/api/results/store_energy",
    "/api/results/storage",
    "/api/results/lines",
    "/api/results/links",
    "/api/results/transformers",
]

# Bespoke bodies — they call slice_ts directly rather than via _serve_ts.
BESPOKE_ENDPOINTS = [
    "/api/results/prices",
    "/api/results/curtailment",
    "/api/results/lost_load",
    "/api/results/loads",
]

# /unit_commitment is a COMPOSITE: {generators, status_grid, n_committable},
# and only `status_grid` carries index/columns/data. Its range block lives
# inside status_grid, so the shared assertions cannot address it.
COMPOSITE_ENDPOINT = "/api/results/unit_commitment"

ALL_SERIES_ENDPOINTS = SERVE_TS_ENDPOINTS + BESPOKE_ENDPOINTS


@pytest.fixture()
def solved_client(client, reset_backend):
    """
    A client whose backend holds a solved network, so `_dispatch_ready` passes.

    Re-installed per test on purpose: conftest's `reset_backend` is autouse and
    calls `PyPSAService.reset_network()` before AND after every test, so a
    session-scoped solved network cannot stay installed.
    """
    n = gf.solve_golden_network()
    gf.install_golden(n)
    return client


def _build_widened_network():
    """
    The golden network plus one `Store` and one `Transformer` — the two
    component classes the golden network doesn't carry, so
    `/store_dispatch`, `/store_energy` and `/transformers` have nothing to
    serve and every data-dependent test on them skips instead of running.

    Deliberately NOT added to `tests/golden/fixture.py`: that network feeds
    economics/compare/coverage assertions in nine other test files, and
    changing its composition would change the numbers all of them anchor
    against. This widening is LOCAL to this file.

    Isolated on its own bus pair (`store_bus`, `trafo_bus`) with its own
    generator and loads, so it cannot perturb dispatch/sizing on any of the
    golden network's existing assets — the new components only exchange
    power with each other.
    """
    n = gf.build_golden_network()

    n.add("Bus", "store_bus")
    n.add(
        "Generator",
        "store_feed",
        bus="store_bus",
        carrier="gas",
        p_nom=20.0,
        p_nom_extendable=False,
        marginal_cost=40.0,
    )
    n.add("Load", "store_load", bus="store_bus", p_set=5.0)
    n.add(
        "Store",
        "widen_store",
        bus="store_bus",
        e_nom=50.0,
        e_cyclic=True,
        capital_cost=0.0,
        marginal_cost=0.0,
    )

    n.add("Bus", "trafo_bus")
    n.add(
        "Transformer",
        "widen_trafo",
        bus0="store_bus",
        bus1="trafo_bus",
        s_nom=100.0,
        x=0.1,
        r=0.01,
    )
    n.add("Load", "trafo_load", bus="trafo_bus", p_set=5.0)

    return n


_WIDENED_SOLVED = None


def _solve_widened_network():
    """
    Build + solve the widened network once per process — mirrors
    `gf.solve_golden_network()` (fixture.py:155-180) exactly: same
    `SolverConfig`, same `with_periodized_cost_defaults` wrapper, same
    `n.optimize()` call — so this fixture's solved state is produced the
    same way the golden one's is, just on a wider component set.
    """
    global _WIDENED_SOLVED
    if _WIDENED_SOLVED is None:
        from services.solver_service import SolverConfig, with_periodized_cost_defaults

        n = _build_widened_network()
        cfg = SolverConfig(
            discount_rate=gf.GOLDEN_DISCOUNT_RATE,
            multi_investment_periods=True,
            investment_periods=list(gf.GOLDEN_PERIODS),
        )
        with with_periodized_cost_defaults(n, cfg):
            n.optimize(solver_name="highs", multi_investment_periods=True)
        _WIDENED_SOLVED = n
    return _WIDENED_SOLVED


@pytest.fixture()
def widened_client(client, reset_backend):
    """
    Like `solved_client`, but backed by the widened network so
    `DATA_GUARANTEED_ENDPOINTS` all have real dispatch to slice.
    """
    n = _solve_widened_network()
    gf.install_golden(n)
    return client


def _ranged(client, url, **params):
    r = client.get(url, params=params)
    assert r.status_code in (200, 204), f"{url} -> {r.status_code}: {r.text[:400]}"
    return r


def _expect_data(r, url):
    """
    Route a 204 to the right outcome: FAIL for an endpoint the widened
    fixture guarantees data on (a regression in the dispatch gate or
    `_result_df`), SKIP for one that genuinely has nothing to serve here
    (the AC-PF endpoints, absent a `n.pf()` stage).
    """
    if r.status_code == 200 and r.json().get("voll_applied") is False:
        # UX overhaul S2b: lost load answers 200 `voll_applied: false` (not
        # modelled — no series at all) where it used to answer 204; there is
        # nothing to range, exactly as with the 204 it replaced.
        pytest.skip(f"{url}: lost load not modelled on this fixture (no VoLL)")
    if r.status_code != 204:
        return
    if url in DATA_GUARANTEED_ENDPOINTS:
        pytest.fail(
            f"{url} returned 204, but the widened fixture guarantees data for "
            f"this endpoint (Store + Transformer added) — the dispatch gate "
            f"or _result_df regressed"
        )
    pytest.skip(f"{url} has no data on this fixture network")


@pytest.mark.parametrize("url", ALL_SERIES_ENDPOINTS)
def test_endpoint_accepts_from_and_to(solved_client, url):
    """A 422 here means the endpoint never declared the parameters."""
    r = _ranged(solved_client, url, **{"from": 0, "to": 0})

    assert r.status_code != 422


@pytest.mark.parametrize("url", ALL_SERIES_ENDPOINTS)
def test_ranged_response_echoes_what_it_served(widened_client, url):
    r = _ranged(widened_client, url, **{"from": 0, "to": 0})
    _expect_data(r, url)

    body = r.json()
    assert "range" in body, f"{url} returned no range block"
    assert set(body["range"]) == {"from", "to", "total", "complete", "capped"}
    assert body["range"]["from"] == 0
    assert body["range"]["to"] == 0
    assert len(body["data"]) == 1, "one row requested, one row expected"


@pytest.mark.parametrize("url", ALL_SERIES_ENDPOINTS)
def test_unranged_response_carries_no_range_key(widened_client, url):
    """The no-parameter path must stay byte-identical for existing consumers."""
    r = _ranged(widened_client, url)
    _expect_data(r, url)

    assert "range" not in r.json()


@pytest.mark.parametrize("url", ALL_SERIES_ENDPOINTS)
def test_a_server_slice_equals_the_same_slice_taken_client_side(widened_client, url):
    """
    The invariant this whole feature rests on: moving the window from after
    the download to before it must not change a single value. This is also
    what catches an off-by-one in the inclusive bounds.
    """
    full = _ranged(widened_client, url)
    _expect_data(full, url)
    full_body = full.json()
    if len(full_body["data"]) < 3:
        pytest.skip(f"{url} has too few rows to window")

    sliced = _ranged(widened_client, url, **{"from": 1, "to": 2}).json()

    assert sliced["columns"] == full_body["columns"]
    assert sliced["index"] == full_body["index"][1:3]
    assert sliced["data"] == full_body["data"][1:3]
    # `periods` is parallel to `index`/`data` on multi-period payloads (the
    # golden fixture is multi-period) — a slice that recomputed `periods`
    # from the PRE-slice frame instead of windowing it alongside `data` would
    # pass every other assertion here while silently mislabelling which
    # investment period each served row belongs to.
    assert sliced.get("periods") == full_body.get("periods", [])[1:3]


@pytest.mark.parametrize("url", ALL_SERIES_ENDPOINTS)
def test_complete_is_false_for_a_window_and_true_for_the_whole(widened_client, url):
    full = _ranged(widened_client, url)
    _expect_data(full, url)
    total = len(full.json()["data"])
    if total < 2:
        pytest.skip(f"{url} has too few rows to window")

    whole = _ranged(widened_client, url, **{"from": 0, "to": total - 1}).json()
    window = _ranged(widened_client, url, **{"from": 0, "to": 0}).json()

    assert whole["range"]["complete"] is True
    assert window["range"]["complete"] is False


def test_a_one_row_request_is_small(widened_client):
    """The canvas win, as a regression guard rather than a claim."""
    r = _ranged(widened_client, "/api/results/generators", **{"from": 0, "to": 0})
    _expect_data(r, "/api/results/generators")

    assert len(r.content) < 8_192, f"one row serialised to {len(r.content)} bytes"


def test_the_endpoint_list_covers_every_series_endpoint():
    """
    Guards against a seventeenth series endpoint being added and silently
    escaping this contract. Mirrors the SURFACES matrix from the
    trustworthy-numbers work: the list is the test, not a comment.
    """
    import re
    from pathlib import Path

    src = Path(__file__).resolve().parents[1] / "routers" / "results.py"
    text = src.read_text()
    declared = set(re.findall(r'@results_router\.get\("([^"]+)"', text))

    ranged = {u.removeprefix("/api/results") for u in ALL_SERIES_ENDPOINTS}
    ranged.add(COMPOSITE_ENDPOINT.removeprefix("/api/results"))

    # The twelve aggregate endpoints: a snapshot range is meaningless for a
    # scalar or a per-asset roll-up, so they are excluded BY NAME. Adding a
    # new endpoint forces a deliberate choice between the two lists.
    aggregates = {
        "/cost_breakdown",
        "/objective_decomposition",
        "/economics_by_carrier",
        "/statistics",
        "/lcoh",
        "/ac_pf/status",
        "/losses",
        "/carrier_kpis",
        "/emissions",
        "/line_duals",
        "/price_drivers",
        "/asset_economics",
        # The Results headline strip's cards (ui-modern 03): one figure each.
        "/headline_kpis",
        # homer-parity 01a: one share per period, not a series.
        "/renewable_fraction",
        # homer-parity 01b: per-snapshot records and the binding list, not a
        # windowed index/columns/data frame.
        "/operating_reserve",
        # Grid-to-process process view (ticket 04): per-product and per-unit
        # records; each inventory carries its own level list, not index/columns/data.
        "/process_view",
        # Energy flows (site commercial UX A1): Source -> Via -> Destination
        # rows and a CSV of them. The window is positional, per period, and
        # narrows the rows; the payload is not index/columns/data.
        "/energy_flows",
        "/energy_flows.csv",
        # Load shape (site commercial UX A2): heatmaps, a week, monthly and
        # annual energy in one structured payload; `from`/`to` narrow the
        # heatmaps by position, `week` picks the profile.
        "/load_shape",
        # Curtailment by cause (IPP ticket 05): per-plant MWh by cause, with
        # per-period sums; no per-snapshot series to slice.
        "/curtailment/by_cause",
        # AdequacyReport — a structured report, not a time series (adequacy
        # plan Phase 1 Task 3).
        "/adequacy",
        # COPT screening adequacy + FMECA ranking (Phase 2) — structured.
        "/copt",
        # The firm-capacity (reserve-margin) result (Phase 8 §4) — the
        # PERSISTED solve-time stash: one row per investment period plus the
        # derating table. `peak_snapshots` names the hours the credit was
        # measured over, but the payload carries no per-snapshot series, so a
        # snapshot range would have nothing to slice.
        "/reserve_margin",
        # Contingency-sweep lifecycle (Phase 4) — status + rows, no series.
        "/fmea_sweep",
        # All computed failure-mode rows on one list (Phase 4 Task 4).
        "/fmea_modes",
        # Reliability/cost frontier lifecycle (Phase 5) — status + the
        # target→(cost, EUE) points, no per-snapshot series. Registered late:
        # the endpoint landed without a line here, which is exactly the drift
        # this test exists to catch.
        "/frontier",
        # Sequential-MC study lifecycle (Phase 6) — status + a metrics/ELCC
        # sibling payload. `by_period` is a per-BLOCK roll-up, not a snapshot
        # series, so a snapshot range would have nothing to slice.
        "/mc",
        # Edge Investment Case P2 WP2.5 — a bill, settlement lines and a gap;
        # the CFE score's per-period totals. No per-snapshot series.
        "/billing",
        "/cfe_score",
        # P3 WP3.4 — ledger lines and totals per period, no snapshot axis.
        "/value_flows",
        # IC P4 WP4.6b — the finance run's status and its report: annual
        # cashflows by year and stream, no snapshot axis.
        "/investment_case",
        "/investment_case/report",
        # IC P4 WP4.6d — the report as a workbook (annual rows, no snapshot axis).
        "/investment_case/export.xlsx",
        # Business-case 20 — the sensitivities' NPV and IRR per step, no snapshot axis.
        "/investment_case/sensitivities",
        # Results workbook (RW-01): the whole horizon by design; a snapshot range
        # would cut the Overview's per-period KPIs.
        "/workbook.xlsx",
        # The picker's view list: ids and labels, no series.
        "/workbook/views",
        # The ELCC candidate list for the panel's asset picker (Phase 6) — one
        # row per eligible asset with its nameplate, no snapshot axis at all.
        "/mc/elcc_candidates",
        # Coupling-loop lifecycle (Phase 7) — status, verdict and one row per
        # ITERATE (an ε and the MC metrics of the plan it produced). The axis
        # is the search, not the horizon, so a snapshot range would have
        # nothing to slice. The POST and the /coupling_loop/abort POST are not
        # scanned by this test at all (it reads `@results_router.get` only);
        # both carry their ROUTE_SURFACES entries in test_golden_coverage.py,
        # which is the registry that sees every method.
        "/coupling_loop",
        # Margin-loop lifecycle (Phase 9) — the same shape on the other
        # lever: status, verdict and one row per ITERATE (a reserve
        # margin and the MC metrics of the plan it produced). The axis is
        # the search, not the horizon. The POST and the
        # /margin_loop/abort POST are not scanned by this test at all (it
        # reads `@results_router.get` only); both carry their
        # ROUTE_SURFACES entries in test_golden_coverage.py.
        "/margin_loop",
        # Energy Hub reference-design surfaces — structured reports /
        # comparison tables / study lifecycle status, no snapshot series.
        "/eh_study",
        # guided-results 02a: the provenance walk of one study figure, steps not a series.
        "/eh_study/why/{figure}",
        "/eh_reference_design",
        "/eh_readiness",
        "/eh_review",
        "/eh_redundancy",
        "/eh_levers",
        "/eh_dtc",
        "/eh_dtc_planning",
        # Grid-to-process 03: the binary operational check, one row per
        # period (cost gap, extra shortfall, flag) and its ledger.
        "/process_uc_check",
        # Grid-to-process 13: grid risk to production, one row per product.
        "/grid_risk_production",
    }

    # Typed native projections do not use index/columns/data or from/to:
    # loadflow-view owns window_from/window_to and bounded chart arrays;
    # run-view serves an immutable recorded section without slicing it.
    # Their window/no-fallback behavior is exercised by
    # test_results_source_navigation.py and test_loadflow_summary.py.
    # run-evidence.json serves that same section as a file (LC-03 past-run parity).
    aggregates.update({"/loadflow-view", "/run-view", "/run-evidence.json"})
    aggregates.add("/front")  # DC 01: the front study record, not a series
    # Business case (business-case 08a): the inputs state, the preset variants
    # and the stored case are structured documents, not index/columns/data.
    aggregates.update(
        {
            "/business_case",
            "/business_case/inputs",
            "/business_case/preset",
            "/business_case/options",
        }
    )
    # CO2 limit goal (DC review 02): the goal's limit, per-period caps and refusal.
    aggregates.add("/co2_limit")
    # FMECA worksheet (DC chain 16): a table of failure modes and its workbook.
    aggregates.update({"/fmeca", "/fmeca.xlsx"})
    aggregates.add("/fmeca/common_cause")  # DC chain 72: the stored groups
    aggregates.add("/fmeca/maintenance")  # DC chain 72 PR 2a: the stored windows
    aggregates.add(
        "/running_study"
    )  # te 59 item 3: which studies run now, not a series
    unclassified = declared - ranged - aggregates
    assert not unclassified, (
        f"unclassified /results endpoints: {sorted(unclassified)} — add each to "
        f"ALL_SERIES_ENDPOINTS (if it returns index/columns/data) or to "
        f"`aggregates` (if it does not)"
    )


def test_unit_commitment_carries_its_range_inside_status_grid(solved_client):
    r = solved_client.get(COMPOSITE_ENDPOINT, params={"from": 0, "to": 0})
    assert r.status_code in (200, 204), r.text[:400]
    if r.status_code == 204:
        pytest.skip("no committable units on this fixture network")

    body = r.json()
    grid = body.get("status_grid")
    if grid is None:
        pytest.skip("no status grid on this fixture network")

    assert "range" not in body, (
        "range belongs beside index/columns/data, not at the top"
    )
    assert grid["range"]["from"] == 0
    assert grid["range"]["to"] == 0
    assert len(grid["data"]) == 1


def test_prices_data_adjusted_and_fallback_stay_aligned_with_a_ranged_window(
    widened_client,
):
    """
    `/prices` attaches two extra per-snapshot arrays alongside `data`:
    `data_adjusted` (merit-order-corrected duals) and `fallback_per_snapshot`
    (analytical fallback when duals are all zero). Both are computed against
    the FULL frame before slicing — the correction logic itself must see the
    whole series — but they are positionally aligned to `data` row-for-row,
    so they must be sliced to the SAME served bounds before being returned.

    Catches: removing either the `data_adjusted = data_adjusted[lo:hi+1]` or
    the `fallback_per_snapshot = fallback_per_snapshot[lo:hi+1]` slice from
    `get_prices` in `routers/results.py`. Without it, a ranged request
    returns a short `data` next to full-length parallel arrays, and a UI
    indexing `data_adjusted[i]` against `data[i]` silently renders another
    snapshot's price as if it were this one's.
    """
    r = _ranged(widened_client, "/api/results/prices", **{"from": 0, "to": 0})
    _expect_data(r, "/api/results/prices")

    body = r.json()
    assert len(body["data_adjusted"]) == len(body["data"]), (
        "data_adjusted desynchronised from data under a ranged request"
    )
    if body.get("fallback_per_snapshot"):
        assert len(body["fallback_per_snapshot"]) == len(body["data"]), (
            "fallback_per_snapshot desynchronised from data under a ranged request"
        )


def test_prices_fallback_per_snapshot_stays_aligned_with_a_ranged_window(
    client, reset_backend
):
    """
    `fallback_per_snapshot` only appears when the LP duals are all zero —
    exactly the degraded state a user is staring at when prices look broken
    and they are trying to work out why. It must stay aligned with a sliced
    `data` under a ranged request, same as `data_adjusted` above, but
    neither the golden nor the widened fixture's real solve ever reaches
    `all_zero=True` (both carry costed generators with distinct marginal
    costs — 50/10/40/100 — so LP duals are never uniformly zero). The
    `if body.get("fallback_per_snapshot"):` guard in the test above
    therefore never fires on either fixture, so the fallback slice in
    `get_prices` has never actually been exercised.

    Force the degraded path deterministically WITHOUT faking the network:
    solve the widened network normally — real dispatch, real costs, same
    setup `_solve_widened_network` uses — THEN overwrite the solved
    network's own `buses_t.marginal_price` with zeros before installing it.
    That drives `all_zero=True` while leaving `generators_t.p` — the real
    dispatch `fallback_per_snapshot` is actually computed FROM — untouched,
    so the production code path runs for real rather than a synthetic one.
    Stripping costs or congestion from the network to reach all-zero duals
    honestly would produce an unrepresentative network purely to satisfy a
    test, which is its own defect.

    Catches: removing the `fallback_per_snapshot = fallback_per_snapshot[lo
    : hi + 1]` slice from `get_prices`.
    """
    from services.solver_service import SolverConfig, with_periodized_cost_defaults

    n = _build_widened_network()
    cfg = SolverConfig(
        discount_rate=gf.GOLDEN_DISCOUNT_RATE,
        multi_investment_periods=True,
        investment_periods=list(gf.GOLDEN_PERIODS),
    )
    with with_periodized_cost_defaults(n, cfg):
        n.optimize(solver_name="highs", multi_investment_periods=True)
    # Zeroing here, post-solve, not by editing the network's costs/topology:
    # this fixture's real duals are non-zero BY CONSTRUCTION (costed
    # generators, real congestion), so overwriting the solved output is the
    # only way to reach get_prices's all-zero-duals branch without deleting
    # the very economics that make this network representative. Real
    # dispatch (`generators_t.p`) is left untouched — that is what
    # `fallback_per_snapshot` actually reads.
    n.buses_t.marginal_price.loc[:, :] = 0.0
    gf.install_golden(n)

    r = _ranged(client, "/api/results/prices", **{"from": 0, "to": 0})
    _expect_data(r, "/api/results/prices")

    body = r.json()
    assert body.get("fallback_per_snapshot"), (
        "fallback_per_snapshot was empty — the all-zero-duals branch never fired"
    )
    assert len(body["fallback_per_snapshot"]) == len(body["data"]), (
        "fallback_per_snapshot desynchronised from data under a ranged request"
    )


# ── Static forwarding check: closes the AC-PF endpoints' coverage gap ──────
#
# /voltages, /line_reactive and /transformer_reactive default to
# source="ac_pf" and need a PF stage to carry any data — running one is a
# bigger lift than this task warrants. But the exact copy-paste bug Step 6
# manufactured (declare from_/to_ on the endpoint signature, forget to
# forward them to `_serve_ts`) is detectable WITHOUT data: read the source.


def _serve_ts_call_sites():
    """
    Parse `routers/results.py` and return one `(endpoint_function_name,
    ast.Call)` pair per `_serve_ts(...)` call site. AST rather than regex so
    formatting/line-wrapping can't dodge the check, and walking function
    defs lets a failure name the offending endpoint instead of a line number.
    """
    path = Path(__file__).resolve().parents[1] / "routers" / "results.py"
    tree = ast.parse(path.read_text(), filename=str(path))

    sites = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for inner in ast.walk(node):
            if (
                isinstance(inner, ast.Call)
                and isinstance(inner.func, ast.Name)
                and inner.func.id == "_serve_ts"
            ):
                sites.append((node.name, inner))
    return sites


def test_every_serve_ts_call_site_forwards_from_and_to():
    """
    Every `_serve_ts(...)` call site in `routers/results.py` must literally
    forward `from_=from_` and `to_=to_`. A site that declares the Query
    params on its own signature but forgets to pass them through would be
    invisible to every behavioural test above whenever the endpoint has no
    data to slice (204 short-circuits before `from_`/`to_` matter) — this
    test doesn't need data at all.
    """
    sites = _serve_ts_call_sites()
    assert len(sites) == 11, f"expected 11 _serve_ts call sites, found {len(sites)}"

    missing = []
    for func_name, call in sites:
        forwarded = {
            kw.arg
            for kw in call.keywords
            if kw.arg in ("from_", "to_")
            and isinstance(kw.value, ast.Name)
            and kw.value.id == kw.arg
        }
        if forwarded != {"from_", "to_"}:
            missing.append(func_name)

    assert not missing, (
        f"these endpoint functions call _serve_ts without forwarding both "
        f"from_=from_ and to_=to_: {missing}"
    )
