"""The project's grid code as one setting (owner decision GRID-04; GK A G4-2 to G4-6).

``grid_code_setting.resolve`` is the one answer every reader uses: the stored setting, else the campus
study's last run, else the default. A project with no stored setting resolves as it did before the setting
existed, and no read path writes the file.
"""

import json

import pytest
import yaml

from services import campus_electrical_service as ce
from services import grid_code_setting as gcs
from services import project_registry
from services.adequacy import grid_readiness as G
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401 - fixtures

SETTINGS = {"k": 1, "invest": False}


def _publish(project, profile_id, **over):
    from gridspine.drivers.campus_study import load_grid_code

    p = load_grid_code("generic_assumed", raw=True)
    p.pop("name", None)
    p.update(over)
    ce.grid_codes_dir(project).mkdir(parents=True, exist_ok=True)
    path = ce.grid_codes_dir(project) / f"{profile_id}.yaml"
    path.write_text(yaml.safe_dump(p, sort_keys=False))
    return path


def _setting_file(project):
    return project_registry.project_dir(project) / ce.SUBDIR / gcs.GRID_CODE_FILE


def _last_run(project, profile):
    d = ce.campus_dir(project)
    (d / ce.SETTINGS_FILE).write_text(json.dumps({**ce.DEFAULTS, "profile": profile}))


# ── the resolver's order ────────────────────────────────────────────────────


def test_with_nothing_stored_or_run_it_is_the_default(hub):  # noqa: F811
    code = gcs.resolve(hub)
    assert code["id"] == ce.DEFAULTS["profile"] == "eu_rfg_dcc_ce"
    assert code["source"] == "default" and code["missing"] is False
    assert code["title"] == "EU RfG (2016/631) and DCC (2016/1388), Continental Europe"
    assert code["process"] is None and code["trgc"] is False


def test_with_nothing_stored_it_is_the_last_run(hub):  # noqa: F811
    _last_run(hub, "us_ieee2800_nerc")
    code = gcs.resolve(hub)
    assert (code["id"], code["source"]) == ("us_ieee2800_nerc", "last_run")


def test_the_stored_setting_wins_over_the_last_run(hub):  # noqa: F811
    _last_run(hub, "us_ieee2800_nerc")
    gcs.put(hub, "generic_assumed")
    code = gcs.resolve(hub)
    assert (code["id"], code["source"]) == ("generic_assumed", "set")
    assert json.loads(_setting_file(hub).read_text()) == {"profile": "generic_assumed"}


@pytest.mark.parametrize(
    "text",
    [
        "{not json",
        json.dumps({"profile": 3}),
        json.dumps({"profile": ""}),
        json.dumps(["eu_rfg_dcc_ce"]),
        json.dumps({}),
    ],
)
def test_an_unreadable_setting_file_is_named_never_read_as_none_stored(hub, text):  # noqa: F811
    """GK A G4-2: a malformed file is reported by its path; every reader refuses, a PUT rewrites it."""
    from fastapi import HTTPException

    _last_run(hub, "us_ieee2800_nerc")
    path = _setting_file(hub)
    path.write_text(text)
    with pytest.raises(
        gcs.SettingUnreadable,
        match=r"campus_electrical/grid_code.json\) cannot be read",
    ):
        gcs.stored(hub)
    code = gcs.resolve(hub)
    assert (code["id"], code["source"], code["missing"]) == (None, "set", True)
    assert "cannot be read" in code["unreadable"] and code["trgc"] is False
    with pytest.raises(HTTPException) as exc:
        G.grid_readiness_for(hub, source="saved")
    assert exc.value.detail["error_kind"] == "grid_code_setting_unreadable"
    with pytest.raises(HTTPException) as exc:
        ce._settings({}, ce.profiles(hub), hub)
    assert exc.value.detail["error_kind"] == "grid_code_setting_unreadable"
    assert gcs.put(hub, "generic_assumed")["source"] == "set"
    assert json.loads(path.read_text()) == {"profile": "generic_assumed"}


