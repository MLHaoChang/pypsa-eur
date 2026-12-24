"""
Exhaustive-by-default: every fixture class, on every surface, is either
COVERED or EXCLUDED with a written reason.

Opt-in was rejected because it reproduces the exact failure being fixed.
Forgetting to opt Links into asset_economics produces SILENCE, and silence is
how the missing Link block shipped. Inverting the default turns an absence into
a decision with a name on it.
"""
from __future__ import annotations

import ast
import pathlib

from smoke.json_fragments import extend, named_with_file
from tests.golden import coverage as cov


def test_every_class_on_every_surface_is_covered_or_excluded():
    holes = []
    for surface in cov.SURFACES:
        covered = cov.COVERAGE.get(surface, set())
        for cls in sorted(cov.FIXTURE_CLASSES):
            if cls in covered:
                continue
            if (surface, cls) in cov.EXCLUSIONS:
                continue
            holes.append(f"{surface} x {cls}")
    assert not holes, (
        "Undeclared surface/class pairs. Either the surface reports this class "
        "(add it to COVERAGE) or it deliberately does not (add it to EXCLUSIONS "
        "with a reason):\n  " + "\n  ".join(holes)
    )


def test_exclusion_reasons_are_real_sentences():
    # A reason of "n/a" is an absence with extra steps.
    weak = [
        f"{s} x {c}: {why!r}"
        for (s, c), why in cov.EXCLUSIONS.items()
        if len(why.strip()) < 25
    ]
    assert not weak, "Exclusion reasons must explain WHY:\n  " + "\n  ".join(weak)


def test_no_exclusion_contradicts_its_coverage_entry():
    both = [
        f"{s} x {c}"
        for (s, c) in cov.EXCLUSIONS
        if c in cov.COVERAGE.get(s, set())
    ]
    assert not both, "Listed as both covered and excluded:\n  " + "\n  ".join(both)


def test_every_surface_has_a_coverage_entry():
    missing = [s for s in cov.SURFACES if s not in cov.COVERAGE]
    assert not missing, f"surfaces with no COVERAGE entry: {missing}"


# ── IMPORTANT-3 (final review, 2026-08-03): a tenth surface must be caught ──
#
# `coverage.SURFACES` is a hand-maintained tuple with no link to the actual
# routes. `test_golden_economics.py::test_every_surface_agrees_on_every_
# covered_asset` asserts `set(ADAPTERS) | set(NO_ADAPTER_REASONS) ==
# set(SURFACES)` — that catches forgetting an ADAPTER for a known surface,
# not forgetting the SURFACE itself. A tenth economics endpoint added to
# routers/{results,simulation,compare,asset_results}.py is invisible to the
# entire apparatus until someone remembers to list it — the exact failure
# mode this whole task exists to eliminate, one level up the stack.
#
# CHOSEN APPROACH: an explicit allowlist of every route handler in the four
# modules, asserted (by AST scan) to be COMPLETE — any new `@router.get` /
# `.post` / `.put` in these files fails the test until a human adds it here
# and states whether it is an economics surface.
#
# REJECTED: a purely static scan for "route handlers whose OWN function body
# contains a dict literal or keyword argument named capex/fixed_cost-ish".
# Measured empirically against this codebase (2026-08-03) before writing
# this test: of the 9 surfaces already in `coverage.SURFACES`, only 3
# (`cost_breakdown`, `lcoh`, `asset_economics`) actually construct such a
# dict/keyword INSIDE their own route-handler body. The other 6 delegate to
# a helper — sometimes in the SAME file (`get_economics_by_carrier` calls
# `_compute_economics_summary`; `get_results_summary` calls
# `_compute_capacity_summary`, which builds a `CapacityComparison(...)` via
# keyword args several call-frames away), sometimes fully generic
# (`asset_results.py`'s `get_asset_results` / `export_asset_results_xlsx`
# never mention "capex" anywhere in that file at all — the metric ids live
# in `services/asset_results/registry.py`). A key/kwarg scan restricted to
# the handler's own AST subtree would therefore have missed 6 of the 9 real
# surfaces already known to exist — not a near-miss, a majority miss — so it
# cannot be trusted to catch a 10th surface built the same (common) way.
# Resolving this properly would need whole-program call-graph tracing, which
# is a lot of machinery for a regression guard. The allowlist is simpler and
# strictly stronger: it fails on EVERY new route, economics or not, which
# is over-inclusive (a new dispatch-only endpoint also trips it) but never
# under-inclusive — the direction that actually matters here.
ROUTE_FILES: dict[str, str] = {
    "routers/results.py": "results_router",
    "routers/simulation.py": "router",
    "routers/compare.py": "router",
    "routers/asset_results.py": "router",
    # Plan S5 (review v1 S8): the decision-study routes serve the investment
    # case (since U2 the Investment Case engine's; the pro forma was deleted
    # in WP10).
    "routers/studies.py": "router",
}

