"""Walkthrough bugs 05 and 06 (asset investment, 2026-11-17): the intent comparison on the shipped Data Center
Energy Hub template. The point-of-connection values the PQ and Pst checks need are prefilled (assumed) and
applied to the comparison's own copy of the network; the project's saved network is never tagged. The other
inputs prefill from the one project value each duplicates."""

from __future__ import annotations

import time

import pytest

from services.compare import intent_jobs
from tests.test_template_marker import eh_base, eh_case, sweep  # noqa: F401 (fixtures)
from tests.test_workflow_tools import baseline, case  # noqa: F401 (fixtures)

URL = "/api/projects/{}/intent-comparison"
PQ_FIELDS = {"x_pu", "pf", "s_n_mva", "p_cap_mw", "pf_req", "statcom_capital_cost"}


@pytest.fixture
def hub(client, tmp_projects_dir, project_storage_dir):
    """A data-centre project made by the create-from-template route, with its defaults."""
    intent_jobs.clear()
    r = client.post(
        "/api/projects/from_template/eh_datacenter",
        params={"name": "intent_hub"},
        json={"dc_load": {}},
    )  # the create form sends the defaults
    assert r.status_code == 200, r.text
    name = r.json().get("name", "intent_hub")
    yield name, project_storage_dir(name)
    intent_jobs.clear()


def _defaults(client, name) -> dict:
    r = client.get(URL.format(name) + "/defaults")
    assert r.status_code == 200, r.text
    return r.json()


def _body(d: dict, intents, *, pq=True) -> dict:
    env = d["envelope"]["value"]
    inputs = {
        "link": d["link"]["value"],
        "ramp_mw_per_min": d["ramp_mw_per_min"]["value"],
        "sk_mva": 250.0,
        "pst_limit": 1.0,
        "transformer_library_mva": [40.0, 63.0, 80.0],
        "envelope": env,
    }
    if pq:
        inputs["pq"] = {}  # take the project's or the assumed values
    return {
        "intents": [{"intent": i} for i in intents],
        "critical_mw": 34.49,
        "inputs": inputs,
    }