DEEP = '{"profile": ' + "[" * 100_000 + "]" * 100_000 + "}"
ODD_FILES = {
    "very-deep": DEEP.encode(),
    "not-utf-8": b'{"profile": "\xff\xfe"}',
    "long-number": b'{"profile": ' + b"9" * 5_000 + b"}",
    "half-a-pair": b'{"profile": "\\ud800"}',
    "a-list": b'{"profile": ["eu_rfg_dcc_ce"]}',
    "an-object": b'{"profile": {"id": "eu_rfg_dcc_ce"}}',
}


def _readers(project):
    """What the study chain and the basis answer, as a route would send it."""
    from services import study_chain

    pdir = project_registry.project_dir(project)
    out = [
        gcs.resolve_dir(pdir),
        study_chain.chain_state(pdir),
        study_chain.study_basis(pdir),
    ]
    for answer in out:
        json.dumps(answer, ensure_ascii=False, default=str).encode()
    return out[0]


@pytest.mark.parametrize("raw", ODD_FILES.values(), ids=ODD_FILES)
def test_an_odd_setting_file_is_named_and_every_reader_answers(hub, raw):  # noqa: F811
    ce.campus_dir(hub)
    _setting_file(hub).write_bytes(raw)
    code = _readers(hub)
    assert (code["id"], code["source"], code["missing"]) == (None, "set", True)
    assert "cannot be read" in code["unreadable"]


@pytest.mark.parametrize("raw", ODD_FILES.values(), ids=ODD_FILES)
def test_an_odd_last_run_file_names_no_code(hub, raw):  # noqa: F811
    (ce.campus_dir(hub) / ce.SETTINGS_FILE).write_bytes(raw)
    code = _readers(hub)
    assert (code["id"], code["source"]) == (ce.DEFAULTS["profile"], "default")


@pytest.mark.parametrize(
    "raw",
    [
        ("a: " + "[" * 5_000 + "]" * 5_000).encode(),
        b"title: \xff\xfe",
        b"title: x\nk: " + b"9" * 5_000,
    ],
    ids=["very-deep", "not-utf-8", "long-number"],
)
def test_an_odd_profile_file_set_as_the_code_is_missing(hub, raw):  # noqa: F811
    _publish(hub, "own_code")
    gcs.put(hub, "own_code")
    (ce.grid_codes_dir(hub) / "own_code.yaml").write_bytes(raw)
    code = _readers(hub)
    assert (code["id"], code["source"], code["missing"]) == ("own_code", "set", True)


def test_a_published_profile_resolves_with_its_title_and_process(hub):  # noqa: F811
    _publish(hub, "ksa", title="SAGC test profile", process="trgc")
    code = gcs.put(hub, "ksa")
    assert code == {
        "id": "ksa",
        "title": "SAGC test profile",
        "source": "set",
        "missing": False,
        "unreadable": None,
        "process": "trgc",
        "trgc": True,
    }


# ── G4-2: a stored id that no longer loads ──────────────────────────────────


def test_a_stored_id_that_no_longer_loads_is_named_missing_never_replaced(hub):  # noqa: F811
    path = _publish(hub, "ksa", title="SAGC test profile")
    _last_run(hub, "us_ieee2800_nerc")
    gcs.put(hub, "ksa")
    path.unlink()
    code = gcs.resolve(hub)
    assert code == {
        "id": "ksa",
        "title": "ksa",
        "source": "set",
        "missing": True,
        "unreadable": None,
        "process": None,
        "trgc": False,
    }
    # The scorecard names it and does not evaluate against another code.
    with pytest.raises(Exception) as exc:
        G.grid_readiness_for(hub)
    assert getattr(exc.value, "status_code", None) == 422
    assert (
        exc.value.detail["error_kind"] == "unknown_grid_code_profile"
        and "grid code ksa is not found" in exc.value.detail["message"]
    )
    # PUT can set it again once it is back, and set another meanwhile.
    assert gcs.put(hub, "generic_assumed")["missing"] is False
    _publish(hub, "ksa", title="SAGC test profile")
    assert gcs.put(hub, "ksa")["missing"] is False


# ── PUT ─────────────────────────────────────────────────────────────────────