# (file, function name) -> frozenset of `coverage.SURFACES` ids this route
# contributes to (empty frozenset for a route that reports no CAPEX/fixed-cost
# economics at all). One entry per `@<router>.get/post/put(...)`-decorated
# top-level function in the four files above, verified complete by
# `test_every_route_is_declared_or_the_scan_below_catches_it`.
ROUTE_SURFACES: dict[tuple[str, str], frozenset[str]] = {
    # ── routers/results.py ──────────────────────────────────────────────
    ("routers/results.py", "get_loadflow_view"): frozenset(),  # loading, no economics
    # Retained metrics/sections are verbatim evidence, not a new economics roll-up.
    ("routers/results.py", "get_run_view"): frozenset(),
    # The run view's kept evidence as a file (LC-03 past-run parity): the
    # same bytes as export_run_evidence, re-serialised by no one, so no own
    # economics surface.
    ("routers/results.py", "get_run_evidence_file"): frozenset(),
    # Native physics/VoLL screening; no CAPEX or fixed-cost economics roll-up.
    ("routers/results.py", "get_plausibility"): frozenset(),
    ("routers/results.py", "get_cost_breakdown"):          frozenset({"cost_breakdown"}),
    ("routers/results.py", "get_objective_decomposition"):  frozenset(),
    ("routers/results.py", "get_economics_by_carrier"):     frozenset({"economics_by_carrier"}),
    ("routers/results.py", "get_statistics"):                frozenset({"statistics"}),
    ("routers/results.py", "get_generator_results"):         frozenset(),
    ("routers/results.py", "get_storage_dispatch_results"):  frozenset(),
    ("routers/results.py", "get_store_dispatch_results"):    frozenset(),
    ("routers/results.py", "get_store_energy_results"):      frozenset(),
    ("routers/results.py", "get_storage_results"):            frozenset(),
    ("routers/results.py", "get_line_results"):               frozenset(),
    ("routers/results.py", "get_link_results"):               frozenset(),
    ("routers/results.py", "get_lcoh"):                       frozenset({"lcoh"}),
    # Grid-to-process ticket 04: product tonnes and lost-production EUR; no CAPEX or fixed cost.
    ("routers/results.py", "get_process_view"):               frozenset(),
    # Grid-to-process ticket 13: grid risks in lost tonnes and lost-production EUR; no CAPEX or fixed cost.
    ("routers/results.py", "get_grid_risk_production"):       frozenset(),
    ("routers/results.py", "get_ac_pf_status"):               frozenset(),
    ("routers/results.py", "get_losses_summary"):             frozenset(),
    ("routers/results.py", "get_carrier_kpis"):               frozenset(),
    ("routers/results.py", "get_emissions"):                  frozenset(),
    ("routers/results.py", "get_transformer_results"):        frozenset(),
    ("routers/results.py", "get_unit_commitment"):            frozenset(),
    ("routers/results.py", "get_line_duals"):                 frozenset(),
    ("routers/results.py", "get_voltages"):                   frozenset(),
    ("routers/results.py", "get_line_reactive"):               frozenset(),
    ("routers/results.py", "get_transformer_reactive"):        frozenset(),
    ("routers/results.py", "get_prices"):                     frozenset(),
    ("routers/results.py", "get_price_drivers"):               frozenset(),
    ("routers/results.py", "get_curtailment"):                 frozenset(),
    ("routers/results.py", "get_lost_load"):                   frozenset(),
    # Adequacy / solution-FMEA surfaces. None of them reports an economics
    # SURFACE id: they carry reliability metrics and failure-mode rows, whose
    # € figures are derived from VoLL × unserved energy inside the adequacy
    # services rather than from the economics roll-ups this allowlist tracks.
    ("routers/results.py", "get_adequacy"):                    frozenset(),
    ("routers/results.py", "get_reserve_margin"):              frozenset(),
    # Grid-to-process 03: the binary operational check (operating-cost gap, shortfall), no CAPEX roll-up.
    ("routers/results.py", "get_process_uc_check"):            frozenset(),
    ("routers/results.py", "get_copt"):                        frozenset(),
    ("routers/results.py", "get_fmea_modes"):                  frozenset(),
    ("routers/results.py", "get_fmea_sweep"):                  frozenset(),
    ("routers/results.py", "post_fmea_sweep"):                 frozenset(),
    ("routers/results.py", "get_frontier"):                    frozenset(),
    ("routers/results.py", "post_frontier"):                   frozenset(),
    ("routers/results.py", "get_mc"):                          frozenset(),
    ("routers/results.py", "post_mc"):                         frozenset(),
    ("routers/results.py", "get_mc_elcc_candidates"):          frozenset(),
    ("routers/results.py", "get_coupling_loop"):               frozenset(),
    ("routers/results.py", "post_coupling_loop"):              frozenset(),
    ("routers/results.py", "post_coupling_loop_abort"):        frozenset(),
    ("routers/results.py", "post_mc_abort"):                   frozenset(),
    ("routers/results.py", "post_frontier_abort"):             frozenset(),
    ("routers/results.py", "post_fmea_sweep_abort"):           frozenset(),
    ("routers/results.py", "get_margin_loop"):                 frozenset(),
    ("routers/results.py", "post_margin_loop"):                frozenset(),
    ("routers/results.py", "post_margin_loop_abort"):          frozenset(),
    ("routers/results.py", "get_eh_study"):                    frozenset(),
    ("routers/results.py", "post_eh_study_http"):               frozenset(),
    ("routers/results.py", "post_eh_study_abort"):             frozenset(),
    ("routers/results.py", "get_eh_study_why"):                frozenset(),  # guided-results 02a: quotes the record's figures, derives no €
    # EH reference-design fragments (report / tables). No economics SURFACES —
    # same adequacy-style € derivation as get_adequacy / get_frontier above.
    ("routers/results.py", "get_eh_reference_design"):         frozenset(),
    ("routers/results.py", "get_eh_readiness"):                frozenset(),  # P14 preflight: no economics
    ("routers/results.py", "get_eh_review"):                   frozenset(),  # P24 review of the stored report: quotes it, derives no €
    ("routers/results.py", "get_eh_redundancy"):               frozenset(),
    ("routers/results.py", "get_eh_levers"):                   frozenset(),
    ("routers/results.py", "get_eh_dtc"):                      frozenset(),
    ("routers/results.py", "get_eh_dtc_planning"):             frozenset(),
    ("routers/results.py", "get_load_results"):                frozenset(),
    ("routers/results.py", "get_asset_economics"):             frozenset({"asset_economics"}),
    # P2 WP2.5 — commercial results; the golden network has no commercial
    # config (204), covered by tests/test_results_billing.py instead.
    ("routers/results.py", "get_billing"):                     frozenset(),
    ("routers/results.py", "get_cfe_score"):                   frozenset(),
    # homer-parity 01a: an energy share, not an economics figure.
    ("routers/results.py", "get_renewable_fraction"):          frozenset(),
    # homer-parity 01b: headroom in MW, not an economics figure.
    ("routers/results.py", "get_operating_reserve"):           frozenset(),
    ("routers/results.py", "get_value_flows"):                 frozenset(),   # P3 WP3.4
    # Site commercial UX A1: physical energy (MWh), not an economics figure.
    ("routers/results.py", "get_energy_flows"):                frozenset(),
    ("routers/results.py", "get_energy_flows_csv"):            frozenset(),
    # Site commercial UX A2: load shape (MW, MWh), not an economics figure.
    ("routers/results.py", "get_load_shape"):                  frozenset(),
    # IPP ticket 05: curtailed MWh split by cause, physical energy, not an
    # economics figure; covered by tests/test_curtailment_by_cause.py.
    ("routers/results.py", "get_curtailment_by_cause"):        frozenset(),
    ("routers/results.py", "preview_billing"):                 frozenset(),   # P3 WP3.7b
    # IC P4 WP4.6b — the finance run and its report: its own oracle gate
    # (tests/qa_investment_case.py, the SAM parity cases), not a coverage SURFACE.
    ("routers/results.py", "get_investment_case"):             frozenset(),
    ("routers/results.py", "post_investment_case"):            frozenset(),
    ("routers/results.py", "post_investment_case_abort"):      frozenset(),
    ("routers/results.py", "get_investment_case_report"):      frozenset(),
    ("routers/results.py", "get_investment_case_export"):      frozenset(),
    # Business case 08a: its figures are checked by tests/test_business_case_engine.py
    # (the engine's own tie-outs, BC4/BC5), not a coverage SURFACE.
    ("routers/results.py", "get_business_case"):                frozenset(),
    ("routers/results.py", "post_business_case"):               frozenset(),
    ("routers/results.py", "post_business_case_abort"):         frozenset(),
    ("routers/results.py", "get_business_case_inputs"):         frozenset(),
    ("routers/results.py", "put_business_case_inputs"):         frozenset(),
    ("routers/results.py", "get_business_case_preset"):         frozenset(),
    # Business case 09: the line table's select lists and refusals; no figure.
    ("routers/results.py", "get_business_case_options"):        frozenset(),
    # Results workbook (RW-01): re-reports cost_breakdown / economics_by_carrier
    # and the stored case report in Excel; it computes no figure of its own.
    ("routers/results.py", "get_results_workbook"):            frozenset(),
    # RW-03: lists the views a workbook can hold, with availability; no figures.
    ("routers/results.py", "get_results_workbook_views"):      frozenset(),
    # ui-modern 03: the headline strip re-reports cost_breakdown and the
    # checked facts; it computes no figure of its own.
    ("routers/results.py", "get_headline_kpis"):               frozenset(),
    # ── routers/simulation.py ───────────────────────────────────────────
    ("routers/simulation.py", "get_solver_config"):    frozenset(),
    ("routers/simulation.py", "update_solver_config"):  frozenset(),
    # IC P3 WP3.0: participants and value-flow assignment; config, reports no figures.
    ("routers/simulation.py", "get_value_flows"):       frozenset(),
    ("routers/simulation.py", "get_value_flow_designer"): frozenset(),   # P3 WP3.6
    ("routers/simulation.py", "put_value_flows"):       frozenset(),
    ("routers/simulation.py", "get_unit_size"):         frozenset(),   # E4-56: the size of one unit, in MW; no economics
    ("routers/simulation.py", "put_unit_size"):         frozenset(),
    ("routers/simulation.py", "get_poc_state"):         frozenset(),   # H4: is the PoC open; no economics
    ("routers/simulation.py", "build_value_flow_template"): frozenset(),
    # IC P4 WP4.6b: the finance inputs; config, reports no figures.
    ("routers/simulation.py", "get_finance"):           frozenset(),
    ("routers/simulation.py", "put_finance"):           frozenset(),
    ("routers/simulation.py", "check_solvers"):         frozenset(),
    ("routers/simulation.py", "capabilities"):          frozenset(),
    ("routers/simulation.py", "asset_costs"):           frozenset({"asset_costs"}),
    ("routers/simulation.py", "preflight"):             frozenset(),
    ("routers/simulation.py", "run"):                   frozenset(),
    ("routers/simulation.py", "lock_status"):           frozenset(),
    ("routers/simulation.py", "force_reset"):            frozenset(),
    ("routers/simulation.py", "abort"):                 frozenset(),
    ("routers/simulation.py", "run_ac_pf"):              frozenset(),
    ("routers/simulation.py", "get_status"):             frozenset(),
    ("routers/simulation.py", "get_log_history"):        frozenset(),
    ("routers/simulation.py", "log_stream"):             frozenset(),
    # ── routers/compare.py ──────────────────────────────────────────────
    # Task 20: `installed_capacity_by_carrier` / `storage_capacity_by_
    # carrier` on CompareState are exactly the same shape of per-carrier
    # capacity claim `compare_capacity` makes on ResultsSummary — give it its
    # own coverage.SURFACES id (compare_overview) rather than leaving it the
    # one Compare-tab route with no entry at all.
    ("routers/compare.py", "get_compare_state"): frozenset({"compare_overview"}),
    # One endpoint, nine surfaces: each optional field of the same
    # ResultsSummary response is its own coverage.SURFACES id because each
    # is computed by a different `_compute_*_summary` function with its own
    # component-class coverage (Task 20 brought the other seven tabs in
    # alongside the original two).
    ("routers/compare.py", "get_results_summary"): frozenset({
        "compare_capacity", "compare_economics", "compare_dispatch",
        "compare_loading", "compare_prices", "compare_emissions",
        "compare_curtailment", "compare_lost_load", "compare_storage_cycling",
    }),
    # AS-10: the intent comparison job routes report sizing-loop results, not CAPEX/fixed-cost economics.
    ("routers/compare.py", "post_intent_comparison"):         frozenset(),
    ("routers/compare.py", "get_intent_comparison"):          frozenset(),
    ("routers/compare.py", "post_intent_comparison_abort"):   frozenset(),
    ("routers/compare.py", "get_intent_comparison_defaults"): frozenset(),
    # ── routers/asset_results.py ────────────────────────────────────────
    ("routers/asset_results.py", "list_assets"):                frozenset(),
    ("routers/asset_results.py", "export_asset_results_xlsx"):   frozenset({"asset_results_xlsx"}),
    ("routers/asset_results.py", "get_asset_results"):           frozenset({"asset_results"}),
    # ── routers/studies.py (decision studies, guided investment study) ──
    # Only the two case routes report investment economics; the rest are the
    # study record, its run lifecycle and the assumptions ledger (inputs).
    ("routers/studies.py", "list_studies"):          frozenset(),
    ("routers/studies.py", "create_study"):          frozenset(),
    ("routers/studies.py", "get_study"):             frozenset(),
    ("routers/studies.py", "patch_study"):           frozenset(),
    ("routers/studies.py", "delete_study"):          frozenset(),
    ("routers/studies.py", "run_study"):             frozenset(),
    ("routers/studies.py", "get_study_run"):         frozenset(),
    ("routers/studies.py", "abort_study_run"):       frozenset(),
    ("routers/studies.py", "get_ledger"):            frozenset(),
    ("routers/studies.py", "put_ledger"):            frozenset(),
    ("routers/studies.py", "get_ledger_csv"):        frozenset(),
    ("routers/studies.py", "get_ledger_row_why"):    frozenset(),
    ("routers/studies.py", "get_option_case"):       frozenset({"investment_case"}),
    ("routers/studies.py", "get_option_case_xlsx"):  frozenset({"investment_case_xlsx"}),
    # S6: the findings report the battery's value; the tornado routes start,
    # report and stop the worker whose result the findings read.
    ("routers/studies.py", "get_findings"):           frozenset({"decision_findings"}),
    ("routers/studies.py", "start_findings_tornado"): frozenset(),
    ("routers/studies.py", "get_findings_tornado"):   frozenset(),
    ("routers/studies.py", "abort_findings_tornado"): frozenset(),
    # homer-parity 03a: the supply-architecture table reads each fork's LP
    # objective and overnight capex, not an investment-case figure, so it
    # reports no economics surface.
    ("routers/studies.py", "start_supply_architectures"): frozenset(),
    ("routers/studies.py", "get_supply_architectures"):   frozenset(),
    ("routers/studies.py", "abort_supply_architectures"): frozenset(),
    ("routers/studies.py", "start_system_type_map"): frozenset(),
    ("routers/studies.py", "get_system_type_map"):   frozenset(),
    ("routers/studies.py", "abort_system_type_map"): frozenset(),
    # S7: the decision report — assembled once, then rendered; every
    # rendering shows the same verdict facts and case KPIs.
    ("routers/studies.py", "assemble_report"):        frozenset({"decision_report"}),
    ("routers/studies.py", "get_report"):             frozenset({"decision_report"}),
    ("routers/studies.py", "get_report_html"):        frozenset({"decision_report"}),
    ("routers/studies.py", "get_report_docx"):        frozenset({"decision_report"}),
    ("routers/studies.py", "get_report_xlsx"):        frozenset({"decision_report"}),
    # S8: the intake's reads. The library lists inputs; the preview shows the
    # load as the pack reads it and the grid-only bill from the S3 bill
    # calculator (pinned by its own tests) — no investment economics.
    ("routers/studies.py", "get_study_library"):      frozenset(),
    ("routers/studies.py", "preview_intake"):         frozenset(),
}