def _wait(client, name, timeout=300.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        r = client.get(URL.format(name))
        if r.json()["status"] != "running":
            return r.json()
        time.sleep(0.2)
    raise AssertionError("the comparison did not finish")


def test_defaults_prefill_from_the_project(client, hub):
    from services.dc_load_profile import read_envelope

    name, d = hub
    got = _defaults(client, name)
    assert got["link"]["value"] == "grid_import"
    ramp = next(
        x
        for x in client.get(f"/api/campus-electrical/{name}/grid-readiness").json()[
            "rows"
        ]
        if x["id"] == "ramp_rate"
    )
    assert got["ramp_mw_per_min"]["value"] == ramp["limit"] == 4.0
    assert got["ramp_mw_per_min"]["source"] == ramp["source"]
    env = read_envelope(d)
    assert got["envelope"]["value"]["max"] == env["max"]
    assert got["envelope"]["value"]["phases"] == env["phases"]
    assert set(got["pq"]) == PQ_FIELDS
    assert all(
        v["source"].startswith("assumed") and v["kind"] == "assumed" and v["value"] > 0
        for v in got["pq"].values()
    )
    assert got["ramp_mw_per_min"]["kind"] == (
        "assumed" if ramp["assumed"] else "project"
    )
    assert (
        got["envelope"]["kind"] == "load_envelope" and got["link"]["kind"] == "project"
    )
    assert got["pq"]["s_n_mva"]["value"] == got["pq"]["p_cap_mw"]["value"] == 40.0


def _island_off(client) -> None:
    """The user turns the template's island limits off in the solver settings."""
    r = client.get("/api/simulation/solver_config")
    assert r.status_code == 200, r.text
    r = client.put(
        "/api/simulation/solver_config", json={**r.json(), "island_constraints": False}
    )
    assert r.status_code == 200, r.text


def _tree_digests(root) -> dict[str, str]:
    import hashlib

    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_as_shipped_with_island_limits_on_the_comparison_runs_on_the_islands_rows(
    client, hub
):
    """DC coherence C#18: the template ships with island limits on; the loop solves against a private copy of the
    project's solve sidecars, so the island rows read the template's island_config.json."""
    name, d = hub
    assert (d / "island_config.json").is_file()
    before = _tree_digests(d)
    r = client.post(URL.format(name), json=_body(_defaults(client, name), "BC"))
    assert r.status_code == 202, r.text
    done = _wait(client, name)
    # GK A C18-3: nothing the loop does reaches the project's files.
    assert _tree_digests(d) == before
    assert done["status"] == "done", done
    assert [x["intent"] for x in done["rows"]] == ["B", "C"]
    assert all(x["status"] != "failed" for x in done["rows"]), [
        x["verdict"] for x in done["rows"]
    ]
    assert "island_refused" not in str(done["rows"])
    assert done["sidecars_changed"] is False
    # An island save after the run makes the result stale, and a pick is refused.
    cfg = d / "island_config.json"
    cfg.write_text(cfg.read_text() + "\n")
    later = client.get(URL.format(name)).json()
    assert later["sidecars_changed"] is True
    r = client.post(
        URL.format(name) + "/choose", json={"job_id": later["job_id"], "intent": "B"}
    )
    assert r.status_code == 409 and "run the comparison again" in r.json()["detail"], (
        r.text
    )


def test_a_comparison_recorded_without_sidecar_digests_is_not_picked(
    client, hub, monkeypatch
):
    """GK A C18-1: unknown staleness refuses as changed does; a comparison from before the island check (no
    digests on its record) says so in its own line."""
    from tests.test_intent_table import _result

    name, _ = hub
    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner.run_sizing", lambda *a, **kw: _result()
    )
    assert (
        client.post(
            URL.format(name), json=_body(_defaults(client, name), "BC")
        ).status_code
        == 202
    )
    done = _wait(client, name)
    assert done["sidecars_changed"] is False
    rec = next(iter(intent_jobs._JOBS.values()))
    rec["sidecar_digests"] = None
    assert client.get(URL.format(name)).json()["sidecars_changed"] is None
    r = client.post(
        URL.format(name) + "/choose", json={"job_id": done["job_id"], "intent": "B"}
    )
    assert r.status_code == 409 and r.json()["detail"] == (
        "This comparison predates the island check: run it again, then pick a row."
    )


def test_a_sensitivity_case_comparison_tracks_its_base_marker(eh_base, eh_case):  # noqa: F811 (fixtures)
    """GK A C18-4: a swept case reads its base's template marker; an edit of the base marker makes the case's
    comparison read changed, through the seam the front uses."""
    import json
    import shutil

    from routers import compare
    from services import template_marker
    from services.adequacy import front_runner

    snap, digests = front_runner._snapshot_sidecars(str(eh_case))
    shutil.rmtree(snap, ignore_errors=True)
    record = {"sidecar_digests": digests}
    assert template_marker.MARKER_FILE in digests
    assert compare._sidecars_changed(str(eh_case), record) is False
    marker = eh_base.dir / template_marker.MARKER_FILE
    marker.write_text(json.dumps(json.loads(marker.read_text()), indent=1))
    assert compare._sidecars_changed(str(eh_case), record) is True


def test_the_comparison_runs_on_the_template(client, hub):
    import pypsa

    name, d = hub
    _island_off(client)
    r = client.post(URL.format(name), json=_body(_defaults(client, name), "BC"))
    assert r.status_code == 202, r.text
    done = _wait(client, name)
    assert done["status"] == "done"
    assert [x["intent"] for x in done["rows"]] == ["B", "C"]
    assert all(x["status"] != "failed" for x in done["rows"]), [
        x["verdict"] for x in done["rows"]
    ]
    saved = pypsa.Network(str(d / "network.nc"))
    assert (
        "pq_x_pu" not in saved.links.columns
    )  # the comparison never tags the project's network


