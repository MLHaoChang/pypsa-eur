"""
P15 — Class-C authoring: shipped profile packs + the pack listing route.

Before P15 ``profile_pack`` ids resolved against ``tests/fixtures/`` — shipped
code read from the test tree, so a frozen build (which never bundles tests)
could not resolve a single pack. The packs now live in ``backend/data/``,
the spec ships that directory, and the bundle check expects it.
"""
from __future__ import annotations

import json
import pathlib
import sys

from services.adequacy import stress as ST

BACKEND = pathlib.Path(__file__).resolve().parents[1]
DATA = BACKEND / "data" / "eh_class_c"
SPEC = BACKEND.parent / "pypsa-gui.spec"


def test_profile_packs_resolve_from_the_shipped_data_dir():
    assert ST.PROFILE_PACK_DIR == DATA
    assert "tests" not in ST.PROFILE_PACK_DIR.parts
    pack = ST.load_synthetic_profile_pack("synth_dunkelflaute")
    assert pack["kind"] == "profiles"
    assert (DATA / "synth_dunkelflaute.json").is_file()
    assert not (BACKEND / "tests" / "fixtures" / "eh_class_c").exists()


def test_list_profile_packs_summarises_every_pack():
    packs = ST.list_profile_packs()
    ids = [p["id"] for p in packs]
    assert ids == sorted(ids)
    assert {"synth_dunkelflaute", "synth_mild_snap"} <= set(ids)
    snap = next(p for p in packs if p["id"] == "synth_mild_snap")
    assert snap == {
        "id": "synth_mild_snap",
        "name": "Synthetic mild cold snap (2h)",
        "frequency_per_year": 0.2,
        "snapshots": 2,
        "loads": ["l"],
        "generators": ["wind1"],
        "provenance": "synthetic_fixture_v1",
    }


def test_a_broken_pack_is_listed_with_its_error_not_hidden(tmp_path, monkeypatch):
    (tmp_path / "ok_pack.json").write_text(json.dumps(
        {"name": "ok", "loads_p_set": {"l": [1.0]}}))
    (tmp_path / "bad_pack.json").write_text("{not json")
    (tmp_path / "Not-An-Id.json").write_text("{}")
    monkeypatch.setattr(ST, "PROFILE_PACK_DIR", tmp_path)
    packs = {p["id"]: p for p in ST.list_profile_packs()}
    assert set(packs) == {"ok_pack", "bad_pack"}
    assert packs["ok_pack"]["snapshots"] == 1
    assert "unreadable" in packs["bad_pack"]["error"]


def test_the_spec_ships_the_profile_pack_dir():
    text = SPEC.read_text(encoding="utf-8")
    assert '(str(BACKEND / "data" / "eh_class_c"), "data/eh_class_c")' in text


def test_the_bundle_check_expects_a_profile_pack():
    sys.path.insert(0, str(BACKEND / "smoke"))
    try:
        import check_bundle
    finally:
        sys.path.pop(0)
    assert "synth_dunkelflaute.json" in check_bundle.EXPECTED


def test_the_frozen_layout_resolves_the_same_relative_path():
    """Under PyInstaller ``pathex=[BACKEND]`` puts ``services/`` at the bundle
    root, so ``parents[2]`` of stress.py is that root and ``data/eh_class_c``
    must be where the spec writes it."""
    rel = ST.PROFILE_PACK_DIR.relative_to(
        pathlib.Path(ST.__file__).resolve().parents[2])
    assert rel.as_posix() == "data/eh_class_c"


def test_profile_packs_route(client, install_network, tmp_projects_dir):
    from tests.test_adequacy_http import _network
    install_network(_network(), name="PP1")
    client.post("/api/projects/PP1", params={"force": True, "rebind": True})
    r = client.get("/api/projects/PP1/stress_profile_packs")
    assert r.status_code == 200, r.text
    ids = [p["id"] for p in r.json()["packs"]]
    assert "synth_dunkelflaute" in ids
    # A scenario naming a shipped pack saves; an unknown pack is a 422 whose
    # message the editor shows verbatim.
    sc = {"id": "df", "kind": "profiles", "frequency_per_year": 0.1,
          "profile_pack": "synth_dunkelflaute"}
    assert client.put("/api/projects/PP1/stress_scenarios",
                      json={"scenarios": [sc]}).status_code == 200
    r = client.put("/api/projects/PP1/stress_scenarios",
                   json={"scenarios": [sc | {"profile_pack": "nope"}]})
    assert r.status_code == 422
    assert "unknown synthetic profile_pack 'nope'" in r.json()["detail"]


# ── parametric multipliers: an explicit 0 is a value, not "unset" ───────────


import pytest  # noqa: E402