def _scan_route_handlers() -> set[tuple[str, str]]:
    """
    AST-walk the four router modules for every top-level function decorated
    with `<router_var>.get(...)` / `.post(...)` / `.put(...)` / `.delete(...)`
    / `.patch(...)`. Top-level only (`tree.body`, not `ast.walk`) — a nested
    helper decorated for unrelated reasons should not masquerade as a route.
    Handles `async def` too (`log_stream` is an SSE route) — `ast.walk`-style
    single-type checks silently skip `AsyncFunctionDef`, which is exactly how
    that route was nearly missed while building this test.
    """
    backend_root = pathlib.Path(__file__).resolve().parents[1]
    found: set[tuple[str, str]] = set()
    methods = {"get", "post", "put", "delete", "patch"}
    for rel_path in ROUTE_FILES:
        src = (backend_root / rel_path).read_text(encoding="utf-8")
        tree = ast.parse(src, filename=rel_path)
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if (
                    isinstance(dec, ast.Call)
                    and isinstance(dec.func, ast.Attribute)
                    and dec.func.attr in methods
                ):
                    found.add((rel_path, node.name))
                    break
    return found


# A new route handler declares its surfaces as a fragment instead of a row in
# ROUTE_SURFACES above (RETRO-FRAG-1): `golden_route_surfaces.d/<branch>.json`,
# format in that folder's README. A fragment adds rows; one naming a row above fails.
ROUTE_SURFACES_FILE = pathlib.Path(__file__).with_name("golden_route_surfaces.json")
PYTHON_ROUTE_SURFACES = ROUTE_SURFACES