def test_intent_a_without_a_backup_battery_fails_in_plain_words(client, hub):
    name, d = hub
    _island_off(client)
    assert (
        client.post(
            URL.format(name), json=_body(_defaults(client, name), "AC")
        ).status_code
        == 202
    )
    row, other = _wait(client, name)["rows"]
    assert (
        other["intent"] == "C" and other["status"] != "failed"
    )  # the other intent still runs
    assert row["intent"] == "A" and row["status"] == "failed"
    assert (
        "backup reserve" in row["verdict"]
        and "EnvelopeFloorsError" not in row["verdict"]
    )


def test_without_point_of_connection_values_the_refusal_names_the_fields(client, hub):
    name, _ = hub
    r = client.post(
        URL.format(name), json=_body(_defaults(client, name), "BC", pq=False)
    )
    assert r.status_code == 422
    text = r.json()["detail"]
    assert "AS-05" not in text and "PQ tags" not in text
    assert (
        text.startswith("Point of connection: ")
        and "power factor" in text
        and "STATCOM cost" in text
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("pf", 1.5),
        ("pf_req", 0.0),
        ("s_n_mva", -1.0),
        ("x_pu", -0.1),
        ("statcom_capital_cost", -5.0),
        ("p_cap_mw", 0.0),
    ],
)
def test_a_bad_point_of_connection_value_is_422(client, hub, field, value):
    from services.compare.intent_inputs import PQ_LABELS

    name, _ = hub
    _island_off(client)  # so the refusal is the value's own, not the island limits'
    body = _body(_defaults(client, name), "BC")
    body["inputs"]["pq"] = {field: value}
    r = client.post(URL.format(name), json=body)
    assert r.status_code == 422
    assert (
        r.json()["detail"].startswith("Point of connection: ")
        and PQ_LABELS[field] in r.json()["detail"]
    )


def test_an_unknown_point_of_connection_field_is_422(client, hub):
    name, _ = hub
    _island_off(client)
    body = _body(_defaults(client, name), "BC")
    body["inputs"]["pq"] = {"surprise": 1.0}
    r = client.post(URL.format(name), json=body)
    assert (
        r.status_code == 422
        and r.json()["detail"] == "Point of connection: unknown value(s) surprise"
    )


def test_a_post_that_leaves_the_project_values_out_runs_exactly_the_defaults_and_records_their_sources(
    client, hub, monkeypatch
):
    """GK P1/P4: GET defaults and POST read one ladder; the job record says what ran and where it came from."""
    name, _ = hub
    _island_off(client)
    seen = {}

    def fake_run(network, config, inp, **kw):
        from services.solver.pcs_statcom import pcs_statcom_tags
        from tests.test_intent_table import _result

        seen["tags"] = pcs_statcom_tags(network)[1].loc[inp.link].to_dict()
        seen["inp"] = inp
        return _result()

    monkeypatch.setattr("services.adequacy.sizing_loop_runner.run_sizing", fake_run)
    d = _defaults(client, name)
    body = {
        "intents": [{"intent": "B"}, {"intent": "C"}],
        "critical_mw": 34.49,
        "inputs": {
            "sk_mva": 250.0,
            "pst_limit": 1.0,
            "transformer_library_mva": [40.0],
            "pq": {},
        },
    }
    assert client.post(URL.format(name), json=body).status_code == 202
    done = _wait(client, name)
    assert seen["inp"].link == d["link"]["value"]
    assert seen["inp"].ramp_mw_per_min == d["ramp_mw_per_min"]["value"]
    assert seen["inp"].envelope == d["envelope"]["value"]
    from services.compare.intent_inputs import PQ_COLUMNS

    assert {f: seen["tags"][c] for f, c in PQ_COLUMNS.items()} == {
        f: v["value"] for f, v in d["pq"].items()
    }
    used = done["inputs"]
    assert used["sources"]["pq"] == {f: v["source"] for f, v in d["pq"].items()}
    assert used["sources"]["ramp_mw_per_min"] == d["ramp_mw_per_min"]["source"]
    assert (
        used["sources"]["link"] == "project" and used["values"]["link"] == "grid_import"
    )
    # A value the request gives is recorded as the request's.
    intent_jobs.clear()
    body["inputs"]["pq"] = {"x_pu": 0.08}
    assert client.post(URL.format(name), json=body).status_code == 202
    used = _wait(client, name)["inputs"]
    assert (
        used["sources"]["pq"]["x_pu"] == "request"
        and used["values"]["pq"]["x_pu"] == 0.08
    )
    assert used["sources"]["pq"]["pf"].startswith("assumed")


