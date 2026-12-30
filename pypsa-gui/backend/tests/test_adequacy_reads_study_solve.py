# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""After a study with no LOPF, the FMECA, the COPT and the workbook's FMEA read the study's own solve
(owner decisions TE2E-30-1, TE2E-30-2; dc-expert 02 and 08)."""

from __future__ import annotations

import io

import pytest
from openpyxl import load_workbook

from models.energy_hub import ReferenceDesignReport, SectionState, empty_section_map
from services import dirty_state, study_solve
from services.adequacy import study_rules
from services.adequacy.eh_report import EH_REPORT_STORE_KEY, store_eh_report
from tests.test_fmea_modes_single_source import _mode

BUILT = "genset_new"
BUILT_MW = 36.5
TOP = "link:site_transformer:forced_outage"
PAYLOAD = {
    "rows": [_mode(TOP, "site_transformer", "B", "Link", 7.0e6)],
    "top_n": 10,
    "class_a": {
        "status": "ok",
        "rows": [
            _mode(f"generator:{BUILT}:forced_outage", BUILT, "A", "Generator", 12.5e3)
        ],
    },
    "voll_eur_per_mwh": 5000.0,
}


def _solved(n, built=BUILT_MW):
    """``n`` as a solve leaves it: every size written, a dispatch for every generator."""
    n = n.copy()
    for table, nom in (
        (n.generators, "p_nom"),
        (n.links, "p_nom"),
        (n.storage_units, "p_nom"),
    ):
        table[f"{nom}_opt"] = table[nom]
    n.generators.loc[BUILT, "p_nom_opt"] = built
    n.generators_t.p = n.generators_t.p.reindex(
        columns=n.generators.index, fill_value=0.0
    )
    n.generators_t.p[:] = 1.0
    return n


def _cfg(**kw):
    from services.solver_service import SolverConfig

    cfg = SolverConfig()
    cfg.voll = 5000.0
    for k, v in kw.items():
        setattr(cfg, k, v)
    return cfg


def _report(payload=PAYLOAD):
    sections = empty_section_map(default="skipped")
    if payload is not None:
        sections["fmea_top"] = SectionState(status="ok", payload=payload)
    return ReferenceDesignReport(
        archetype="strong_grid", pack_hash="p", assumptions_hash="a", sections=sections
    )


@pytest.fixture(scope="module")
def template():
    from project_templates import eh_templates as T

    return T.BUILDERS["eh_datacenter"]()


@pytest.fixture
def after_study(template, install_network, tmp_projects_dir, monkeypatch):
    """The live network a study leaves (nothing sized) beside the study's own solve and its report."""
    from routers import results as R
    from services.pypsa_service import PyPSAService

    install_network(template.copy(), name="P")
    (tmp_projects_dir / "P").mkdir(parents=True, exist_ok=True)
    ctx = PyPSAService.get_active_context()
    monkeypatch.setitem(R._state, "solver_config", _cfg())
    ctx.solver_state["eh_study"] = {
        "status": "done",
        "report": {},
        "finished_at": 100.0,
        "started_at": 90.0,
        "network_revision": dirty_state.revision(),
        **study_rules.mark(),
    }
    # After the record, as a study does: the solve is kept under that run's id (batch 1222).
    study_solve.keep(ctx.solver_state, _solved(template), _cfg())
    store_eh_report(ctx.solver_state, _report())
    return ctx


def _get(client, url):
    r = client.get(url)
    assert r.status_code == 200, r.text
    return r


def _names(body, key="per_mode"):
    return {m["name"] for m in body[key]}


def _workbook_fmea(client, title="Failure modes"):
    ws = load_workbook(
        io.BytesIO(_get(client, "/api/results/workbook.xlsx?all=true").content)
    )["FMEA"]
    grid = [list(r) for r in ws.iter_rows(values_only=True)]
    at = next(
        i for i, r in enumerate(grid) if r[0] == title and grid[i + 1][0] == "Scenario"
    )
    head = grid[at + 1]
    rows = []
    for r in grid[at + 2 :]:
        if r[0] is None:
            break
        rows.append(dict(zip(head, r)))
    return rows, "\n".join(str(r[0]) for r in grid if r[0])


def _same_rows(rows, modes):
    """The workbook's rows are the tab's, figure for figure, each in the column of its own basis."""
    from services.results_workbook import views_adequacy as V

    columns = {
        "per_horizon": (V.CRITICALITY, V.SEVERITY),
        "per_horizon_legacy": (V.CRITICALITY, V.SEVERITY),
        "annualised": (V.CRITICALITY_PER_YEAR, V.SEVERITY_PER_EVENT),
    }
    assert [(r["mode_id"], r["failure_class"]) for r in rows] == [
        (m["mode_id"], m["failure_class"]) for m in modes
    ]
    for r, m in zip(rows, modes):
        basis = m.get("criticality_basis") or "per_horizon"
        figure = {c: None if r[c] == "not_established" else r[c] for c in r}
        criticality, severity = columns[basis]
        for column, field in (
            (criticality, "criticality_eur_per_year"),
            (severity, "severity_eur"),
            (V.OCCURRENCE, "occurrence_per_year"),
            (V.DELTA_EUE, "delta_eue_mwh"),
        ):
            assert figure[column] == pytest.approx(m[field]), (m["mode_id"], field)
        others = {c for pair in columns.values() for c in pair} - {
            criticality,
            severity,
        }
        assert all(figure[c] is None for c in others), m["mode_id"]