def test_zero_availability_multiplier_is_applied_not_read_as_one():
    """[0, 1.5] allows 0 — a full renewables drought. `x or 1.0` read it as
    1.0, so the scenario ran with NO stress at all."""
    from tests.test_energy_hub_class_c_profiles import _network_with_wind

    sc = {"id": "df0", "kind": "parametric", "frequency_per_year": 0.1,
          "renewable_availability_multiplier": 0.0}
    ST._validate([sc])
    n = _network_with_wind()
    undo = ST._parametric_mutate(sc)(n)
    assert n.generators_t.p_max_pu["wind1"].tolist() == [0.0, 0.0]
    undo()
    assert n.generators_t.p_max_pu["wind1"].tolist() == [1.0, 1.0]


@pytest.mark.parametrize("field,value,needle", [
    ("electrical_load_multiplier", 0, "load multiplier 0 outside"),
    ("electrical_load_multiplier", "abc", "must be a number"),
    ("renewable_availability_multiplier", "abc", "must be a number"),
    ("renewable_availability_multiplier", float("nan"), "outside"),
])
def test_bad_multipliers_are_validation_errors(field, value, needle):
    sc = {"id": "x", "kind": "parametric", "frequency_per_year": 0.1,
          field: value}
    with pytest.raises(ST.StressValidationError, match=needle):
        ST._validate([sc])


def test_absent_or_null_multiplier_means_one():
    sc = {"id": "x", "kind": "parametric", "frequency_per_year": 0.1,
          "electrical_load_multiplier": None}
    ST._validate([sc])
    assert ST._multipliers(sc) == (1.0, 1.0)


def test_non_object_scenario_is_a_422_not_a_500(client, install_network,
                                                tmp_projects_dir):
    from tests.test_adequacy_http import _network
    install_network(_network(), name="PP2")
    client.post("/api/projects/PP2", params={"force": True, "rebind": True})
    for bad in (["not-a-dict"], [{"id": "a", "kind": "parametric",
                                  "frequency_per_year": 0.1,
                                  "electrical_load_multiplier": "abc"}]):
        r = client.put("/api/projects/PP2/stress_scenarios",
                       json={"scenarios": bad})
        assert r.status_code == 422, r.text


# ── P15 gate follow-ups ─────────────────────────────────────────────────────


def _check_bundle():
    sys.path.insert(0, str(BACKEND / "smoke"))
    try:
        import check_bundle
    finally:
        sys.path.pop(0)
    return check_bundle