def test_put_refuses_an_unknown_id_and_writes_nothing(hub):  # noqa: F811
    with pytest.raises(
        gcs.UnknownProfile, match="Unknown grid-code profile nope; known: "
    ):
        gcs.put(hub, "nope")
    assert not _setting_file(hub).exists()


def test_put_of_the_id_already_stored_writes_nothing(hub):  # noqa: F811
    gcs.put(hub, "generic_assumed")
    path = _setting_file(hub)
    before = path.stat().st_mtime_ns
    path.write_text(path.read_text())  # same bytes, new mtime marker below
    import os

    os.utime(path, ns=(1, 1))
    gcs.put(hub, "generic_assumed")
    assert path.stat().st_mtime_ns == 1 and before != 1


# ── G4-5: no read path writes the file ──────────────────────────────────────


def test_reads_write_no_setting_file(hub):  # noqa: F811
    _last_run(hub, "generic_assumed")
    gcs.resolve(hub)
    G.grid_readiness_for(hub, source="saved")
    ce.get_state(hub)
    assert not _setting_file(hub).exists()


def test_with_nothing_stored_the_scorecard_uses_the_last_run_as_before(hub):  # noqa: F811
    _last_run(hub, "generic_assumed")
    assert (
        G.grid_readiness_for(hub, source="saved")["profile"]["id"] == "generic_assumed"
    )


def test_the_scorecard_follows_the_stored_setting(hub):  # noqa: F811
    _last_run(hub, "generic_assumed")
    gcs.put(hub, "us_ieee2800_nerc")
    assert (
        G.grid_readiness_for(hub, source="saved")["profile"]["id"] == "us_ieee2800_nerc"
    )


# ── the campus run is held to the stored setting ────────────────────────────


def test_the_run_settings_take_the_stored_code_and_refuse_another(hub):  # noqa: F811
    known = ce.profiles(hub)
    # None stored: the request's profile (else the default) stands, as before.
    assert (
        ce._settings({"profile": "generic_assumed"}, known, hub)["profile"]
        == "generic_assumed"
    )
    assert ce._settings({}, known, hub)["profile"] == ce.DEFAULTS["profile"]
    gcs.put(hub, "us_ieee2800_nerc")
    assert ce._settings({}, known, hub)["profile"] == "us_ieee2800_nerc"
    assert (
        ce._settings({"profile": "us_ieee2800_nerc"}, known, hub)["profile"]
        == "us_ieee2800_nerc"
    )
    with pytest.raises(Exception) as exc:
        ce._settings({"profile": "generic_assumed"}, known, hub)
    assert exc.value.status_code == 422
    assert exc.value.detail["error_kind"] == "grid_code_is_project_setting"
    assert "Change the grid code in Connection" in exc.value.detail["message"]


# ── G4-3: a changed setting makes the campus study read as changed ──────────


def test_setting_another_code_than_the_run_used_marks_the_study_changed(hub):  # noqa: F811
    ce.draft(hub)
    ce.run(hub, {**SETTINGS, "profile": "generic_assumed"})
    d = ce.campus_dir(hub)
    assert ce.get_state(hub)["grid_code_changed"] is False
    gcs.put(hub, "generic_assumed")  # the code the run used: not changed
    assert ce._grid_code_changed(hub, d) is False
    gcs.put(hub, "us_ieee2800_nerc")
    assert ce.get_state(hub)["grid_code_changed"] is True
    gcs.put(hub, "generic_assumed")  # back: not changed again
    assert ce._grid_code_changed(hub, d) is False


def test_a_change_to_process_alone_is_not_a_changed_grid_code(hub):  # noqa: F811
    _publish(hub, "ksa", title="SAGC test profile")
    before = ce.profile_fingerprint(hub, "ksa")
    _publish(hub, "ksa", title="SAGC test profile", process="trgc")
    assert ce.profile_fingerprint(hub, "ksa") == before


# ── G4-4: the study-chain basis ─────────────────────────────────────────────


def _basis_project(hub):  # noqa: F811
    import shutil
    from pathlib import Path

    pdir = project_registry.project_dir(hub)
    templates = (
        Path(__file__).resolve().parents[1] / "project_templates" / "eh_datacenter"
    )
    for name in ("eh_template.json", "solver_config.json"):
        shutil.copy(templates / name, pdir / name)
    return pdir