# ── finding 02 ──────────────────────────────────────────────────────────────


def test_the_fmeca_and_its_workbook_list_the_unit_the_study_built(client, after_study):
    r = _get(client, "/api/results/fmeca")
    assert BUILT in _names(r.json(), "rows")
    assert r.headers[study_solve.SOURCE_HEADER] == "study"
    ws = load_workbook(io.BytesIO(_get(client, "/api/results/fmeca.xlsx").content))[
        "FMECA"
    ]
    assert BUILT in {row[0] for row in ws.iter_rows(values_only=True)}


def test_the_copt_counts_the_unit_the_study_built(client, after_study):
    r = _get(client, "/api/results/copt")
    assert BUILT in _names(r.json())
    assert r.headers[study_solve.SOURCE_HEADER] == "study"
    assert "left_out" not in r.json()


def test_the_live_rows_of_fmea_modes_read_the_study_solve_too(client, after_study):
    """A sweep finished after the study takes the rows over: their class A is the study solve's."""
    after_study.solver_state["fmea_sweep"] = {
        "status": "done",
        "rows": [],
        "finished_at": 200.0,
    }
    body = _get(client, "/api/results/fmea_modes").json()
    assert body["source"] == "live"
    assert BUILT in _names(body)


def test_the_assurance_check_reads_the_run_the_copt_shows(
    client, after_study, monkeypatch
):
    from harness import copt_calculations as C
    from services.adequacy import copt_endpoint as E

    seen = {}
    real = E.build_copt_payload

    def spy(n, cfg, **kw):
        seen["mw"] = float(n.generators.at[BUILT, "p_nom_opt"])
        seen["cfg"] = cfg
        return real(n, cfg, **kw)

    monkeypatch.setattr(E, "build_copt_payload", spy)
    with pytest.raises(ValueError, match="copt_grid_sampled"):
        C.source(
            after_study, "network"
        )  # the grid's own outages are behind the link (E7-02): refused, not dropped
    assert seen["mw"] == BUILT_MW
    assert seen["cfg"] is after_study.solver_state[study_solve.KEY]["cfg"]


def test_the_assurance_check_refuses_a_part_of_the_network(after_study):
    from harness import copt_calculations

    with pytest.raises(ValueError, match="network_scope_required"):
        copt_calculations.source(BUILT, None)


@pytest.mark.parametrize(
    "url, builder",
    [
        ("/api/results/copt", "services.adequacy.copt_endpoint.build_copt_payload"),
        (
            "/api/results/fmeca",
            "services.adequacy.fmea_sweep_runner.build_fmeca_payload",
        ),
    ],
)
def test_the_network_and_the_config_are_the_studys_own_pair(
    client, after_study, monkeypatch, url, builder
):
    """V2: the study's network is read with the study's config, never the live one."""
    import importlib

    held = after_study.solver_state[study_solve.KEY]
    held["cfg"] = _cfg(ens_cap_permyriad=10.0, voll=1234.0)
    mod, name = builder.rsplit(".", 1)
    module = importlib.import_module(mod)
    real, seen = getattr(module, name), []

    def spy(n, cfg, **kw):
        seen.append((n, cfg))
        return real(n, cfg, **kw)

    monkeypatch.setattr(module, name, spy)
    assert _get(client, url).json()["voll_eur_per_mwh"] == 1234.0
    ((n, cfg),) = seen
    assert n is held["network"] and cfg.ens_cap_permyriad == 10.0


def _install_solved_beside_the_study(ctx, install_network, n):
    """The study's records and solve, kept over an install (which clears them), beside the solved ``n``."""
    from services.pypsa_service import PyPSAService

    kept = {
        k: ctx.solver_state[k]
        for k in (study_solve.KEY, "eh_study", EH_REPORT_STORE_KEY)
    }
    install_network(n, name="P")
    ctx = PyPSAService.get_active_context()
    ctx.solver_state.update(kept)
    ctx.solver_state["eh_study"]["network_revision"] = dirty_state.revision(ctx)
    return ctx


def test_a_live_solve_wins_over_the_study(
    client, after_study, template, install_network
):
    """V7: the user's own LOPF is never hidden by the study."""
    _install_solved_beside_the_study(
        after_study, install_network, _solved(template, built=12.0)
    )
    for url in ("/api/results/copt", "/api/results/fmeca"):
        r = _get(client, url)
        assert study_solve.SOURCE_HEADER not in r.headers
        assert "left_out" not in r.json()


