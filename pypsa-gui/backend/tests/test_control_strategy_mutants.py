"""Control proposals, preview and writes from direct inputs, without a campus run."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pypsa
import pytest
import yaml
from fastapi import HTTPException

from gridspine.drivers import campus_study
from gridspine.static.strength_outages import FULL_N1, PRESCREEN_N1
from services import campus_electrical_service as ce
from services import campus_island_tuning as cit
from services import control_strategy as cst
from services import control_strategy_loss as csl
from services import project_registry
from services import solve_queue

PROFILE = "eu_rfg_dcc_ce"
Q_POINTS = [[0.93, 0.33], [0.97, 0.0], [1.03, 0.0], [1.07, -0.33]]
TEMPLATE = Path(__file__).resolve().parents[1] / "project_templates" / "eh_microgrid"
NO_GRID = (
    "Does not apply: this project has no connection to the grid, so there is no "
    "grid strength to base this control on."
)


def tagged(value, source="assumed"):
    return {"value": value, "source": source}


def ratings(**fields):
    return {name: tagged(value) for name, value in fields.items()}


def dump(path, data):
    path.write_text(json.dumps(data))


def requirements():
    limits = ratings(rocof_hz_per_s=1, f_min_hz=47.5, f_max_hz=51.5, qss_band_hz=1)
    times = ratings(bridge_s=1, sustained_h=1, rocof_window_ms=500)
    return {
        **times,
        **ratings(gfm_margin=0, genset_redundancy_n=0),
        "scenarios": ["seamless"],
        "frequency_limits": {"transition": limits, "steady_island": limits},
    }


def network(path, connection, converters):
    net = pypsa.Network()
    net.add("Bus", "site", v_nom=20)
    if connection != "none":
        net.add("Bus", "grid", v_nom=20)
        net.buses["eh_poc"] = [connection == "multiple", connection != "unmarked"]
        net.add(
            "Link",
            "grid_import",
            bus0="grid",
            bus1="site",
            p_nom=30,
            p_max_pu=0 if connection in ("open", "multiple") else 1,
        )
        net.links["eh_role"] = ["grid_import"]
    if converters:
        net.add("StorageUnit", "bess_new", bus="site", p_nom=10, carrier="battery")
        net.add("Generator", "solar", bus="site", p_nom=10, carrier="solar")
    net.add("Load", "demand", bus="site", p_set=12)
    net.export_to_netcdf(str(path))


def write_strength(run, rows):
    descriptors = ["stage", "bus", "sk_worst_mva", "q_c_mvar"]
    optional = ["sk_intact_mva", "islanding_outages", "outage_method"]
    with (run / ce.cs.STRENGTH_CSV).open("w", newline="") as result:
        writer = csv.DictWriter(result, fieldnames=descriptors + optional)
        writer.writeheader()
        writer.writerows(rows)


def study_row(bus, sk, q=0, **extra):
    return {"stage": 2030, "bus": bus, "sk_worst_mva": sk, "q_c_mvar": q, **extra}


class ProjectFiles:
    def __init__(self, path, netcdf_bytes):
        self.project = SimpleNamespace(
            storage_path=str(path),
            name="Strategy fixture",
            org_id="tests",
            id=path.name,
        )
        self.net = path / "network.nc"
        self.side = path / "island_config.json"
        self.solver = path / "solver_config.json"
        self.campus_dir = ce.campus_dir(self.project)
        self.campus = self.campus_dir / ce.CAMPUS_FILE
        self.run = self.campus_dir / "run"
        self.run.mkdir()
        self.manifest = self.run / ce.cs.CAMPUS_MANIFEST
        self.profile = self.run / ce.PROFILE_USED_FILE
        self.net.write_bytes(netcdf_bytes)

    def pin_run(self):
        dump(
            self.manifest,
            {
                "campus_sha256": hashlib.sha256(self.campus.read_bytes()).hexdigest(),
                "network_sha256": hashlib.sha256(self.net.read_bytes()).hexdigest(),
                "branch_years": True,
            },
        )
        run_side = self.run / self.side.name
        if self.side.is_file():
            run_side.write_bytes(self.side.read_bytes())
        else:
            run_side.unlink(missing_ok=True)
        fingerprint = ce.profile_fingerprint(self.project, PROFILE)
        dump(self.profile, {"profile": PROFILE, "sha256": fingerprint})

    def contents(self):
        return self.campus.read_bytes(), self.side.read_bytes()

    def put_unit(self, uid, block):
        campus = yaml.safe_load(self.campus.read_text())
        unit = campus["campus"]["units"][uid]
        unit["island"] = block
        self.campus.write_text(yaml.safe_dump(campus, sort_keys=False))
        side = json.loads(self.side.read_text())
        side["units"][unit["pypsa_name"]] = {"kind": unit["kind"], **block}
        dump(self.side, side)
        self.pin_run()


@pytest.fixture(autouse=True)
def no_prepared_rerun(monkeypatch):
    # Use the driver's supported fallback without preparing another campus.
    def unavailable(run, units, buses):
        raise campus_study.RerunUnavailable("direct-input strength screen")

    monkeypatch.setattr(campus_study, "strength_rerun_campus", unavailable)


@pytest.fixture(scope="module")
def network_inputs(tmp_path_factory):
    return tmp_path_factory.mktemp("strategy-networks")


@pytest.fixture
def project_files(tmp_path, network_inputs):
    def make(*, connection="closed", converters=True, template=False):
        nc = network_inputs / f"{connection}-{converters}.nc"
        if not nc.is_file():
            network(nc, connection, converters)
        files = ProjectFiles(tmp_path, nc.read_bytes())
        load = dict(kind="load", bus="site", pypsa_name="demand")
        units = {"load": {**load, **ratings(p_mw=12, pf=0.98)}}
        side = (
            json.loads((TEMPLATE / "island_config.json").read_text())
            if template
            else {"units": {}, "requirements": requirements()}
        )
        if converters:
            common = ratings(p_mw=10, s_mva=10, k_sc=1.2, rx_sc=0.1)
            if not template:
                side["units"]["bess_new"] = {
                    "kind": "bess",
                    "control": "gfl_qu",
                    "pf_rated": tagged(0.97, "user"),
                    "qu_points": tagged([[0.9, 0.3], [1.0, 0.0], [1.1, -0.3]]),
                }
            island = {k: v for k, v in side["units"]["bess_new"].items() if k != "kind"}
            bess = dict(
                kind="bess", bus="site", pypsa_name="bess_new", e_mwh=tagged(20)
            )
            units["battery"] = {**bess, **common, "island": island}
            units["pv"] = dict(kind="pv", bus="site", pypsa_name="solar", **common)
        pcc = dict(
            bus="grid" if connection != "none" else "site",
            vn_kv=20,
            **ratings(vm_pu=1, sk_min_mva=150, sk_max_mva=200, rx_min=0.1, rx_max=0.1),
        )
        buses = {"site": {"vn_kv": 20}} if pcc["bus"] == "grid" else {}
        line = ratings(length_km=1, r_ohm_per_km=0.2, x_ohm_per_km=0.1)
        cable = dict(
            from_bus="grid",
            to_bus="site",
            **line,
            **ratings(c_nf_per_km=200, max_i_ka=0.3),
        )
        cables = {"tie": cable} if buses else {}
        campus = dict(f_hz=50, pcc=pcc, buses=buses, cables=cables, units=units)
        files.campus.write_text(yaml.safe_dump({"campus": campus}, sort_keys=False))
        dump(files.side, side)
        dump(files.solver, {"island_constraints": True})
        return files

    return make


@pytest.fixture
def ready(project_files):
    files = project_files()
    write_strength(files.run, [study_row("site", 50)])
    files.pin_run()
    return files


@pytest.mark.parametrize(
    ("connection", "cause"),
    [
        ("none", "no_connection"),
        ("unmarked", "unmarked_connection"),
        ("open", "open_connection"),
        ("closed", None),
        ("multiple", None),
    ],
)
def test_proposal_without_a_run_grid_connection(project_files, connection, cause):
    files = project_files(connection=connection)
    proposal = cst.proposal(files.project)
    assert proposal["state"] == "not_run"
    assert (proposal["cause"], proposal["rows"]) == (cause, [])
    if connection == "none":
        assert proposal == {
            "state": "not_run",
            "reason": NO_GRID,
            "cause": "no_connection",
            "label": "screening; confirm in EMT/RMS",
            "rows": [],
            "poc": None,
            "escr_eff": {},
            "reachable": None,
            "ledger": [],
            "missing": [],
            "k_gfm_assumed": [],
            "cut_off": [],
            "loss": None,
            "applied": None,
            "basis": None,
        }


def test_proposal_without_converters_plan_refuses(project_files):
    files = project_files(converters=False)
    files.pin_run()
    dump(files.run / ce.STRENGTH_ERROR, {"error": "No converters"})
    proposal = cst.proposal(files.project)
    assert proposal["state"] == "not_evaluated"
    assert (proposal["cause"], proposal["rows"]) == ("no_converter", [])
    reason = "Nothing to propose: the campus file has no converter."
    assert proposal["reason"] == reason
    before = files.contents()
    with pytest.raises(HTTPException) as exc:
        cst.apply(files.project)
    assert (exc.value.status_code, exc.value.detail) == (422, reason)
    assert files.contents() == before


@pytest.mark.parametrize(
    ("changed", "state"),
    [
        ("manifest missing", "unknown"),
        ("manifest not a map", "unknown"),
        ("profile missing", "stale"),
        ("profile fingerprint", "stale"),
        ("campus YAML", "stale"),
    ],
)
def test_proposal_refuses_stale_or_unknown_inputs(ready, changed, state):
    match changed:
        case "manifest missing":
            ready.manifest.unlink()
        case "manifest not a map":
            dump(ready.manifest, [])
        case "profile missing":
            ready.profile.unlink()
        case "profile fingerprint":
            dump(ready.profile, {"profile": PROFILE, "sha256": "old"})
        case "campus YAML":
            ready.campus.write_text(
                ready.campus.read_text().replace("value: 150", "value: 151")
            )
    before = ready.contents()
    proposal = cst.proposal(ready.project)
    assert (proposal["state"], proposal["rows"]) == (state, [])
    with pytest.raises(HTTPException) as exc:
        cst.apply(ready.project)
    assert (exc.value.status_code, exc.value.detail) == (409, proposal["reason"])
    assert ready.contents() == before


@pytest.mark.parametrize("strength", [0, -1, float("inf"), ""])
def test_strength_bad_poc_row_is_never_replaced_by_campus_rating(ready, strength):
    write_strength(ready.run, [study_row("site", 50), study_row("grid", strength)])
    result = cst.proposal(ready.project)
    assert (result["state"], result["rows"], result["missing"]) == (
        "incomplete",
        [],
        ["grid"],
    )
    with pytest.raises(HTTPException) as exc:
        cst.apply(ready.project)
    assert exc.value.status_code == 422


def test_proposal_displays_bus_component_and_poc_fallback(ready):
    ready.side.write_text("{")
    ready.pin_run()
    result = cst.proposal(ready.project)
    assert (result["state"], result["reason"], result["cause"]) == ("ready", "", None)
    assert result["loss"] is None
    assert any("automatically for BESS only" in line for line in result["ledger"])
    assert any("battery: k_gfm_min assumed 1 pu" in line for line in result["ledger"])
    assert [
        (row["unit"], row["pypsa_name"], row["component"], row["mode"])
        for row in result["rows"]
    ] == [
        ("battery", "bess_new", "StorageUnit", "gfm_droop"),
        ("pv", "solar", "Generator", "gfl_qu"),
    ]
    assert result["k_gfm_assumed"] == ["battery"]
    manifest = json.loads(ready.manifest.read_text())
    del manifest["branch_years"]
    assert result["basis"] == {**manifest, "rerun": "same_bus_only"}
    assert any(
        "campus file's grid S_k''min (150 MVA)" in line for line in result["ledger"]
    )


@pytest.mark.parametrize("worst", [50, 75])
def test_strength_uses_lowest_stage_worst_and_highest_reactive_load(ready, worst):
    write_strength(
        ready.run,
        [
            study_row(
                "site",
                "",
                3,
                sk_intact_mva=75,
                islanding_outages='["tie-b","tie-a"]',
                outage_method=f"{FULL_N1}; rows",
            ),
            study_row(
                "site",
                worst,
                6,
                stage=2040,
                sk_intact_mva=100,
                islanding_outages='["tie-a"]',
                outage_method=FULL_N1,
            ),
            study_row("grid", 150, ""),
        ],
    )
    strengths, missing, no_row, lines, cuts = cst._strength(
        ready.run, {"site", "grid", "absent"}
    )
    assert (missing, no_row) == (["absent"], {"absent"})
    assert (strengths["site"].sk_mva, strengths["site"].q_c_mvar) == (worst, 6)
    assert strengths["grid"].q_c_mvar is None
    assert cuts == [{"bus": "site", "outages": ["tie-a", "tie-b"]}]
    assert any("tie-a or tie-b cuts it off" in line for line in lines)
    (intact,) = [line for line in lines if "75 MVA" in line]
    assert ("of another investment period is used" in intact) == (worst == 50)


@pytest.mark.parametrize(
    ("outage_method", "outages"),
    [
        (PRESCREEN_N1, '["tie"]'),
        (FULL_N1, "[]"),
    ],
)
def test_strength_refuses_an_unjudged_worst_case(ready, outage_method, outages):
    write_strength(
        ready.run,
        [
            study_row("grid", 150),
            study_row(
                "site",
                "",
                sk_intact_mva=75,
                islanding_outages=outages,
                outage_method=outage_method,
            ),
        ],
    )
    result = cst.proposal(ready.project)
    assert result["state"] == "incomplete"
    assert (result["missing"], result["cut_off"]) == (["site"], [])


def test_qu_points_match_hand_calculation():
    assert cst._qu_points(4, 3) == Q_POINTS


def test_plan_without_sidecar_refuses_to_write(ready):
    ready.side.unlink()
    ready.pin_run()
    before = ready.campus.read_bytes()
    with pytest.raises(HTTPException, match="the project has no island sidecar") as exc:
        cst.apply(ready.project)
    assert exc.value.status_code == 422
    assert ready.campus.read_bytes() == before
    assert not ready.side.exists()


def assert_apply_refusal(files, message, status=422):
    before = files.contents()
    with pytest.raises(HTTPException, match=message) as exc:
        cst.apply(files.project)
    assert exc.value.status_code == status
    assert files.contents() == before


def test_pending_disagreement_preserves_both_files(ready):
    side = json.loads(ready.side.read_text())
    side["units"]["bess_new"]["control"] = "gfl_fw"
    dump(ready.side, side)
    ready.pin_run()
    message = "battery is gfl_fw in the island data and gfl_qu in the campus file"
    assert_apply_refusal(ready, message)


@pytest.mark.parametrize("enabled", [True, False])
def test_apply_card_and_readback_match_files(ready, enabled, monkeypatch):
    write_strength(ready.run, [study_row("site", 50, islanding_outages='["tie"]')])
    monkeypatch.setattr(csl, "judge_loss", lambda *_: csl.answer("passes"))
    dump(ready.solver, {"island_constraints": enabled})
    study = ready.campus_dir / ce.ISLAND_STUDY_FILE
    dump(study, {"old": True})
    before = ready.contents()
    rows = cst.card_rows(ready.project)
    assert ready.contents() == before
    typed = {(r["name"], r["field"]): r for r in rows if r["role"] == "typed"}
    assert typed["battery", "control"] == {
        "component_class": "Settings",
        "name": "battery",
        "field": "control",
        "label": "Control mode",
        "says_name": "battery Control mode",
        "old": "gfl_qu",
        "new": "gfm_droop",
        "unit": "",
        "role": "typed",
    }
    assert typed["battery", "qu_points"]["new"] is None
    assert typed["pv", "qu_points"]["old"] is None
    assert ("battery", "pf_rated") not in typed
    notes = {r["note"] for r in rows if r["role"] == "note"}
    assert "The island study made with the current controls is discarded." in notes
    assert any("tagged assumed" in note for note in notes)
    assert any("hub must be re-solved" in note for note in notes) is enabled
    assert any("Island constraints are off" in note for note in notes) is not enabled

    result = cst.apply(ready.project)
    side = json.loads(ready.side.read_text())["units"]
    campus = yaml.safe_load(ready.campus.read_text())["campus"]["units"]
    assert side["bess_new"] == {"kind": "bess", **campus["battery"]["island"]}
    assert side["solar"] == {"kind": "pv", **campus["pv"]["island"]}
    assert side["bess_new"]["pf_rated"] == tagged(0.97, "user")
    assert side["bess_new"]["tau_f_s"] == tagged(0.1)
    assert side["bess_new"]["k_gfm_min"] == tagged(1)
    assert side["solar"]["qu_points"] == tagged(Q_POINTS)
    previous = json.loads(csl._kept_path(ready.project).read_text())["before"]
    assert previous == {"verdict": "passes", "cause": "passes"}
    assert result["hub_resolve_needed"] is enabled
    assert not study.exists()
    assert cit.applied_record(ready.project)["ledger"] == result["ledger"]
    start = "starts from the preset droop, H or tau_f"
    assert any(start in line for line in result["ledger"])
    assert result["changes"] == [
        {
            "unit": name,
            "pypsa_name": {"battery": "bess_new", "pv": "solar"}[name],
            "field": field,
            "from": row["old"],
            "to": row["new"],
            "source": "control_strategy",
        }
        for (name, field), row in typed.items()
    ]
    assert cst.card_readback(ready.project, rows) == [row["new"] for row in rows]

    side["bess_new"]["k_gfm_min"]["value"] = 1.2
    dump(ready.side, {"units": side})
    assert cst.card_readback(ready.project, [typed["battery", "k_gfm_min"]]) == [None]
    del side["solar"]
    dump(ready.side, {"units": side})
    missing = [
        {"role": "typed", "name": name, "field": "control"}
        for name in ("pv", "load", "absent")
    ]
    assert cst.card_readback(ready.project, missing) == [None, None, None]
    ready.side.unlink()
    assert cst.card_readback(ready.project, rows) == [None] * len(rows)


def test_apply_refuses_a_queued_project_job(ready, monkeypatch):
    job = {
        "project_key": project_registry.registry_key(ready.project),
        "status": "queued",
        "kind": "solve",
    }
    monkeypatch.setattr(solve_queue.solve_queue, "list_jobs", lambda: [job])
    assert_apply_refusal(ready, "solve job queued", status=409)


def test_shipped_template_already_at_proposed_control_is_unchanged(project_files):
    files = project_files(template=True)
    write_strength(files.run, [study_row("site", 1000)])
    files.pin_run()
    before = files.contents()
    proposal = cst.proposal(files.project)
    assert proposal["state"] == "ready"
    assert files.contents() == before
    modes = {row["unit"]: row["mode"] for row in proposal["rows"]}
    assert modes["battery"] == "gfm_droop"
    assert_apply_refusal(files, "nothing to apply")


@pytest.mark.parametrize(
    "input_file",
    [
        "manifest",
        "campus",
        "strength",
        "strength verdict",
        "cutoff sidecar",
        "negative filters",
    ],
)
def test_proposal_unreadable_inputs_have_a_typed_refusal(ready, input_file):
    if input_file == "strength verdict":
        (ready.run / ce.cs.STRENGTH_CSV).unlink()
        (ready.run / ce.STRENGTH_ERROR).write_text("{")
    elif input_file == "cutoff sidecar":
        write_strength(ready.run, [study_row("site", 50, islanding_outages='["tie"]')])
        ready.side.write_text("{")
        ready.pin_run()
    elif input_file == "negative filters":
        write_strength(ready.run, [study_row("site", 50, -1)])
    else:
        {
            "manifest": ready.manifest,
            "campus": ready.campus,
            "strength": ready.run / ce.cs.STRENGTH_CSV,
        }[input_file].write_text("{")
    with pytest.raises(HTTPException) as exc:
        cst.proposal(ready.project)
    assert exc.value.status_code == 422
    if input_file == "negative filters":
        assert "q_c_mvar must be >= 0" in exc.value.detail
    else:
        assert exc.value.detail["error_kind"] == "control_strategy_input_unreadable"


@pytest.mark.parametrize("rating", [0, float("inf"), "-not a number-"])
def test_proposal_missing_poc_does_not_use_an_invalid_rating(ready, rating):
    campus = yaml.safe_load(ready.campus.read_text())
    campus["campus"]["pcc"]["sk_min_mva"] = tagged(rating)
    ready.campus.write_text(yaml.safe_dump(campus, sort_keys=False))
    ready.pin_run()
    result = cst.proposal(ready.project)
    assert (result["state"], result["missing"]) == ("incomplete", ["grid"])


def test_proposal_closed_for_a_switched_campus(ready):
    campus = yaml.safe_load(ready.campus.read_text())
    campus["campus"]["switches"] = {"a switch": {}}
    ready.campus.write_text(yaml.safe_dump(campus, sort_keys=False))
    ready.pin_run()
    result = cst.proposal(ready.project)
    assert result["state"] == "not_run"
    assert result["rows"] == []
    assert result["reason"] == ce.NOT_CALCULATED


def test_proposal_partial_result_names_the_unjudged_connection(ready):
    dump(
        ready.run / ce.STRENGTH_META,
        {ce.cs.UNSTATED: {"reason": "Two ties may be one connection"}},
    )
    write_strength(ready.run, [study_row("grid", 150)])
    result = cst.proposal(ready.project)
    assert result["missing"] == ["site"]
    assert result["not_judged"] == "Two ties may be one connection"
    assert (
        result["reason"] == "Grid strength not judged: Two ties may be one connection"
    )


def test_card_rows_returns_the_stale_refusal_kind(ready):
    ready.profile.unlink()
    with pytest.raises(HTTPException) as exc:
        cst.card_rows(ready.project)
    assert exc.value.status_code == 409
    assert exc.value.detail == {
        "error_kind": "edit_preview_stale",
        "message": cst.proposal(ready.project)["reason"],
    }


def test_plan_accepts_exact_byte_limit_and_refuses_one_less(ready, monkeypatch):
    size = len(cst._plan(ready.project)["sidecar_text"].encode())
    monkeypatch.setattr(ce, "MAX_ISLAND_BYTES", size)
    assert cst.card_rows(ready.project)
    monkeypatch.setattr(ce, "MAX_ISLAND_BYTES", size - 1)
    assert_apply_refusal(
        ready, f"the island config would be larger than {size - 1} bytes"
    )


def test_plan_refuses_invalid_campus_before_writing(ready):
    campus = yaml.safe_load(ready.campus.read_text())
    campus["campus"]["f_hz"] = 0
    ready.campus.write_text(yaml.safe_dump(campus, sort_keys=False))
    ready.pin_run()
    assert_apply_refusal(ready, "campus.f_hz must be 50 or 60")


def test_pending_changed_units_keep_explicit_blocks_under_a_project_preset(ready):
    side = json.loads(ready.side.read_text())
    side["preset"] = "grid_following"
    del side["units"]
    dump(ready.side, side)
    ready.pin_run()
    cst.apply(ready.project)
    written = json.loads(ready.side.read_text())
    assert written["preset"] == "grid_following"
    for name, mode in [("bess_new", "gfm_droop"), ("solar", "gfl_qu")]:
        assert written["units"][name]["preset"] is None
        assert written["units"][name]["control"] == mode


def test_pending_profile_removal_has_typed_refusal(ready, monkeypatch):
    write_strength(ready.run, [study_row("site", 50, islanding_outages='["tie"]')])
    changes = cst._changes_control

    def after_readiness(*args):
        ready.profile.unlink()
        return changes(*args)

    monkeypatch.setattr(cst, "_changes_control", after_readiness)
    with pytest.raises(HTTPException) as exc:
        cst.proposal(ready.project)
    assert exc.value.status_code == 422
    assert exc.value.detail["error_kind"] == "control_strategy_input_unreadable"
    assert "unknown grid-code profile None" in exc.value.detail["message"]


def test_pending_leaves_unchanged_sidecar_block(ready):
    block = dict(control="gfl_qu", pf_rated=tagged(0.96), qu_points=tagged(Q_POINTS))
    ready.put_unit("pv", block)
    side = json.loads(ready.side.read_text())
    unchanged = dict(side["units"]["solar"], preset=None)
    dump(ready.side, dict(side, units=dict(side["units"], solar=unchanged)))
    ready.pin_run()
    cst.apply(ready.project)
    assert json.loads(ready.side.read_text())["units"]["solar"] == unchanged


@pytest.mark.parametrize("pv_mode", ["gfl_qu", "gfl_pq"])
def test_pending_equal_q_curve_and_non_gfm_plan(project_files, monkeypatch, pv_mode):
    files = project_files()
    write_strength(files.run, [study_row("site", 50, islanding_outages='["tie"]')])
    monkeypatch.setattr(csl, "judge_loss", lambda *_: csl.answer("passes"))
    bess = ratings(droop_pct=4, q_droop_pct=4, tau_f_s=0.1, i_max_pu=1.2, k_gfm_min=1)
    files.put_unit(
        "battery", dict(control="gfm_droop", pf_rated=tagged(0.97, "user"), **bess)
    )
    pv = {"control": pv_mode, "pf_rated": tagged(0.96, "user")}
    if pv_mode == "gfl_qu":
        pv["qu_points"] = tagged(Q_POINTS)
    files.put_unit("pv", pv)
    if pv_mode == "gfl_qu":
        before = files.contents()
        assert cst.proposal(files.project)["loss"]["verdict"] == "passes"
        assert files.contents() == before
        assert_apply_refusal(files, "nothing to apply")
    else:
        result = cst.apply(files.project)
        values = {c["field"]: c["to"] for c in result["changes"]}
        assert values["control"] == "gfl_qu"
        assert all(
            "starts from the preset droop" not in line for line in result["ledger"]
        )


def test_apply_failed_campus_write_rolls_back(ready, monkeypatch):
    from services import atomic_io

    old_write = atomic_io.atomic_write_text
    study = ready.campus_dir / ce.ISLAND_STUDY_FILE
    dump(study, {"validation": "previous study"})
    before = ready.contents()

    def fail_campus_write(path, value):
        if path == ready.campus:
            raise OSError("disk full writing campus")
        old_write(path, value)

    monkeypatch.setattr(atomic_io, "atomic_write_text", fail_campus_write)
    with pytest.raises(OSError, match="disk full writing campus"):
        cst.apply(ready.project)
    assert ready.contents() == before
    assert json.loads(study.read_text()) == {"validation": "previous study"}
    assert cit.applied_record(ready.project) is None


def test_new_block_clips_new_vsm_and_preserves_user_values():
    old = {
        "control": "gfl_qu",
        "pf_rated": tagged(0.98, "user"),
        "k_gfm_min": tagged(1.4, "user"),
        "neg_seq": tagged(1.2, "user"),
    }
    row = {
        "mode": "gfm_vsm",
        "q_droop_pct": 5,
        "i_max_pu": 1.3,
        "gfm_droop_pct_range": (2, 3),
        "h_s_range": (5, 6),
    }
    block = cst._new_block("bess", {}, old, row, 3, [])
    assert block == {
        **old,
        "control": "gfm_vsm",
        "droop_pct": tagged(3),
        "q_droop_pct": tagged(5),
        "i_max_pu": tagged(1.3),
        "H_v_s": tagged(5),
    }


@pytest.mark.parametrize(
    ("mode", "q_mode", "old_control", "noted"),
    [
        ("load", None, None, False),
        ("gfl_qu", None, "gfl_pq", False),
        ("gfl_qu", "q_of_v", "gfl_fw", True),
        ("gfl_qu", "constant_pf", "gfl_fw", False),
        ("gfl_fw", "q_of_v", "gfl_fw", False),
    ],
)
def test_new_block_keeps_controls(mode, q_mode, old_control, noted):
    notes = []
    row = {"mode": mode, "q_mode": q_mode, "q_droop_pct": 4}
    old = {"control": old_control}
    assert cst._new_block("battery", {}, old, row, 3, notes) is None
    assert bool(notes) is noted
    if noted:
        assert "proposed Q(V) droop 4 % goes to the EMT model" in notes[0]


@pytest.mark.parametrize("q_mode", [None, "q_of_v"])
def test_new_block_writes_rating_scaled_frequency_watt_settings(q_mode):
    notes = []
    row = {"mode": "gfl_fw", "q_mode": q_mode, "q_droop_pct": 4}
    block = cst._new_block("battery", {"p_mw": tagged(2.1)}, {}, row, 3, notes)
    assert block == {
        "control": "gfl_fw",
        "pf_rated": tagged(0.95),
        "fw_deadband_hz": tagged(0.2),
        "fw_delay_s": tagged(0.1),
        "fw_k_mw_per_hz": tagged(pytest.approx(7)),
        "fw_ramp_mw_per_s": tagged(pytest.approx(3)),
        "fw_p_limit_mw": tagged(2.1),
    }
    assert bool(notes) is (q_mode is not None)
    if q_mode:
        block = cst._new_block(
            "pv", {}, {"control": "gfl_qu"}, dict(row, mode="gfl_qu"), 3, []
        )
        assert block["qu_points"] == tagged(Q_POINTS)


@pytest.mark.parametrize(
    ("mode", "q_mode", "reason"),
    [
        ("unsupported", None, "mode unsupported"),
        ("gfl_qu", "unsupported", "Q mode unsupported"),
        ("gfl_fw", None, "needs a positive rating"),
    ],
)
def test_new_block_refuses_unrepresentable_controls(mode, q_mode, reason):
    with pytest.raises(HTTPException, match=reason) as exc:
        cst._new_block(
            "battery", {"p_mw": tagged(0)}, {}, {"mode": mode, "q_mode": q_mode}, 3, []
        )
    assert exc.value.status_code == 422