SIXTY_HZ = [
    {
        "id": "frequency_ranges",
        "requirement": "Stay connected over the frequency ranges",
        "value": "59.4-60.6 Hz unlimited",
        "clause": "Test code §2",
        "source": "code",
        "applies_to": "facility",
    }
]


def test_the_basis_frequency_band_follows_only_a_set_code_that_states_one(hub):  # noqa: F811
    from services import study_chain

    pdir = _basis_project(hub)
    default = study_chain.study_basis(pdir)
    assert default["problem"] is None
    assert default["basis"]["criteria"]["frequency_band"]["value"] == [49.0, 51.0]
    # The last run alone does not move it: the basis keeps FREQUENCY_PROFILE (byte-identity, on purpose).
    _last_run(hub, "us_ieee2800_nerc")
    assert study_chain.study_basis(pdir) == default
    # A set code that states no band in the form read: the EU band, as an assumed choice that says so.
    gcs.put(hub, "us_ieee2800_nerc")
    band = study_chain.study_basis(pdir)["basis"]["criteria"]["frequency_band"]
    assert (
        band["value"] == [49.0, 51.0]
        and band["source"] == "user_choice"
        and "cite" not in band
    )
    assert band["note"] == (
        "US: IEEE 2800-2022 (on-site IBR) and NERC PRC-029-1 / PRC-024-3, with the site's own range "
        "assumed states no continuous frequency band; the band is EU RfG (2016/631) and DCC "
        "(2016/1388), Continental Europe's (assumed)."
    )
    # A set code that states one: its band, citing it.
    _publish(hub, "ksa", title="SAGC test profile", dynamic_requirements=SIXTY_HZ)
    gcs.put(hub, "ksa")
    band = study_chain.study_basis(pdir)["basis"]["criteria"]["frequency_band"]
    assert (
        band["value"] == [59.4, 60.6]
        and band["cite"] == "SAGC test profile: Test code §2"
    )


def test_the_basis_names_a_build_without_the_engine(hub, monkeypatch):  # noqa: F811
    from services import campus_electrical_service as ce
    from services import study_chain

    pdir = _basis_project(hub)
    gcs.put(hub, "us_ieee2800_nerc")
    monkeypatch.setattr(ce, "CAMPUS_AVAILABLE", False)
    got = study_chain.study_basis(pdir)
    assert got["basis"] is None
    assert "the grid-code profiles need the grid study engine" in got["problem"]


def test_the_basis_names_a_set_code_that_no_longer_loads(hub):  # noqa: F811
    from services import study_chain

    pdir = _basis_project(hub)
    path = _publish(hub, "ksa", title="SAGC test profile")
    gcs.put(hub, "ksa")
    path.unlink()
    state = study_chain.study_basis(pdir)
    assert state["basis"] is None and "grid code ksa is not found" in state["problem"]


# ── DC-COH-D3: the basis's grid limits follow the set code ──────────────────


def _code_limit(value, clause):
    return {"value": value, "clause": clause, "source": "code"}


def _stage(pdir, stage):
    from services import study_chain
    from services.study_chain import NetworkProbe

    states = study_chain.chain_state(pdir, NetworkProbe("net-a", None))["stages"]
    return {s["stage"]: s for s in states}[stage]