def test_a_live_solve_that_built_nothing_leaves_nothing_out(
    client, after_study, template, install_network
):
    """The user's own LOPF chose no genset after the edit: that is its answer, not a gap."""
    ctx = _install_solved_beside_the_study(
        after_study, install_network, _solved(template, built=0.0)
    )
    dirty_state.bump_revision(ctx)
    assert study_solve.withheld_state(ctx) == "out_of_date"
    assert study_solve.left_out(ctx) is None


def test_no_study_reads_the_live_network_with_nothing_added(client, after_study):
    for key in (study_solve.KEY, "eh_study", EH_REPORT_STORE_KEY):
        after_study.solver_state.pop(key, None)
    for url in ("/api/results/copt", "/api/results/fmeca", "/api/results/fmea_modes"):
        r = _get(client, url)
        assert study_solve.SOURCE_HEADER not in r.headers
        assert not {"left_out", "study_rows_missing"} & set(r.json())


# ── an out-of-date study (V1) ───────────────────────────────────────────────


@pytest.mark.parametrize(
    "url", ["/api/results/copt", "/api/results/fmeca", "/api/results/fmea_modes"]
)
def test_after_an_edit_the_units_left_out_are_named_with_their_size(
    client, after_study, url
):
    after_study.solver_state["fmea_sweep"] = {
        "status": "done",
        "rows": [],
        "finished_at": 200.0,
    }
    dirty_state.bump_revision()
    r = _get(client, url)
    assert study_solve.SOURCE_HEADER not in r.headers
    assert r.json()["left_out"] == {
        "state": "out_of_date",
        "units": [
            {
                "name": BUILT,
                "component": "generators",
                "study_size": BUILT_MW,
                "unit": "MW",
            }
        ],
        "text": "Left out: Genset new (36.5 MW). The last study sized it, but the network has changed "
        "since. Run the study again to include it.",
    }


def test_the_fmeca_workbook_says_what_is_left_out_above_its_rows(client, after_study):
    dirty_state.bump_revision()
    ws = load_workbook(io.BytesIO(_get(client, "/api/results/fmeca.xlsx").content))[
        "FMECA"
    ]
    assert "Left out: Genset new (36.5 MW)." in ws.cell(1, 1).value


def test_no_payload_stays_no_payload_beside_a_unit_left_out():
    """The route's 204: nothing to screen, so no line to carry."""
    pair = study_solve.Pair(None, None, "live", {"text": "Left out: x."})
    assert pair.disclosed(None) is None


def test_a_unit_is_named_as_the_frontend_names_it():
    import json
    from pathlib import Path

    table = Path(__file__).parent / "fixtures" / "asset_label_cases.json"
    for case in json.loads(table.read_text()):
        assert study_solve.asset_label(case["input"]) == case["expected"]


def test_several_units_and_an_unknown_state_read_in_words():
    two = [
        {"name": "a", "study_size": 36.6667, "unit": "MW"},
        {"name": "b", "study_size": 10.0, "unit": "MVA"},
    ]
    assert study_solve.left_out_text("out_of_date", two) == (
        "Left out: A (36.67 MW) and B (10 MVA). The last study sized them, but the network has changed "
        "since. Run the study again to include them."
    )
    many = [{"name": f"u{i}", "study_size": 1.0, "unit": "MW"} for i in range(7)]
    assert "U4 (1 MW), U5 (1 MW) and U6 (1 MW). " in study_solve.left_out_text(
        "out_of_date", many
    )
    assert "U4 (1 MW) and 2 more. " in study_solve.left_out_text(
        "out_of_date", many, shown=5
    )
    assert (
        "it could not be checked whether the network has changed since"
        in study_solve.left_out_text("unknown", two[:1])
    )


@pytest.mark.parametrize("count, short", [(5, False), (7, True)])
def test_with_more_than_five_units_a_short_sentence_joins_the_full_one(
    after_study, count, short
):
    held = after_study.solver_state[study_solve.KEY]["network"]
    for i in range(count - 1):  # genset_new is the first
        for n, mw in ((after_study.network, 0.0), (held, 2.0)):
            n.add(
                "Generator",
                f"extra_{i}",
                bus=n.generators.at[BUILT, "bus"],
                p_nom_extendable=True,
            )
            n.generators.loc[f"extra_{i}", "p_nom_opt"] = mw
    dirty_state.bump_revision()
    out = study_solve.left_out(after_study)
    assert len(out["units"]) == count and all(
        study_solve._label(u["name"]) in out["text"] for u in out["units"]
    )
    assert ("short_text" in out) is short
    if short:
        assert (
            "Extra 3 (2 MW) and 2 more. " in out["short_text"]
            and "Extra 4" not in out["short_text"]
        )


