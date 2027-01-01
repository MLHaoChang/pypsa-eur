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


def dump(path, data):
    path.write_text(json.dumps(data))


def requirements():
    limits = {
        "rocof_hz_per_s": tagged(1),
        "f_min_hz": tagged(47.5),
        "f_max_hz": tagged(51.5),
        "qss_band_hz": tagged(1),
    }
    return {
        "bridge_s": tagged(1),
        "sustained_h": tagged(1),
        "rocof_window_ms": tagged(500),
        "gfm_margin": tagged(0),
        "scenarios": ["seamless"],
        "genset_redundancy_n": tagged(0),
        "frequency_limits": {"transition": limits, "steady_island": limits},
    }


def network(path, connection):
    net = pypsa.Network()
    net.add("Bus", "site", v_nom=20)
    if connection != "none":
        net.add("Bus", "grid", v_nom=20)
        net.buses["eh_poc"] = [False, connection != "unmarked"]
        net.add(
            "Link",
            "grid_import",
            bus0="grid",
            bus1="site",
            p_nom=30,
            p_max_pu=0 if connection == "open" else 1,
        )
        net.links["eh_role"] = ["grid_import"]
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
    def __init__(self, path, connection):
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
        network(self.net, connection)

    def pin_run(self, profile=PROFILE):
        dump(
            self.manifest,
            {
                "campus_sha256": hashlib.sha256(self.campus.read_bytes()).hexdigest(),
                "network_sha256": hashlib.sha256(self.net.read_bytes()).hexdigest(),
                ce.cs.BRANCH_YEARS_KEY: True,
            },
        )
        run_side = self.run / self.side.name
        if self.side.is_file():
            run_side.write_bytes(self.side.read_bytes())
        else:
            run_side.unlink(missing_ok=True)
        dump(
            self.profile,
            {
                "profile": profile,
                "sha256": ce.profile_fingerprint(self.project, profile),
            },
        )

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
    # The fixture represents a finished screen with no short-circuit rerun available.
    # Take the driver's supported fallback without building a second campus model.
    def unavailable(run, units, buses):
        raise campus_study.RerunUnavailable("direct-input strength screen")

    monkeypatch.setattr(campus_study, "strength_rerun_campus", unavailable)


@pytest.fixture
def project_files(tmp_path):
    def make(*, connection="closed", converters=True, template=False):
        files = ProjectFiles(tmp_path, connection)
        units = {
            "load": {
                "kind": "load",
                "bus": "site",
                "pypsa_name": "demand",
                "p_mw": tagged(12),
                "pf": tagged(0.98),
            },
        }
        side = (
            json.loads((TEMPLATE / "island_config.json").read_text())
            if template
            else {"units": {}, "requirements": requirements()}
        )
        if converters:
            settings = {
                "control": "gfl_qu",
                "pf_rated": tagged(0.97, "user"),
                "qu_points": tagged([[0.9, 0.3], [1.0, 0.0], [1.1, -0.3]]),
            }
            units["battery"] = {
                "kind": "bess",
                "bus": "site",
                "pypsa_name": "bess_new",
                "p_mw": tagged(10),
                "e_mwh": tagged(20),
                "s_mva": tagged(10),
                "k_sc": tagged(1.2),
                "rx_sc": tagged(0.1),
                "island": settings,
            }
            units["pv"] = {
                "kind": "pv",
                "bus": "site",
                "pypsa_name": "solar",
                "p_mw": tagged(10),
                "s_mva": tagged(10),
                "k_sc": tagged(1.2),
                "rx_sc": tagged(0.1),
            }
            if template:
                units["battery"]["island"] = {
                    k: v for k, v in side["units"]["bess_new"].items() if k != "kind"
                }
            else:
                side["units"]["bess_new"] = {"kind": "bess", **settings}
        pcc = {
            "bus": "grid" if connection != "none" else "site",
            "vn_kv": 20,
            "vm_pu": tagged(1),
            "sk_min_mva": tagged(150),
            "sk_max_mva": tagged(200),
            "rx_min": tagged(0.1),
            "rx_max": tagged(0.1),
        }
        buses = {"site": {"vn_kv": 20}} if pcc["bus"] == "grid" else {}
        cables = (
            {
                "tie": {
                    "from_bus": "grid",
                    "to_bus": "site",
                    "length_km": tagged(1),
                    "r_ohm_per_km": tagged(0.2),
                    "x_ohm_per_km": tagged(0.1),
                    "c_nf_per_km": tagged(200),
                    "max_i_ka": tagged(0.3),
                }
            }
            if buses
            else {}
        )
        files.campus.write_text(
            yaml.safe_dump(
                {
                    "campus": {
                        "f_hz": 50,
                        "pcc": pcc,
                        "buses": buses,
                        "cables": cables,
                        "units": units,
                    }
                },
                sort_keys=False,
            )
        )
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
    ],
)
def test_proposal_without_a_run_names_the_grid_connection(
    project_files, connection, cause
):
    files = project_files(connection=connection)
    proposal = cst.proposal(files.project)
    assert (proposal["state"], proposal["cause"], proposal["rows"]) == (
        "not_run",
        cause,
        [],
    )
    if connection == "none":
        assert proposal["reason"] == NO_GRID