def test_switching_the_code_moves_the_basis_limits_refuses_overrides_and_stales_a_judge(
    hub,  # noqa: F811
):
    from services import study_chain
    from services.study_chain import basis as B

    pdir = _basis_project(hub)
    # Before a code is set, the PQ limits are the basis's own: overridable and stored.
    study_chain.override_criterion(pdir, "pst", 0.7, "site-specific allocation")
    study_chain.record_stage(pdir, "inputs")
    study_chain.record_stage(
        pdir, "load", criteria=B.STAGE_CRITERIA["load"], network_fingerprint="net-a"
    )
    load = _stage(pdir, "load")
    assert load["freshness"] == "fresh"
    assert study_chain.study_basis(pdir)["held_by_grid_code"] == {}

    band = {
        "kv_min": 0.0,
        "kv_max": 1000.0,
        "v_min": 0.9,
        "v_max": 1.118,
        "clause": "Test code §3",
        "source": "code",
    }
    _publish(
        hub,
        "ksa",
        title="SAGC test profile",
        pst_limit=_code_limit(0.6, "Test code §4"),
        voltage_bands=[band],
        dynamic_requirements=SIXTY_HZ,
    )
    gcs.put(hub, "ksa")
    view = study_chain.study_basis(pdir)
    criteria = view["basis"]["criteria"]
    assert criteria["pst"] == {
        "value": 0.6,
        "unit": "Pst",
        "pass_rule": "<=",
        "source": "code",
        "cite": "SAGC test profile: Test code §4",
    }
    # A limit the profile assumes stays assumed, and its note names the profile (C13b-3).
    assert criteria["thd"]["source"] == "user_choice"
    assert criteria["thd"]["note"].startswith("SAGC test profile: Generic placeholder")
    assert criteria["voltage_band"]["value"] == [0.9, 1.118]
    assert criteria["frequency_band"]["value"] == [59.4, 60.6]
    assert view["held_by_grid_code"] == {
        cid: "SAGC test profile"
        for cid in ("frequency_band", "pst", "thd", "voltage_band")
    }
    assert "pst" not in view["overridden"]
    # The user's own value is set aside, not deleted (C13b-4).
    assert view["set_aside"] == {
        "pst": {
            "value": 0.7,
            "unit": "Pst",
            "pass_rule": "<=",
            "source": "user_choice",
            "note": "site-specific allocation",
        }
    }
    # The stage that judged Pst against 0.7 is out of date.
    assert _stage(pdir, "load")["status"] == "out_of_date"
    # An override or a reset of a held criterion names the profile field; nothing is stored.
    refusal = (
        "Pst flicker limit: set by the grid code SAGC test profile. "
        "Change the grid code in Grid connection, not the study basis."
    )
    with pytest.raises(B.BasisError) as exc:
        study_chain.override_criterion(pdir, "pst", 0.5, "tighter")
    assert str(exc.value) == refusal
    with pytest.raises(B.BasisError) as exc:
        study_chain.reset_criterion(pdir, "pst")
    assert str(exc.value) == refusal
    # A criterion the code does not state (unbalance) stays overridable.
    study_chain.override_criterion(pdir, "unbalance", 1.5, "site study")
    assert (
        study_chain.study_basis(pdir)["basis"]["criteria"]["unbalance"]["value"] == 1.5
    )
    # A code that states none of them: the stored basis stands again, overrides and all,
    # and a stage that judged the code's Pst is out of date (C13b-5).
    study_chain.record_stage(
        pdir, "load", criteria=B.STAGE_CRITERIA["load"], network_fingerprint="net-a"
    )
    assert _stage(pdir, "load")["freshness"] == "fresh"
    gcs.put(hub, "us_ieee2800_nerc")
    view = study_chain.study_basis(pdir)
    assert view["held_by_grid_code"] == {} and view["set_aside"] == {}
    assert view["basis"]["criteria"]["pst"]["value"] == 0.7
    assert view["basis"]["criteria"]["thd"]["value"] == 3.0
    assert _stage(pdir, "load")["status"] == "out_of_date"


def test_a_first_write_under_a_set_code_never_stores_the_codes_band(hub):  # noqa: F811
    """GK A C13b-4 (review): the basis's own copy is never the code's limit, so
    a code that no longer states the band reads the template's, never the old
    code's cited band, and nothing is listed as the user's."""
    from services import study_chain

    pdir = _basis_project(hub)
    _publish(hub, "ksa", title="SAGC test profile", dynamic_requirements=SIXTY_HZ)
    gcs.put(hub, "ksa")
    study_chain.override_criterion(pdir, "unbalance", 1.5, "site study")  # first write
    view = study_chain.study_basis(pdir)
    assert view["basis"]["criteria"]["frequency_band"]["value"] == [59.4, 60.6]
    assert view["set_aside"] == {}
    gcs.put(hub, "us_ieee2800_nerc")
    view = study_chain.study_basis(pdir)
    band = view["basis"]["criteria"]["frequency_band"]
    assert band["value"] == [49.0, 51.0] and "SAGC" not in str(band)
    # It reads as the default does under that code (GRID-04): assumed, saying the code states none.
    assert (
        band["source"] == "user_choice"
        and "states no continuous frequency band" in band["note"]
    )
    assert view["overridden"] == ["unbalance"]