def test_a_unit_no_longer_in_the_network_is_not_called_left_out(client, after_study):
    after_study.network.remove("Generator", BUILT)
    dirty_state.bump_revision()
    assert "left_out" not in _get(client, "/api/results/copt").json()


# ── one consistent read (V3) ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "key", [study_solve.KEY, "eh_study", EH_REPORT_STORE_KEY, "fmea_sweep"]
)
@pytest.mark.parametrize(
    "url, builder",
    [
        ("/api/results/copt", "services.adequacy.copt_endpoint.build_copt_payload"),
        (
            "/api/results/fmeca",
            "services.adequacy.fmea_sweep_runner.build_fmeca_payload",
        ),
        (
            "/api/results/fmea_modes",
            "services.adequacy.copt_endpoint.build_fmea_modes_payload",
        ),
    ],
)
def test_a_study_replaced_during_the_read_is_never_mixed(
    client, after_study, monkeypatch, url, builder, key
):
    """The state is swapped between the read and its check, each time: refused by name."""
    import importlib

    mod, name = builder.rsplit(".", 1)
    module = importlib.import_module(mod)
    real, calls = getattr(module, name), []

    def swapping(*a, **kw):
        out = real(*a, **kw)
        calls.append(1)
        old = after_study.solver_state.get(key)
        after_study.solver_state[key] = (
            {"status": "done", "rows": [], "finished_at": 1.0}
            if key == "fmea_sweep"
            else old.model_copy()
            if hasattr(old, "model_copy")
            else dict(old)
        )
        return out

    monkeypatch.setattr(module, name, swapping)
    r = client.get(url)
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (409, "network_busy")
    assert len(calls) == 2


def test_an_edit_during_the_read_answers_the_live_path_whole(
    client, after_study, monkeypatch
):
    from services.adequacy import copt_endpoint as E

    real, seen = E.build_copt_payload, []

    def editing(n, cfg, **kw):
        out = real(n, cfg, **kw)
        if not seen:
            dirty_state.bump_revision()
        seen.append(n)
        return out

    monkeypatch.setattr(E, "build_copt_payload", editing)
    r = _get(client, "/api/results/copt")
    assert seen[-1] is after_study.network and len(seen) == 2
    assert study_solve.SOURCE_HEADER not in r.headers
    assert (
        BUILT not in _names(r.json())
        and r.json()["left_out"]["units"][0]["name"] == BUILT
    )


def test_a_live_read_that_fails_keeps_its_own_error(after_study):
    """Only a study read is taken again: a refusal on the live network is the answer, edit or not."""
    after_study.solver_state.pop("eh_study")
    calls = []

    def refusing(pair):
        calls.append(pair.source)
        dirty_state.bump_revision(after_study)
        raise ValueError("no fleet")

    with pytest.raises(ValueError, match="no fleet"):
        study_solve.read_pair(after_study, refusing)
    assert calls == ["live"]


def test_a_study_read_that_fails_is_taken_again_only_when_the_study_moved(after_study):
    calls = []

    def refusing(pair, edit):
        calls.append(pair.source)
        if pair.source == "study":
            if edit:
                dirty_state.bump_revision(after_study)
            raise ValueError("no fleet")
        return pair.source

    with pytest.raises(ValueError, match="no fleet"):
        study_solve.read_pair(after_study, lambda pair: refusing(pair, edit=False))
    assert calls == ["study"]
    answer = study_solve.read_pair(after_study, lambda pair: refusing(pair, edit=True))
    assert answer == "live" and calls == ["study", "study", "live"]


# ── a study whose solve is not in memory, as after reopening the project ────


def test_a_study_whose_solve_is_not_loaded_says_units_may_be_missing(
    client, after_study
):
    after_study.solver_state.pop(study_solve.KEY)
    after_study.solver_state.pop(EH_REPORT_STORE_KEY)  # so /fmea_modes serves live rows
    line = {"state": "not_loaded", "units": [], "text": study_solve.NOT_LOADED}
    for url in ("copt", "fmeca", "fmea_modes"):
        assert _get(client, f"/api/results/{url}").json()["left_out"] == line, url
    dirty_state.bump_revision(after_study)  # an edit does not make the units known
    assert study_solve.left_out(after_study) == line


@pytest.mark.parametrize(
    "why", ["no solve kept", "own solve", "running", "none to size", "all sized"]
)
def test_nothing_is_said_when_no_unit_can_be_missing(after_study, template, why):
    after_study.solver_state.pop(study_solve.KEY)
    record = after_study.solver_state["eh_study"]
    if why == "no solve kept":
        record["solve_file"] = "no_solve"
    elif why == "own solve":
        after_study.network = _solved(template, built=0.0)
    elif why == "running":
        record["status"] = "running"
    elif why == "none to size":
        for table, nom, _unit in study_solve._SIZED:
            getattr(after_study.network, table)[f"{nom}_extendable"] = False
    else:
        for table, nom, _unit in study_solve._SIZED:
            live = getattr(after_study.network, table)
            live.loc[live[f"{nom}_extendable"], [nom, f"{nom}_opt"]] = 5.0
        assert after_study.network.generators.p_nom_extendable.any()
    assert study_solve.left_out(after_study) is None