def test_proposal_without_converters_explains_finished_run(project_files):
    files = project_files(converters=False)
    files.pin_run()
    dump(files.run / ce.STRENGTH_ERROR, {"error": "No converters"})
    proposal = cst.proposal(files.project)
    assert (proposal["state"], proposal["cause"], proposal["rows"]) == (
        "not_evaluated",
        "no_converter",
        [],
    )
    assert proposal["reason"] == "Nothing to propose: the campus file has no converter."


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
def test_proposal_refuses_unverifiable_inputs_and_apply_writes_nothing(
    ready, changed, state
):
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
    result = cst.proposal(ready.project)
    assert result["state"] == "ready"
    assert [
        (row["unit"], row["pypsa_name"], row["component"], row["mode"])
        for row in result["rows"]
    ] == [
        ("battery", "bess_new", "StorageUnit", "gfm_droop"),
        ("pv", "solar", "Generator", "gfl_qu"),
    ]
    assert result["k_gfm_assumed"] == ["battery"]
    assert result["basis"] == {
        **{
            k: json.loads(ready.manifest.read_text())[k]
            for k in ("campus_sha256", "network_sha256")
        },
        "rerun": "same_bus_only",
    }
    assert any(
        "campus file's grid S_k''min (150 MVA)" in line for line in result["ledger"]
    )


def test_strength_uses_lowest_stage_worst_and_highest_reactive_load(ready):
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
            study_row("site", 50, 6, stage=2040, sk_intact_mva=100),
            study_row("grid", 150, ""),
        ],
    )
    strengths, missing, no_row, lines, cuts = cst._strength(
        ready.run, {"site", "grid", "absent"}
    )
    assert (missing, no_row) == (["absent"], {"absent"})
    assert (strengths["site"].sk_mva, strengths["site"].q_c_mvar) == (50, 6)
    assert strengths["grid"].q_c_mvar is None
    assert cuts == [{"bus": "site", "outages": ["tie-a", "tie-b"]}]
    assert any("tie-a or tie-b cuts it off" in line for line in lines)
    assert any("75 MVA" in line and "lower 50 MVA" in line for line in lines)


def test_strength_prescreen_does_not_treat_all_outages_as_solved(ready):
    write_strength(
        ready.run,
        [
            study_row("grid", 150),
            study_row(
                "site",
                "",
                sk_intact_mva=75,
                islanding_outages='["tie"]',
                outage_method=PRESCREEN_N1,
            ),
        ],
    )
    result = cst.proposal(ready.project)
    assert (result["state"], result["missing"], result["cut_off"]) == (
        "incomplete",
        ["site"],
        [],
    )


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


def test_pending_disagreement_preserves_both_files(ready):
    side = json.loads(ready.side.read_text())
    side["units"]["bess_new"]["control"] = "gfl_fw"
    dump(ready.side, side)
    ready.pin_run()
    before = ready.contents()
    with pytest.raises(
        HTTPException,
        match="battery is gfl_fw in the island data and gfl_qu in the campus file",
    ) as exc:
        cst.apply(ready.project)
    assert exc.value.status_code == 422
    assert ready.contents() == before


@pytest.mark.parametrize("enabled", [True, False])
def test_apply_card_and_readback_agree_with_persisted_settings(ready, enabled):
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
    assert (
        any("hub must be re-solved" in note for note in notes),
        any("Island constraints are off" in note for note in notes),
    ) == (enabled, not enabled)

    result = cst.apply(ready.project)
    side = json.loads(ready.side.read_text())["units"]
    campus = yaml.safe_load(ready.campus.read_text())["campus"]["units"]
    assert side["bess_new"] == {"kind": "bess", **campus["battery"]["island"]}
    assert side["solar"] == {"kind": "pv", **campus["pv"]["island"]}
    assert side["bess_new"]["pf_rated"] == {"value": 0.97, "source": "user"}
    assert side["bess_new"]["tau_f_s"] == {"value": 0.1, "source": "assumed"}
    assert side["bess_new"]["k_gfm_min"] == {"value": 1.0, "source": "assumed"}
    assert side["solar"]["qu_points"] == {
        "value": typed["pv", "qu_points"]["new"],
        "source": "assumed",
    }
    assert result["hub_resolve_needed"] is enabled
    assert not study.exists()
    assert cit.applied_record(ready.project)["ledger"] == result["ledger"]
    assert any(
        "starts from the preset droop, H or tau_f" in line for line in result["ledger"]
    )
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
    ready.side.unlink()
    assert cst.card_readback(ready.project, rows) == [None] * len(rows)


def test_apply_refuses_a_queued_project_job(ready, monkeypatch):
    job = {
        "project_key": project_registry.registry_key(ready.project),
        "status": "queued",
        "kind": "solve",
    }
    monkeypatch.setattr(solve_queue.solve_queue, "list_jobs", lambda: [job])
    before = ready.contents()
    with pytest.raises(HTTPException, match="solve job queued") as exc:
        cst.apply(ready.project)
    assert exc.value.status_code == 409
    assert ready.contents() == before


def test_shipped_template_already_at_proposed_control_is_unchanged(project_files):
    files = project_files(template=True)
    write_strength(files.run, [study_row("site", 1000)])
    files.pin_run()
    before = files.contents()
    proposal = cst.proposal(files.project)
    assert proposal["state"] == "ready"
    assert (
        next(row for row in proposal["rows"] if row["unit"] == "battery")["mode"]
        == "gfm_droop"
    )
    with pytest.raises(HTTPException, match="nothing to apply") as exc:
        cst.apply(files.project)
    assert exc.value.status_code == 422
    assert files.contents() == before