def test_a_code_without_a_band_still_holds_what_it_states_on_a_stored_basis(hub):  # noqa: F811
    """A stored basis under a code that states Pst but no frequency band: Pst
    is the code's, the band the template's (assumed), the user's Pst set aside."""
    from services import study_chain

    pdir = _basis_project(hub)
    study_chain.override_criterion(pdir, "pst", 0.7, "site allocation")
    _publish(
        hub,
        "ksa",
        title="SAGC test profile",
        pst_limit=_code_limit(0.6, "Test code §4"),
    )
    gcs.put(hub, "ksa")
    view = study_chain.study_basis(pdir)
    criteria = view["basis"]["criteria"]
    assert criteria["pst"]["value"] == 0.6 and criteria["pst"]["source"] == "code"
    assert criteria["frequency_band"]["source"] == "user_choice"
    assert view["set_aside"]["pst"]["value"] == 0.7


def test_a_set_code_that_cannot_be_read_refuses_what_it_would_hold(hub):  # noqa: F811
    """C13b-1: no reader and no write falls back past a set code that cannot be read."""
    from services import study_chain

    pdir = _basis_project(hub)
    path = _publish(hub, "ksa", title="SAGC test profile")
    gcs.put(hub, "ksa")
    good = path.read_text()
    path.write_text("voltage_bands: [")  # corrupt
    # No basis stored: the default cannot be built, and says why.
    state = study_chain.study_basis(pdir)
    assert state["basis"] is None and "grid code ksa" in state["problem"]
    path.write_text(good)
    study_chain.override_criterion(
        pdir, "poc_ramp", 5.0, "connection offer"
    )  # a stored basis
    path.write_text("voltage_bands: [")
    state = study_chain.study_basis(pdir)
    assert state["basis"] is None and "grid code ksa" in state["problem"]
    before = (pdir / "metadata.json").read_bytes()
    for write in (
        lambda: study_chain.override_criterion(pdir, "pst", 0.5, "tighter"),
        lambda: study_chain.reset_criterion(pdir, "pst"),
    ):
        with pytest.raises(study_chain.StudyChainStoreError, match="grid code ksa"):
            write()
    assert (pdir / "metadata.json").read_bytes() == before


def test_a_code_set_after_the_routes_early_gate_is_still_refused_at_the_write(
    hub,  # noqa: F811
    monkeypatch,
):
    """C13b-2: the write resolves what the code holds under the metadata lock;
    the early gate is a courtesy."""
    from services import study_chain
    from services.study_chain import basis as B

    pdir = _basis_project(hub)
    _publish(
        hub,
        "ksa",
        title="SAGC test profile",
        pst_limit=_code_limit(0.6, "Test code §4"),
    )
    real = study_chain.held_by_grid_code
    calls = []

    def held_after_the_gate(project_dir):
        calls.append(project_dir)
        if len(calls) == 1:  # the early gate reads no code; the code is set right after
            gcs.put(hub, "ksa")
            return {}
        return real(project_dir)

    monkeypatch.setattr(study_chain, "held_by_grid_code", held_after_the_gate)
    assert study_chain.held_for(pdir, "pst") == {}
    with pytest.raises(B.BasisError, match="set by the grid code SAGC test profile"):
        study_chain.override_criterion(pdir, "pst", 0.5, "tighter")


# ── the routes ──────────────────────────────────────────────────────────────