def test_a_study_restarted_during_the_read_is_not_served(
    client, after_study, monkeypatch
):
    """The record's own status counts too, when it changes in place."""
    from services.adequacy import copt_endpoint as E

    real = E.build_copt_payload

    def restarting(*a, **kw):
        out = real(*a, **kw)
        after_study.solver_state["eh_study"]["status"] = "running"
        return out

    monkeypatch.setattr(E, "build_copt_payload", restarting)
    r = _get(client, "/api/results/copt")
    assert study_solve.SOURCE_HEADER not in r.headers and BUILT not in _names(r.json())


def test_a_sweep_that_finishes_in_place_during_the_read_is_read_whole(
    client, after_study, monkeypatch
):
    """The sweep's worker writes its rows into the record it started with."""
    from services.adequacy import copt_endpoint as E

    after_study.solver_state.pop(EH_REPORT_STORE_KEY)
    sweep = {"status": "running", "rows": [], "finished_at": None}
    after_study.solver_state["fmea_sweep"] = sweep
    real, calls = E.build_fmea_modes_payload, []

    def finishing(*a, **kw):
        out = real(*a, **kw)
        calls.append(1)
        sweep.update(
            status="done",
            finished_at=200.0,
            rows=[
                {
                    "failure_mode": _mode(
                        "link:swept:forced_outage", "swept", "B", "Link", 9.0e6
                    ),
                    "delta_eue_mwh": 0.1,
                }
            ],
        )
        return out

    monkeypatch.setattr(E, "build_fmea_modes_payload", finishing)
    body = _get(client, "/api/results/fmea_modes").json()
    assert (
        len(calls) == 2 and "swept" in _names(body) and "study_rows_missing" not in body
    )


def test_solver_noise_is_not_a_size_and_large_sizes_print_in_full(after_study):
    after_study.solver_state[study_solve.KEY]["network"].generators.loc[
        BUILT, "p_nom_opt"
    ] = 1e-6
    dirty_state.bump_revision()
    assert study_solve.left_out(after_study) is None
    big = [{"name": "a", "study_size": 12345.678, "unit": "MW"}]
    assert "A (12,345.68 MW)" in study_solve.left_out_text("out_of_date", big)


def test_the_report_chapters_name_the_solve_and_what_is_left_out(client, after_study):
    """The three RAM chapters read the FMECA's payload: its disclosure goes with it."""
    from services.reports import chapters as C

    def said(kind):
        src = {
            "state": "current",
            "figures": _get(client, "/api/results/fmeca").json(),
            "network_revision": 1,
            "digests": {},
        }
        return "\n".join(C.study_ram_disclosures(C.study_ram_payload(kind, src)))

    kinds = (C.STUDY_RAM_RBD, C.STUDY_RAM_FMECA, C.STUDY_RAM_SPOFS)
    for kind in kinds:
        assert "Read from the solve of the project's last reliability study" in said(
            kind
        )
        assert "Left out" not in said(kind)
    dirty_state.bump_revision(after_study)
    for kind in kinds:
        assert "Read live from the project's open network" in said(kind)
        assert "Left out: Genset new (36.5 MW)." in said(kind)


def test_a_live_read_is_taken_once_whatever_is_edited_meanwhile(after_study):
    after_study.solver_state.pop("eh_study")
    calls = []

    def editing(pair):
        dirty_state.bump_revision(after_study)
        calls.append(pair.source)
        return "read"

    assert study_solve.read_pair(after_study, editing) == "read"
    assert calls == ["live"]


def test_a_unit_added_after_the_study_is_not_called_left_out(after_study):
    after_study.network.add(
        "Generator",
        "genset_later",
        bus=after_study.network.generators.at[BUILT, "bus"],
        p_nom_extendable=True,
    )
    dirty_state.bump_revision(after_study)
    units = study_solve.left_out(after_study)["units"]
    assert [u["name"] for u in units] == [BUILT]


def test_the_studys_own_rows_name_what_it_built_and_carry_no_line(client, after_study):
    dirty_state.bump_revision(after_study)
    tab = _get(client, "/api/results/fmea_modes").json()
    assert tab["source"] == "eh_study" and BUILT in _names(tab)
    assert "left_out" not in tab


def test_no_failure_mode_from_any_source_is_a_204(client, after_study, monkeypatch):
    from services.adequacy import copt_endpoint as E

    dirty_state.bump_revision(after_study)
    monkeypatch.setattr(E, "build_fmea_modes_payload", lambda *a, **kw: None)
    assert client.get("/api/results/fmea_modes").status_code == 204