@pytest.mark.parametrize(
    "rating, assumed", [("missing", True), ("typed", False), ("saved", False)]
)
def test_the_run_is_told_whether_the_transformer_rating_is_assumed(
    client, hub, monkeypatch, rating, assumed
):
    """C2 of the sizing loop's transformer cost: the server says it, from where the rating came from."""
    from tests.test_intent_table import _result

    name, directory = hub
    _island_off(client)
    seen = []
    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner.run_sizing",
        lambda network, config, inp, **kw: seen.append(inp.rating_assumed) or _result(),
    )
    d = _defaults(client, name)
    values = {f: v["value"] for f, v in d["pq"].items()}
    body = _body(d, "BC")
    if rating == "typed":
        body["inputs"]["pq"] = {"s_n_mva": values["s_n_mva"]}
    elif rating == "saved":
        import pypsa

        from services.solver.pcs_statcom import tag_pq_link

        n = pypsa.Network()
        n.import_from_netcdf(str(directory / "network.nc"))
        tag_pq_link(n, d["link"]["value"], **values)
        n.export_to_netcdf(str(directory / "network.nc"))
    r = client.post(URL.format(name), json=body)
    assert r.status_code == 202, r.text
    _wait(client, name)
    assert seen == [assumed, assumed]


def test_a_request_that_says_whether_the_rating_is_assumed_is_422(client, hub):
    name, _ = hub
    body = _body(_defaults(client, name), "BC")
    body["inputs"]["rating_assumed"] = False
    r = client.post(URL.format(name), json=body)
    assert r.status_code == 422 and "rating_assumed is not an input" in r.text


def test_a_post_with_point_of_connection_values_writes_nothing(
    client, hub, monkeypatch
):
    """GK P5: the saved network file and the live network stay as they were; only the comparison's copy is tagged."""
    from services.pypsa_service import PyPSAService
    from tests.test_intent_table import _result

    name, d = hub
    _island_off(client)
    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner.run_sizing", lambda *a, **k: _result()
    )
    before = (d / "network.nc").read_bytes()
    live = PyPSAService.get_network()
    live_cols = list(live.links.columns)
    assert (
        client.post(
            URL.format(name), json=_body(_defaults(client, name), "BC")
        ).status_code
        == 202
    )
    _wait(client, name)
    assert (d / "network.nc").read_bytes() == before
    assert list(PyPSAService.get_network().links.columns) == live_cols
    assert "pq_x_pu" not in PyPSAService.get_network().links.columns


def test_the_defaults_carry_the_grid_code_the_campus_study_applies(client, hub):
    """GK P6: with no saved campus settings the backend applies its default code, and says so."""
    from services import campus_electrical_service as campus

    name, _ = hub
    code = _defaults(client, name)["grid_code"]
    assert (
        code["value"] == campus.DEFAULTS["profile"]
        and code["source"] == "default"
        and code["title"]
    )
    # The applied code's Pst limit comes with it: the published-code route serves only a project's own codes,
    # so the form reads a shipped code's limit here.
    from gridspine.drivers.campus_study import load_grid_code

    want = load_grid_code(code["value"])["pst_limit"]
    pst = _defaults(client, name)["pst_limit"]
    assert pst["value"] == want["value"]
    assert pst["kind"] == ("assumed" if want["source"] == "assumed" else "grid_code")