def test_the_routes_read_and_set_the_code(client, _auth_db, seeded_identity):
    from db.models import User

    _engine, session_local = _auth_db
    with session_local() as db:
        project_registry.create_root(
            db, db.get(User, seeded_identity["user_id"]), "Code Hub"
        )
    base = "/api/campus-electrical/Code Hub/grid-code-setting"
    got = client.get(base)
    assert got.status_code == 200, got.text
    assert got.json()["source"] == "default"
    bad = client.put(base, json={"profile": "nope"})
    assert (
        bad.status_code == 422
        and bad.json()["detail"]["error_kind"] == "unknown_grid_code_profile"
    )
    ok = client.put(base, json={"profile": "us_ieee2800_nerc"})
    assert (
        ok.status_code == 200
        and ok.json()["source"] == "set"
        and ok.json()["id"] == "us_ieee2800_nerc"
    )
    assert client.get(base).json() == ok.json()
    assert client.put(base, json={}).status_code == 422


# ── G4-6: a published profile's process key is checked when it is saved and published ──


def test_a_draft_with_a_bad_process_is_refused_and_a_good_one_publishes(hub):  # noqa: F811
    from fastapi import HTTPException

    from services import campus_grid_code_service as gc

    gc.new_draft(hub, "mine")
    profile = yaml.safe_load(gc.get_draft(hub, "mine")["yaml"])
    with pytest.raises(HTTPException) as exc:
        gc.save_draft(
            hub, "mine", yaml.safe_dump({**profile, "process": "rfg"}, sort_keys=False)
        )
    assert exc.value.status_code == 422 and "process must be one of ['trgc']" in str(
        exc.value.detail
    )
    gc.save_draft(
        hub, "mine", yaml.safe_dump({**profile, "process": "trgc"}, sort_keys=False)
    )
    gc.publish(hub, "mine")
    assert gcs.put(hub, "mine")["trgc"] is True


def test_a_run_body_that_names_no_code_takes_the_stored_one(hub):  # noqa: F811
    """The route's model leaves ``profile`` None when the client omits it, so a set code is not refused."""
    from routers.campus_electrical import RunSettings

    known = ce.profiles(hub)
    assert (
        ce._settings(RunSettings().model_dump(), known, hub)["profile"]
        == ce.DEFAULTS["profile"]
    )
    gcs.put(hub, "us_ieee2800_nerc")
    assert (
        ce._settings(RunSettings(k=3).model_dump(), known, hub)["profile"]
        == "us_ieee2800_nerc"
    )


def test_the_setting_file_is_readable_like_its_siblings(hub):  # noqa: F811
    gcs.put(hub, "generic_assumed")
    assert _setting_file(hub).stat().st_mode & 0o777 == 0o644


# ── GK A: the run freeze and the island-cuts rerun follow a set code ────────


def test_the_run_freeze_holds_to_a_set_code_in_every_branch(hub):  # noqa: F811
    from services import run_actions

    _publish(hub, "mine", title="Mine")
    assert run_actions.choose(hub)["id"] == "mine"  # one published, none set: that one
    gcs.put(hub, "us_ieee2800_nerc")  # set to a code not published
    with pytest.raises(run_actions.FreezeError) as exc:
        run_actions.choose(hub)
    assert exc.value.state == "not_published" and "us_ieee2800_nerc" in str(exc.value)
    _publish(hub, "other", title="Other")
    gcs.put(hub, "other")  # two published: the set one
    assert run_actions.choose(hub)["id"] == "other"
    _setting_file(hub).write_text("{bad")
    with pytest.raises(run_actions.FreezeError) as exc:
        run_actions.choose(hub)
    assert exc.value.state == "setting_unreadable"


def test_the_island_cuts_refuse_before_starting_when_the_code_changed_since_the_run(
    hub,  # noqa: F811
    monkeypatch,
):
    from fastapi import HTTPException

    from services import campus_island_cuts as cuts

    pdir = project_registry.project_dir(hub)
    (pdir / "solver_config.json").write_text(json.dumps({"island_constraints": True}))
    _last_run(hub, "generic_assumed")
    monkeypatch.setattr(
        cuts, "_new_cuts", lambda *a: pytest.fail("reached past the grid-code check")
    )
    gcs.put(hub, "us_ieee2800_nerc")
    with pytest.raises(HTTPException) as exc:
        cuts.start_apply_job(hub, None)
    assert (
        exc.value.status_code == 422
        and exc.value.detail["error_kind"] == "grid_code_is_project_setting"
    )
    assert (
        "The last campus study ran on Generic assumed limits"
        in exc.value.detail["message"]
    )