def test_the_solves_side_results_travel_with_its_records(after_study):
    after_study.solver_state[study_solve.KEY]["state"] = {"last_lost_load": "its own"}
    state = study_solve.fallback(after_study)["state"]
    assert (
        state["last_lost_load"] == "its own" and state["eh_study"]["status"] == "done"
    )


# ── finding 08 ──────────────────────────────────────────────────────────────


def test_the_workbook_lists_the_failure_modes_the_tab_lists(client, after_study):
    tab = _get(client, "/api/results/fmea_modes").json()["per_mode"]
    rows, _text = _workbook_fmea(client)
    _same_rows(rows, tab)
    assert rows[0]["mode_id"] == TOP
    fmeca_rows, _text = _workbook_fmea(client, "FMECA")
    assert BUILT in {r["Element"] for r in fmeca_rows}


@pytest.mark.parametrize("missing", ["report", "section"])
def test_a_study_without_its_failure_modes_says_so(client, after_study, missing):
    """V4: a fresh class A screening never stands in for the study's rows in silence."""
    if missing == "report":
        after_study.solver_state.pop(EH_REPORT_STORE_KEY)
    else:
        store_eh_report(after_study.solver_state, _report(None))
    body = _get(client, "/api/results/fmea_modes").json()
    assert body["source"] == "live"
    assert body["study_rows_missing"] == study_solve.ROWS_MISSING
    _rows, text = _workbook_fmea(client)
    assert study_solve.ROWS_MISSING in text


@pytest.mark.parametrize(
    "status, rows, said",
    [
        ("done", 0, False),
        ("aborted", 1, False),
        ("aborted", 0, True),
        ("running", 0, True),
        ("running", 1, True),
    ],
)
def test_a_finished_sweep_lists_the_link_outages_itself(
    client, after_study, status, rows, said
):
    after_study.solver_state.pop(EH_REPORT_STORE_KEY)
    after_study.solver_state["fmea_sweep"] = {
        "status": status,
        "finished_at": 200.0,
        "rows": rows
        * [
            {
                "failure_mode": _mode(
                    "link:swept:forced_outage", "swept", "B", "Link", 9.0e6
                ),
                "delta_eue_mwh": 0.1,
            }
        ],
    }
    assert (
        "study_rows_missing" in _get(client, "/api/results/fmea_modes").json()
    ) is said


def test_a_study_with_its_failure_modes_has_nothing_to_disclose(after_study):
    from services.adequacy.copt_endpoint import study_rows_missing

    assert study_rows_missing(study_solve.fallback(after_study)["state"]) is None


def test_without_the_study_record_no_study_figure_is_served(client, after_study):
    after_study.solver_state.pop("eh_study")
    assert BUILT not in _names(_get(client, "/api/results/copt").json())
    assert client.get("/api/results/workbook.xlsx?all=true").status_code == 409


def test_a_later_sweep_is_read_by_the_workbook_as_by_the_tab(client, after_study):
    after_study.solver_state["fmea_sweep"] = {
        "status": "done",
        "finished_at": 200.0,
        "network_revision": dirty_state.revision(),
        "rows": [
            {
                "failure_mode": _mode(
                    "link:swept:forced_outage", "swept", "B", "Link", 9.0e6
                ),
                "delta_eue_mwh": 0.1,
            }
        ],
    }
    tab = _get(client, "/api/results/fmea_modes").json()
    assert tab["source"] == "live" and "study_rows_missing" not in tab
    rows, _text = _workbook_fmea(client)
    _same_rows(rows, tab["per_mode"])
    assert "link:swept:forced_outage" in [r["mode_id"] for r in rows]


# ── the RAM inputs (V6) ─────────────────────────────────────────────────────


def test_groups_the_live_diagram_admits_the_studys_admits_too(template):
    """The groups and windows are checked on the live network; the study's diagram holds every
    component the live one does, so a saved group is never refused by the study's FMECA."""
    from services.adequacy import rbd

    names = [
        {c.name for c in rbd.components(rbd.template_rbd(n).root)}
        for n in (template, _solved(template))
    ]
    assert names[0] < names[1] and BUILT in names[1] - names[0]


def test_a_group_naming_a_unit_only_the_study_built_is_refused_by_name(
    client, after_study, tmp_projects_dir, monkeypatch
):
    """V6: saving a group makes the study out of date, so one naming a unit only the study built would
    leave the FMECA unable to place it. It is refused, naming the group and the unit."""
    monkeypatch.setattr(after_study, "storage_dir", tmp_projects_dir / "P")
    version = _get(client, "/api/results/fmeca/common_cause").json()["version"]
    r = client.put(
        "/api/results/fmeca/common_cause",
        json={
            "expected_version": version,
            "groups": [
                {
                    "name": "Shared gas",
                    "kind": "gas_supply",
                    "members": ["genset_1", BUILT],
                    "beta": 0.1,
                }
            ],
        },
    )
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["error_kind"] == "cc_member_refused"
    assert detail["message"].startswith(
        "Members: “genset_new” in group “Shared gas” "
    ), detail