def test_the_statcom_cost_is_the_pack_unit_annualised_at_the_project_rate():
    """GK P3: 450 k€ per 5 Mvar, 20 years, 3 %/yr O&M at 7 %: 90 000 × (0.07 / (1 − 1.07^−20) + 0.03)."""
    from services.compare.intent_inputs import statcom_cost

    value, note = statcom_cost(0.07)
    assert (
        value
        == pytest.approx(90_000 * (0.07 / (1 - 1.07**-20) + 0.03))
        == pytest.approx(11_195.36, abs=0.01)
    )
    assert "statcom.sc_33_5m.investment.overnight" in note and "7.0%" in note


def test_a_saved_grid_code_is_reported_as_saved(client, hub):
    import json

    from services import campus_electrical_service as campus

    name, d = hub
    path = d / campus.SUBDIR / campus.SETTINGS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"profile": campus.DEFAULTS["profile"]}))
    assert _defaults(client, name)["grid_code"]["source"] == "saved"


@pytest.mark.parametrize(
    "code,profile,want",
    [
        (None, None, {"value": None, "reason": "No grid code is set."}),
        ("x", "raise", {"value": None, "reason": "The grid code could not be read."}),
        ("x", {}, {"value": None, "reason": "The grid code sets no Pst limit."}),
        (
            "x",
            {"pst_limit": {"value": 0}},
            {"value": None, "reason": "The grid code sets no Pst limit."},
        ),
        (
            "x",
            {"pst_limit": {"value": "1"}},
            {"value": None, "reason": "The grid code sets no Pst limit."},
        ),
        (
            "x",
            {"pst_limit": 0.9},
            {"value": 0.9, "source": "the grid code", "kind": "grid_code"},
        ),
        (
            "x",
            {"pst_limit": {"value": 1.0, "clause": "§ 5", "source": "code"}},
            {"value": 1.0, "source": "§ 5", "kind": "grid_code"},
        ),
        (
            "x",
            {"pst_limit": {"value": 0.8, "source": "assumed"}},
            {"value": 0.8, "source": "the grid code", "kind": "assumed"},
        ),
    ],
)
def test_pst_limit_reads_the_applied_code(monkeypatch, code, profile, want):
    from fastapi import HTTPException

    from routers import compare

    def load(row, c):
        assert c == code
        if profile == "raise":
            raise HTTPException(422, "bad")
        return profile

    monkeypatch.setattr("services.campus_electrical_service.grid_code_profile", load)
    got = compare._pst_limit(object(), code)
    assert {k: got.get(k) for k in want} == want


def test_the_defaults_for_a_chosen_link_are_what_the_run_records(
    client, hub, monkeypatch
):
    """GK B3: pick another link than the grid import; the PoC values the form shows for it (GET defaults with
    ?link=) are the ones the run takes and records."""
    name, _ = hub
    _island_off(client)
    from tests.test_intent_table import _result

    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner.run_sizing",
        lambda network, config, inp, **kw: _result(),
    )
    r = client.get(URL.format(name) + "/defaults", params={"link": "site_transformer"})
    assert r.status_code == 200, r.text
    shown = {f: v["value"] for f, v in r.json()["pq"].items()}
    assert shown != {f: v["value"] for f, v in _defaults(client, name)["pq"].items()}
    body = {
        "intents": [{"intent": "B"}, {"intent": "C"}],
        "critical_mw": 34.49,
        "inputs": {
            "link": "site_transformer",
            "sk_mva": 250.0,
            "pst_limit": 1.0,
            "transformer_library_mva": [40.0],
            "pq": {},
        },
    }
    assert client.post(URL.format(name), json=body).status_code == 202, body
    assert _wait(client, name)["inputs"]["values"]["pq"] == shown