def test_bundle_check_requires_the_pack_at_the_frozen_root(tmp_path):
    cb = _check_bundle()
    root = tmp_path / "Contents" / "Frameworks"
    root.mkdir(parents=True)
    (root / "alembic.ini").write_text("")
    wrong = root / "eh_class_c"                      # right name, wrong place
    wrong.mkdir()
    (wrong / "synth_dunkelflaute.json").write_text("{}")
    assert any("data/eh_class_c" in m for m in cb.check_rooted(tmp_path))
    right = root / "data" / "eh_class_c"
    right.mkdir(parents=True)
    (right / "synth_dunkelflaute.json").write_text("{}")
    guides = root / "data" / "guides"                # the P21 guide is rooted too
    guides.mkdir(parents=True)
    (guides / "eh_fmea_guide.json").write_text("{}")
    # The P19 EH templates are loaded by file path from the root too (N8).
    assert any("project_templates/eh_templates.py" in m
               for m in cb.check_rooted(tmp_path))
    templates = root / "project_templates"
    templates.mkdir()
    (templates / "eh_templates.py").write_text("")
    # A template's price series are minted by path at create (IPP ticket 02).
    (templates / "eh_ipp_hybrid" / "price_series").mkdir(parents=True)
    (templates / "eh_ipp_hybrid" / "price_series" / "meta.json").write_text("{}")
    # The generic defaults pack is read `__file__`-relative too (IC U1 a).
    for version in ("2026-10-05", "2026-10-07", "2026-10-13", "2026-10-20",     # one manifest per version (IC G1, S3)
                    "2026-10-21+ca_federal", "2026-10-21+uk", "2026-10-21+us_federal",   # GS-2 regional
                    "2026-10-22", "2026-10-22+ca_federal", "2026-10-22+uk",   # GS-2b typed cost units
                    "2026-10-22+us_federal",
                    "2026-10-23",                                            # campus-IC 03A
                    "2026-10-24",                                            # refinery gap 2
                    "2026-10-25",                                            # MONEY-YEAR-1 relabel
                    "2026-10-26", "2026-10-26+ca_federal", "2026-10-26+uk",   # money-year 01
                    "2026-10-26+us_federal",
                    "2026-12-20+ca_federal", "2026-12-20+uk", "2026-12-20+us_federal",   # LG-18
                    "2026-10-30",                                            # AS-02 split storage
                    "2026-11-06",                                            # campus 220/110 kV
                    "2026-11-07",                                            # DC-05 power architecture
                    "2026-11-10",                                            # DC BC 02 cost defaults
                    "2026-11-13",                                            # CLG 03 220/110 kV losses
                    "2026-12-03",                                            # DC chain 02 CCGT
                    "2026-12-04",                                            # DC chain 42 SCGT
                    "2026-12-07",                                            # DC chain 03 fuel cell
                    "2026-12-13",                                            # DC coherence 19b IT hardware
                    "2026-12-18",                                            # DC review 08 harmonic filter
                    "2026-12-19",                                            # LG-05 PR2 cable r_basis
                    "2026-12-22",                                            # integrated design 27 110/33 kV
                    "2026-12-24",                                            # integrated design 06 33/11 kV prices
                    "2026-12-25",                                            # E5-31 gas engine
                    "2026-12-26"):                                           # E6-10 rated current of a bay
        pack = root / "services" / "library" / "defaults_pack" / "versions" / version
        pack.mkdir(parents=True)
        (pack / "manifest.json").write_text("{}")
    # The EU cost references (GS-EU) are read `__file__`-relative beside their module.
    refs = root / "services" / "library" / "reference_data"
    refs.mkdir(parents=True)
    (refs / "eu-dea-2026-08.json").write_text("{}")
    (refs / "eu-dea-2026-08-h2-lifecycle.json").write_text("{}")   # LG-07
    (refs / "eu-dea-2026-08-storage-battery.json").write_text("{}")   # LG-06
    # The shipped common Library items (GS-EU P2d) sit beside `common.py` the same way.
    tariffs = root / "services" / "library" / "common_items" / "tariff"
    tariffs.mkdir(parents=True)
    for name in ("nl-tennet-2026-ehs.json", "nl-tennet-2026-hs.json"):
        (tariffs / name).write_text("{}")
    # The shipped PPA contract defaults (SCU06 S2a) are probed the same way.
    contracts = root / "services" / "library" / "common_items" / "contract"
    contracts.mkdir(parents=True)
    (contracts / "eu-ppa-pay-as-produced.json").write_text("{}")
    # The chat harness's Markdown (prompts, workflows, skills) is read
    # `__file__`-relative from the package too (chat harness issue 10).
    assert any("harness/prompts/base_identity.md" in m
               for m in cb.check_rooted(tmp_path))
    for rel in ("harness/prompts/base_identity.md",
                "harness/workflows/hub-design.md",
                "harness/skills/grill/SKILL.md"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("")
    assert cb.check_rooted(tmp_path) == []


def test_a_directory_named_like_a_pack_does_not_recurse(tmp_path, monkeypatch):
    (tmp_path / "dir_pack.json").mkdir()
    (tmp_path / "ok.json").write_text(json.dumps({"loads_p_set": {"l": [1]}}))
    monkeypatch.setattr(ST, "PROFILE_PACK_DIR", tmp_path)
    assert [p["id"] for p in ST.list_profile_packs()] == ["ok"]
    with pytest.raises(ST.StressValidationError, match="unknown"):
        ST.load_synthetic_profile_pack("dir_pack")


@pytest.mark.parametrize("patch,needle", [
    ({"id": 123}, "must match"),
    ({"id": "abc\n"}, "must match"),
    ({"frequency_per_year": True}, "frequency_per_year"),
])
def test_ids_are_strings_and_frequency_is_not_a_bool(patch, needle):
    sc = {"id": "x", "kind": "parametric", "frequency_per_year": 0.1, **patch}
    with pytest.raises(ST.StressValidationError, match=needle):
        ST._validate([sc])


@pytest.mark.parametrize("content,needle", [
    ("{not json", "unreadable"),
    (json.dumps({"__schema__": 2, "scenarios": []}), "schema 2"),
    (json.dumps([1, 2]), "not a JSON object"),
])
def test_an_unreadable_registry_is_reported_not_read_as_empty(
        tmp_path, content, needle):
    (tmp_path / ST.SIDECAR_NAME).write_text(content)
    scenarios, error = ST.load_scenarios_checked(tmp_path)
    assert scenarios == [] and needle in error
    assert ST.load_scenarios(tmp_path) == []          # sweep reader unchanged


def test_payloads_the_editor_builds_are_accepted(client, install_network,
                                                 tmp_projects_dir):
    """Contract: the exact shapes StressScenarioEditor.scenarioFrom emits
    (see StressScenarioEditor.test.tsx) save through the real PUT."""
    from tests.test_adequacy_http import _network
    install_network(_network(), name="PP3")
    client.post("/api/projects/PP3", params={"force": True, "rebind": True})
    editor_payload = [
        {"id": "drought", "kind": "parametric", "frequency_per_year": 0.2,
         "electrical_load_multiplier": 1, "renewable_availability_multiplier": 0},
        {"id": "df", "kind": "profiles", "frequency_per_year": 0.05,
         "profile_pack": "synth_dunkelflaute"},
        {"id": "stub", "kind": "profiles", "frequency_per_year": 0.1},
        {"id": "inline_df", "kind": "profiles", "frequency_per_year": 0.3,
         "loads_p_set": {"l": [130, 130]}, "provenance": "hand-made"},
    ]
    r = client.put("/api/projects/PP3/stress_scenarios",
                   json={"scenarios": editor_payload})
    assert r.status_code == 200, r.text
    body = client.get("/api/projects/PP3/stress_scenarios").json()
    assert body == {"scenarios": editor_payload, "error": None}