def test_a_window_for_a_unit_only_the_study_built_is_refused_by_name(
    client, after_study, tmp_projects_dir, monkeypatch
):
    """V6: a maintenance window is checked as a group is, and the refusal names the unit."""
    monkeypatch.setattr(after_study, "storage_dir", tmp_projects_dir / "P")
    version = _get(client, "/api/results/fmeca/maintenance").json()["version"]
    r = client.put(
        "/api/results/fmeca/maintenance",
        json={
            "expected_version": version,
            "windows": [{"component": BUILT, "start_h": 0, "end_h": 24}],
        },
    )
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["error_kind"] == "mw_component_refused"
    assert detail["message"].startswith(
        "Component: “genset_new” is not credited in the model (no capacity "
    )
    assert detail["message"].endswith("), so it cannot have a maintenance window."), (
        detail
    )


def test_a_window_for_a_deleted_unit_keeps_its_refusal(
    client, after_study, tmp_projects_dir, monkeypatch
):
    monkeypatch.setattr(after_study, "storage_dir", tmp_projects_dir / "P")
    version = _get(client, "/api/results/fmeca/maintenance").json()["version"]
    r = client.put(
        "/api/results/fmeca/maintenance",
        json={
            "expected_version": version,
            "windows": [{"component": "gone", "start_h": 0, "end_h": 24}],
        },
    )
    assert (r.status_code, r.json()["detail"]) == (
        422,
        {
            "error_kind": "mw_component_not_in_diagram",
            "message": "Component: “gone” is no longer in the network; its maintenance windows cannot be read.",
        },
    )


# ── the contingency sweep (GK A on dc-expert 02) ────────────────────────────


@pytest.fixture
def swept(client, after_study, monkeypatch):
    """Starts a contingency sweep through its route, waits for it, and answers what its engine was
    handed. The engine is a stand-in with one measured link outage."""
    from services.adequacy import sweep as S

    seen = {}

    def engine(network, lock, cfg, **kw):
        seen.update(network=network, cfg=cfg)
        row = {
            "id": "link:swept:forced_outage",
            "status": "ok",
            "failure_mode": _mode(
                "link:swept:forced_outage", "swept", "B", "Link", 9.0e6
            ),
            "delta_eue_mwh": 0.1,
        }
        return [row], {"base_restored": None, "base_restore_status": None}

    monkeypatch.setattr(S, "run_class_b_sweep", engine)

    def run():
        r = client.post("/api/results/fmea_sweep")
        assert r.status_code == 200, r.text
        record = after_study.solver_state["fmea_sweep"]
        record["thread"].join(timeout=60)
        assert record["status"] == "done", record["error"]
        return seen

    return run


def test_a_sweep_after_a_study_measures_the_studys_solve(client, after_study, swept):
    held = after_study.solver_state[study_solve.KEY]
    held["cfg"] = _cfg(voll=7777.0)
    seen = swept()
    assert seen["network"].generators.at[BUILT, "p_nom_opt"] == BUILT_MW
    assert seen["cfg"] is held["cfg"]
    # A copy: the held solve stays as the study left it.
    assert seen["network"] is not held["network"]
    tab = _get(client, "/api/results/fmea_modes").json()
    assert {"swept", BUILT} <= _names(tab) and "sweep_set_aside" not in tab


def test_a_sweep_after_an_edit_measures_the_live_network(client, after_study, swept):
    dirty_state.bump_revision(after_study)
    seen = swept()
    assert not seen["network"].generators.at[BUILT, "p_nom_opt"]
    assert seen["cfg"] is after_study.solver_state["solver_config"]
    tab = _get(client, "/api/results/fmea_modes").json()
    # Every row stands on the live network, and the unit it leaves out is named.
    assert "swept" in _names(tab) and BUILT not in _names(tab)
    assert [u["name"] for u in tab["left_out"]["units"]] == [BUILT]


@pytest.mark.parametrize("report", [True, False])
def test_the_rows_of_two_solves_are_never_ranked_together(
    client, after_study, swept, template, report
):
    """A sweep of the study's solve, then the user's own solve: the sweep's rows are set aside."""
    if not report:
        after_study.solver_state.pop(EH_REPORT_STORE_KEY)
    swept()
    record = after_study.solver_state["fmea_sweep"]
    after_study.network = _solved(template)
    tab = _get(client, "/api/results/fmea_modes").json()
    assert "swept" not in _names(tab)
    assert tab["sweep_set_aside"] == study_solve.SWEEP_SET_ASIDE
    assert _get(client, "/api/results/fmeca").json()["sweep_reference"] == "other_solve"
    # A record from before the stamp is read as it was.
    record.pop("solve_source")
    assert "swept" in _names(_get(client, "/api/results/fmea_modes").json())