def test_a_bool_point_of_connection_value_is_422_by_its_label(client, hub):
    """GK B2: True is not a power factor of 1."""
    name, _ = hub
    body = _body(_defaults(client, name), "BC")
    body["inputs"]["pq"] = {"pf": True}
    r = client.post(URL.format(name), json=body)
    assert r.status_code == 422
    assert (
        r.json()["detail"]
        == "Point of connection: power factor at the grid transformer must be a number, got bool"
    )


def test_a_link_with_no_maximum_capacity_is_refused_by_name_through_post(
    client, hub, monkeypatch
):
    """GK B1 / P2: the form offers no rating the check would refuse; the POST names the link and the setting."""
    import pypsa

    name, project_dir = hub
    nc = next(project_dir.rglob("network.nc"))
    n = pypsa.Network(str(nc))
    n.links.loc["grid_import", ["p_nom_extendable", "p_nom_max"]] = [True, float("inf")]
    n.export_to_netcdf(str(nc))
    _island_off(client)
    d = _defaults(client, name)
    assert d["pq"]["p_cap_mw"]["value"] is None
    assert "Maximum capacity" in d["pq"]["p_cap_mw"]["reason"]
    body = _body(d, "BC")
    body["inputs"]["pq"] = {"s_n_mva": 40.0, "p_cap_mw": 40.0}
    r = client.post(URL.format(name), json=body)
    assert r.status_code == 422
    assert r.json()["detail"].startswith(
        "Campus link: grid_import has no maximum capacity"
    )


def test_transformer_sizes_outside_the_links_limits_are_refused_in_the_sentence_the_form_links(
    client, hub
):
    """The form's "Transformer sizes" link reads the opening words, so the route puts nothing before them."""
    import pypsa

    name, project_dir = hub
    nc = next(project_dir.rglob("network.nc"))
    n = pypsa.Network(str(nc))
    n.links.loc["grid_import", ["p_nom_extendable", "p_nom", "p_nom_max"]] = [
        True,
        0.0,
        60.0,
    ]
    n.export_to_netcdf(str(nc))
    _island_off(client)
    body = _body(_defaults(client, name), "BC")
    body["inputs"]["transformer_library_mva"] = [80.0]
    r = client.post(URL.format(name), json=body)
    assert r.status_code == 422
    assert r.json()["detail"].startswith(
        "None of the transformer sizes (80 MVA) fits the capacity limits of the link “grid_import” (0 to 60 MW)."
    )


def test_a_backup_intent_is_refused_only_without_a_reserve_and_keeps_the_projects_floors(
    monkeypatch,
):
    """The per-row refusal (walkthrough bug 05) fires only when no store holds the backup reserve; with one, the
    intent's backup joins the project's own envelope floors in a copy of the config."""
    from types import SimpleNamespace

    from models.design_intent import DesignIntentSpec
    from project_templates.eh_templates import build_eh_datacenter
    from routers import compare
    from services.adequacy.sizing_loop_runner import SizingLoopRefusal
    from services.solver.envelope_floors import tag_store

    monkeypatch.setattr(
        "services.adequacy.sizing_loop_runner.SizingInputs", lambda **kw: kw
    )
    n = build_eh_datacenter()
    config = SimpleNamespace(envelope_floors={"smoothing_mw": 1.0})
    prepare = compare._intent_scenario(n, config, {}, 34.49)
    with pytest.raises(SizingLoopRefusal, match="no battery set as the backup reserve"):
        prepare(DesignIntentSpec(intent="A"))
    n.add("Store", "reserve", bus="hub", e_nom=100.0)
    tag_store(n, "reserve", backup_reserve=True)
    _, cfg, _ = prepare(DesignIntentSpec(intent="A"))
    assert cfg.envelope_floors["smoothing_mw"] == 1.0
    assert cfg.envelope_floors["backup_mwh"] > 0
    assert config.envelope_floors == {"smoothing_mw": 1.0}