def _surface_row(key, surfaces):
    file, sep, fn = key.partition("::")
    if not (sep and file.startswith("routers/") and file.endswith(".py") and fn.isidentifier()):
        raise ValueError(f'a key is "routers/<file>.py::<handler>", not {key!r}')
    if not (isinstance(surfaces, list) and all(isinstance(x, str) for x in surfaces)):
        raise ValueError("surfaces is a list of coverage.SURFACES ids ([] for none)")
    return (file, fn), frozenset(surfaces)


def route_surfaces(base: pathlib.Path = ROUTE_SURFACES_FILE) -> dict[tuple[str, str], frozenset[str]]:
    """ROUTE_SURFACES: the rows above plus the fragments'."""
    return extend(PYTHON_ROUTE_SURFACES, base, "routes", _surface_row)


ROUTE_SURFACES = route_surfaces()


def test_every_route_handler_is_declared_in_the_surfaces_allowlist():
    scanned = _scan_route_handlers()
    declared = set(ROUTE_SURFACES)
    assert scanned == declared, (
        "routers/{results,simulation,compare,asset_results}.py route "
        "handlers drifted from ROUTE_SURFACES in this file -- new routes: "
        f"{scanned - declared}, routes removed/renamed: "
        f"{named_with_file(ROUTE_SURFACES_FILE, ('routes',), [f'{f}::{n}' for f, n in sorted(declared - scanned)])}. "
        "Add (or remove) the entry, and if it's a new economics endpoint "
        "give it a coverage.SURFACES id (or an empty frozenset with a "
        "reason if it deliberately reports none)."
    )


def test_every_declared_surface_is_a_real_coverage_surface():
    claimed = frozenset().union(*ROUTE_SURFACES.values()) if ROUTE_SURFACES else frozenset()
    assert claimed == set(cov.SURFACES), (
        "ROUTE_SURFACES and coverage.SURFACES disagree -- claimed by a route "
        f"but not in SURFACES: {claimed - set(cov.SURFACES)}; in SURFACES "
        f"but no route claims it: {set(cov.SURFACES) - claimed}"
    )