def test_another_studys_sweep_does_not_stand_in_for_this_ones_rows(
    client, after_study, template, swept
):
    swept()
    after_study.solver_state.pop(EH_REPORT_STORE_KEY)
    after_study.solver_state["eh_study"] = {
        **after_study.solver_state["eh_study"],
        "started_at": 91.0,
    }
    # The new study keeps its own solve: one kept by run 90 is not read as run 91's (batch 1222).
    study_solve.keep(after_study.solver_state, _solved(template), _cfg())
    tab = _get(client, "/api/results/fmea_modes").json()
    assert "swept" not in _names(tab)
    assert tab["study_rows_missing"] == study_solve.ROWS_MISSING
    assert tab["sweep_set_aside"] == study_solve.SWEEP_SET_ASIDE
    rows, text = _workbook_fmea(client)
    _same_rows(rows, tab["per_mode"])
    assert study_solve.SWEEP_SET_ASIDE in text


def test_a_running_sweep_of_another_solve_still_shows_as_running(client, after_study):
    """The tab polls and offers its stop button on ``sweep_status``; a running sweep has no rows yet."""
    after_study.solver_state["fmea_sweep"] = {
        "status": "running",
        "rows": [],
        "solve_source": "live",
    }
    tab = _get(client, "/api/results/fmea_modes").json()
    assert tab["sweep_status"] == "running" and "sweep_set_aside" not in tab


# ── the stock template, solved ──────────────────────────────────────────────


@pytest.mark.live_solve
def test_a_real_study_reads_one_solve_everywhere(
    client, tmp_path, monkeypatch, tmp_projects_dir
):
    from tests.test_energy_hub_templates_e2e import _poll, _project_from_template

    name = _project_from_template(client, tmp_path, monkeypatch, "eh_datacenter")
    meta = _get(client, f"/api/projects/{name}/eh_template").json()
    body = {
        "archetype": meta["recommended_archetype"],
        "budget_solves": 60,
        "stages": ["apply_pack", "ens_solve", "frontier", "fmea_top", "assemble"],
    }
    if meta["pack_overrides"]:
        body["pack_overrides"] = meta["pack_overrides"]
    r = client.post("/api/results/eh_study", json=body)
    assert r.status_code == 200, r.text
    study = _poll(client, "/api/results/eh_study")
    assert study["status"] == "done", study.get("error")

    assert BUILT in _names(_get(client, "/api/results/fmeca").json(), "rows")
    assert BUILT in _names(_get(client, "/api/results/copt").json())
    tab = _get(client, "/api/results/fmea_modes").json()["per_mode"]
    rows, _text = _workbook_fmea(client)
    _same_rows(rows, tab)
    assert rows[0]["mode_id"] == TOP

    # A Monte Carlo run after the study samples the unit the study built, at the size it is offered at.
    offered = _get(client, "/api/results/mc/elcc_candidates").json()["assets"]
    size = {a["name"]: a["nameplate_mw"] for a in offered}[BUILT]
    asset = {"kind": "generator", "name": BUILT}
    r = client.post("/api/results/mc", json={"draws": 8, "elcc_assets": [asset]})
    assert r.status_code == 200, r.text
    mc = _poll(client, "/api/results/mc")
    assert mc["status"] == "done", mc.get("error")
    assert mc["result"]["elcc"][0]["nameplate_mw"] == size > 0
    assert mc["edited_since_study"] is False and "solve_note" not in mc

    # A sweep after the study measures the study's solve, so it finds what the study found.
    r = client.post("/api/results/fmea_sweep")
    assert r.status_code == 200, r.text
    sweep = _poll(client, "/api/results/fmea_sweep")
    assert sweep["status"] == "done", sweep.get("error")
    mine = {x["id"]: x["delta_eue_mwh"] for x in sweep["rows"]}
    theirs = {
        m["mode_id"]: m["delta_eue_mwh"] for m in tab if m["failure_class"] == "B"
    }
    assert theirs and mine == pytest.approx(theirs)

    # Reopened from disk: the study's record is back, its solve is not (template-e2e 71). The figures
    # are the live network's, without the genset, and say that units may be missing.
    from tests.test_activate import _evict_from_registry, _save_project

    _save_project(client, name)
    _evict_from_registry(name)
    r = client.post(f"/api/projects/{name}/activate")
    assert r.status_code == 200, r.text
    assert _get(client, "/api/results/eh_study").json()["status"] == "done"
    for url, key in (("copt", "per_mode"), ("fmeca", "rows")):
        body = _get(client, f"/api/results/{url}").json()
        assert BUILT not in _names(body, key)
        assert body["left_out"]["text"] == study_solve.NOT_LOADED
