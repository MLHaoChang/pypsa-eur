# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The kind of each campus load, from the site's facts to the draft, the run and the case listing (package G, G2).

A kind the app knows is written with the source ``template``, never ``user``; a kind in the file always wins; a file
without one is read with the site's kinds and never rewritten.
"""

import json

import pytest
import yaml

from services import campus_electrical_service as ce
from services import campus_island_cuts as cic
from services import project_registry
from services.template_marker import MARKER_FILE
from tests import test_campus_electrical_service as _ces
from tests import test_site_facts as _facts
from tests.test_campus_island_hours_run import _island_campus, _run
from tests.test_campus_island_tables import _sidecar

hub, user_and_db = _ces.hub, _ces.user_and_db
IT = {"value": "it", "source": "template"}


def _site(project, *loads):
    """The project's own marker, stating ``loads`` as (component, name, kind)."""
    rows = [{"component": c, "name": n, "kind": k} for c, n, k in loads]
    (project_registry.project_dir(project) / MARKER_FILE).write_text(
        json.dumps({"id": "none_shipped", "site": {"loads": rows}})
    )


def _file(project):
    return ce.campus_dir(project) / ce.CAMPUS_FILE


def _units(project):
    return yaml.safe_load(_file(project).read_text())["campus"]["units"]


def _loads(units):
    return {u: s for u, s in units.items() if s["kind"] == "load"}


# --- the draft --------------------------------------------------------------------------


def test_a_draft_writes_the_sites_kind_as_the_templates_and_nothing_else(hub):
    plain = yaml.safe_load(ce.planned_draft(hub)[0])["campus"]
    _site(hub, ("Load", "dc_load", "it"))
    drafted = yaml.safe_load(ce.planned_draft(hub)[0])["campus"]
    (uid,) = _loads(drafted["units"])
    assert drafted["units"][uid].pop("load_kind") == IT
    assert plain["units"][uid]["pf"] == {"value": 0.95, "source": "assumed"}
    plain["units"][uid]["pf"]["value"] = (
        0.98  # the default power factor follows the kind (LOAD-PF-1)
    )
    assert (
        drafted == plain
    )  # one key more on the load, every other byte is gridspine's draft


@pytest.mark.parametrize(
    "loads", [None, [], [("Link", "dc_load", "it")], [("Load", "other", "it")]]
)
def test_a_load_the_site_does_not_know_is_drafted_without_the_key(hub, loads):
    if loads is not None:
        _site(hub, *loads)
    ce.draft(hub)
    assert all("load_kind" not in u for u in _units(hub).values())
    ce.cs.check_campus(yaml.safe_load(_file(hub).read_text()))


@pytest.mark.parametrize("tid", sorted(_facts.KINDS))
def test_the_changed_lines_of_each_templates_draft(hub, tid, monkeypatch):
    """GK M4: one ``load_kind`` per load unit, and the power factor that follows it (0.98 for an IT load only,
    LOAD-PF-1). No other change. The networks are sized, not solved."""
    monkeypatch.setattr(ce.cs, "is_solved", lambda n: True)
    d = project_registry.project_dir(hub)
    _facts._sized(_facts.build_for_solve(_facts.T, tid)).export_to_netcdf(
        str(d / "network.nc")
    )
    before = yaml.safe_load(ce.planned_draft(hub)[0])["campus"]
    (d / MARKER_FILE).write_text(json.dumps(_facts._marker(tid)))
    after = yaml.safe_load(ce.planned_draft(hub)[0])["campus"]
    kinds = {u: s.pop("load_kind", None) for u, s in after["units"].items()}
    pfs = {u: s["pf"] for u, s in _loads(after["units"]).items()}
    for u in _loads(after["units"]):
        assert before["units"][u].pop("pf") == {"value": 0.95, "source": "assumed"}
        del after["units"][u]["pf"]
    assert after == before
    assert pfs == {
        u: {"value": 0.98 if kinds[u] == IT else 0.95, "source": "assumed"} for u in pfs
    }
    assert {
        after["units"][u]["pypsa_name"]: k for u, k in kinds.items() if k is not None
    } == {
        name: {"value": kind, "source": "template"}
        for name, kind in _facts.KINDS[tid].items()
    }
    assert {u for u, k in kinds.items() if k} == set(_loads(after["units"]))


def test_every_part_of_a_split_load_gets_the_kind(hub):
    units = {
        f"IT{i}": {"kind": "load", "pypsa_name": "dc_load", "pypsa_share": 0.5}
        for i in (1, 2)
    }
    _site(hub, ("Load", "dc_load", "it"))
    ce.state_load_kinds(hub, units)
    assert [u["load_kind"] for u in units.values()] == [IT, IT]


def test_stating_the_kind_never_changes_a_power_factor_somebody_gave(hub):
    given = {"value": 0.9, "source": "datasheet"}
    units = {"IT": {"kind": "load", "pypsa_name": "dc_load", "pf": dict(given)}}
    _site(hub, ("Load", "dc_load", "it"))
    ce.state_load_kinds(hub, units)
    assert units["IT"]["pf"] == given


def test_drafting_again_replaces_a_kind_the_user_chose_and_the_preview_says_the_same(
    hub,
):
    """The whole file is replaced today (``overwrite``), the user's kind with it."""
    _site(hub, ("Load", "dc_load", "it"))
    ce.draft(hub)
    spec = yaml.safe_load(_file(hub).read_text())
    (uid,) = _loads(spec["campus"]["units"])
    spec["campus"]["units"][uid]["load_kind"] = {"value": "cooling", "source": "user"}
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    planned, _ = ce.planned_draft(hub, overwrite=True)
    ce.draft(hub, overwrite=True)
    assert _file(hub).read_text() == planned and _units(hub)[uid]["load_kind"] == IT


def test_a_refresh_keeps_the_users_kind_and_states_an_added_loads(hub):
    _site(hub, ("Load", "dc_load", "it"), ("Load", "chillers", "cooling"))
    ce.draft(hub)
    spec = yaml.safe_load(_file(hub).read_text())
    (uid,) = _loads(spec["campus"]["units"])
    mine = {"value": "not_stated", "source": "user"}
    spec["campus"]["units"][uid]["load_kind"] = mine
    ce.save_campus(hub, yaml.safe_dump(spec, sort_keys=False))
    n = _ces.hub_network(priced=True)
    n.add("Load", "chillers", bus="mv", p_set=4.0)
    n.loads_t.p["chillers"] = 4.0
    n.export_to_netcdf(str(project_registry.project_dir(hub) / "network.nc"))
    cic.refresh_ratings(hub)
    loads = _loads(_units(hub))
    assert loads.pop(uid)["load_kind"] == mine
    assert [u["load_kind"] for u in loads.values()] == [
        {"value": "cooling", "source": "template"}
    ]


def test_no_other_stage_of_the_study_reads_the_kind_or_its_source(island):
    """GK condition 2: the sources of the file's numbers are read by many stages, the kind's by the PSS/E case only,
    and by the checks at another load power factor, whose lower value goes by the kind (LOAD-PF-1)."""
    by_kind = {ce.cs.LOAD_PF_CSV, ce.cs.LOAD_PF_LOADS_CSV}

    def tables(run):
        return {p.name: p.read_bytes() for p in run.glob("*.csv")}

    plain = tables(_run(island))
    ce.draft(island, overwrite=True)
    text = _file(island).read_text()
    _island_campus(island)
    spec = yaml.safe_load(_file(island).read_text())
    for uid, u in _loads(spec["campus"]["units"]).items():
        u["load_kind"] = yaml.safe_load(text)["campus"]["units"][uid]["load_kind"]
    ce.save_campus(island, yaml.safe_dump(spec, sort_keys=False))
    assert _file(island).read_text().count("source: template") == 1
    stated = tables(_run(island))
    assert by_kind <= set(plain) and set(stated) == set(plain)
    others = set(plain) - by_kind
    assert len(others) > 5
    assert {n: stated[n] for n in others} == {n: plain[n] for n in others}
    assert b"template" not in stated.get("campus_assumptions.csv", b"")


# --- the state --------------------------------------------------------------------------


def test_the_state_gives_the_form_the_sites_kinds_by_name(hub):
    _site(hub, ("Load", "dc_load", "it"))
    assert ce.get_state(hub)["site_load_kinds"] == {}  # no campus file: no form
    ce.draft(hub)
    assert ce.get_state(hub)["site_load_kinds"] == {"dc_load": "it"}


def test_the_state_reads_a_network_once_per_version_and_marker(hub, monkeypatch):
    _site(hub, ("Load", "dc_load", "it"))
    ce.draft(hub)
    reads = []
    real = ce.cs.load_solved_network
    monkeypatch.setattr(
        ce.cs, "load_solved_network", lambda p: reads.append(p) or real(p)
    )
    ce._read_site_kinds.cache_clear()
    for _ in range(3):
        ce.site_kinds(hub)["x"] = "never kept"
    assert ce.site_kinds(hub) == {"dc_load": "it"} and len(reads) == 1
    _site(hub, ("Load", "dc_load", "cooling"))
    assert ce.site_kinds(hub) == {"dc_load": "cooling"} and len(reads) == 2


def test_a_runs_kinds_come_from_its_own_network_not_the_projects(hub, tmp_path):
    """The marker fits both networks, but the run's own has another load."""
    _site(hub, ("Load", "dc_load", "it"), ("Load", "chillers", "cooling"))
    nc = tmp_path / "network.nc"
    n = ce.cs.load_solved_network(ce._network(hub))
    n.add("Load", "chillers", bus=n.loads.at["dc_load", "bus"], p_set=1.0)
    n.export_to_netcdf(str(nc))
    assert ce.site_kinds(hub) == {"dc_load": "it"}
    assert ce.site_kinds(hub, nc) == {"dc_load": "it", "chillers": "cooling"}


def test_a_network_that_cannot_be_read_never_fails_the_state(hub):
    _site(hub, ("Load", "dc_load", "it"))
    ce.draft(hub)
    (project_registry.project_dir(hub) / "network.nc").write_text("damaged")
    assert ce.get_state(hub)["site_load_kinds"] == {}


# --- the run and its cases --------------------------------------------------------------


@pytest.fixture
def island(hub):
    _sidecar(hub)
    _site(hub, ("Load", "dc_load", "it"))
    _island_campus(hub)  # gridspine's own draft: a file from before load kinds
    return hub


def _load_rows(project):
    bundles = ce.psse_bundles(project)["bundles"]
    assert bundles
    return [r for b in bundles for r in b["assignment"] if r["kind"] == "load"], bundles


def test_a_run_passes_the_sites_kinds_and_leaves_an_older_file_as_it_is(island):
    text = _file(island).read_text()
    assert "load_kind" not in text
    run = _run(island)
    assert _file(island).read_text() == text
    rows, bundles = _load_rows(island)
    assert {(r["load_kind"], r["kind_source"], r["status"]) for r in rows} == {
        ("it", "site_facts", "pending")
    }
    for b in bundles:
        assert b["load_kinds_known"] is True
        assert (run / "psse" / b["name"] / ce.DC_LOAD_CSV).is_file()
        assert all("load_kind" not in r for r in b["assignment"] if r["kind"] != "load")


@pytest.mark.parametrize(
    "stated, row",
    [
        ("cooling", ("cooling", "user", "missing")),
        ({"value": "it", "source": "template"}, ("it", "template", "pending")),
        ({"value": "not_stated", "source": "user"}, (None, "user", "missing")),
        (
            {"value": "cooling", "source": "template"},
            (None, "template", "missing"),
        ),  # the site says it
    ],
)
def test_the_files_own_kind_wins_unless_the_site_contradicts_the_templates(
    island, stated, row
):
    spec = yaml.safe_load(_file(island).read_text())
    for u in _loads(spec["campus"]["units"]).values():
        u["load_kind"] = stated
    ce.save_campus(island, yaml.safe_dump(spec, sort_keys=False))
    run = _run(island)
    rows, bundles = _load_rows(island)
    assert {(r["load_kind"], r["kind_source"], r["status"]) for r in rows} == {row}
    assert (run / "psse" / bundles[0]["name"] / ce.DC_LOAD_CSV).is_file() == (
        row[0] == "it"
    )
    contradicts = {"campus_file": "cooling", "site_facts": "it"}
    assert [r.get("contradicts") for r in rows] == [
        contradicts if row[1:] == ("template", "missing") else None
    ] * len(rows)


def test_the_files_own_kind_wins_for_a_name_that_is_a_load_and_a_link(hub):
    """GK M8: the site cannot tell them apart, the file can."""
    n = _ces.hub_network(priced=True)
    n.add("Link", "dc_load", bus0="mv", bus1="grid")
    n.export_to_netcdf(str(project_registry.project_dir(hub) / "network.nc"))
    _site(hub, ("Load", "dc_load", "it"), ("Link", "dc_load", "electrolysis"))
    assert ce.site_kinds(hub) == {}
    from gridspine.handoff.campus_bundle import kinds_of_loads
    from gridspine.ingest.campus import build_campus

    ce.draft(hub)
    spec = yaml.safe_load(_file(hub).read_text())
    (uid, *_) = _loads(spec["campus"]["units"])
    assert kinds_of_loads(build_campus(spec))[uid][:2] == (None, None)
    spec["campus"]["units"][uid]["load_kind"] = "it"
    assert kinds_of_loads(build_campus(spec))[uid][:2] == ("it", "user")


@pytest.mark.parametrize(
    "manifest, known",
    [
        ({"load_models": {}}, True),
        ({"files": ["a.raw", "dc_load_models.csv"]}, False),
        ({"files": ["a.raw"]}, None),
        ({}, None),
        ([], None),
        ("not json {", None),
        (None, None),
    ],
)
def test_an_older_case_is_known_by_its_manifest_and_is_never_rewritten(
    tmp_path, manifest, known
):
    f = tmp_path / "case" / "manifest.json"
    f.parent.mkdir()
    if manifest is not None:
        f.write_text(manifest if isinstance(manifest, str) else json.dumps(manifest))
    before = f.read_bytes() if f.is_file() else None
    assert ce._load_kinds_known(ce._bundle_manifest(f.parent, tmp_path)) is known
    assert (f.read_bytes() if f.is_file() else None) == before


def test_a_manifest_linked_from_another_bundle_of_the_run_is_not_read(tmp_path):
    for x in "ab":
        (tmp_path / x).mkdir()
    (tmp_path / "a" / "manifest.json").write_text('{"load_models": {}}')
    (tmp_path / "b" / "manifest.json").symlink_to(tmp_path / "a" / "manifest.json")
    assert ce._bundle_manifest(tmp_path / "a", tmp_path) == {"load_models": {}}
    assert ce._bundle_manifest(tmp_path / "b", tmp_path) is None


def test_a_manifest_that_is_a_symlink_or_outside_the_run_is_not_read(tmp_path):
    outside = tmp_path / "out" / "manifest.json"
    outside.parent.mkdir()
    outside.write_text('{"load_models": {}}')
    root = tmp_path / "psse"
    (root / "a").mkdir(parents=True)
    (root / "a" / "manifest.json").symlink_to(outside)
    (root / "b").symlink_to(outside.parent, target_is_directory=True)
    assert [ce._bundle_manifest(root / x, root) for x in "ab"] == [None, None]


@pytest.mark.parametrize(
    "manifest, more",
    [
        (None, {}),
        ({}, {}),  # before load kinds
        ({"load_models": []}, {}),
        ({"load_models": {"L": 1}}, {}),
        ({"load_models": {"G": {"load_kind": "it", "kind_source": "user"}}}, {}),
        (
            {"load_models": {"L": {"load_kind": "it", "model": "CMLDBLU2"}}},
            {"load_kind": "it"},
        ),  # before its source
    ],
)
def test_an_older_case_says_the_source_is_not_recorded_never_that_the_kind_is_not_stated(
    manifest, more
):
    """GK condition 3."""
    load, genset = {"unit_id": "L", "kind": "load"}, {"unit_id": "G", "kind": "genset"}
    got = ce._with_load_kinds([dict(load), dict(genset)], manifest)
    assert got == [{**load, "kind_source": "not_recorded", **more}, genset]
    assert ce._with_load_kinds(None, manifest) is None


def test_a_case_from_before_load_kinds_lists_so(island):
    run = _run(island)
    for f in run.glob("psse/*/manifest.json"):
        m = json.loads(f.read_text())
        del m["load_models"]
        f.write_text(json.dumps(m))
    rows, bundles = _load_rows(island)
    assert {b["load_kinds_known"] for b in bundles} == {False}
    assert {r["kind_source"] for r in rows} == {"not_recorded"} and all(
        "load_kind" not in r for r in rows
    )


def test_kinds_that_cannot_be_read_cost_the_run_its_psse_case_only(island, monkeypatch):
    """The study's other results stand, and the case never falls back to loads of no stated kind."""

    def broken(*a, **k):
        raise RuntimeError("damaged file")

    monkeypatch.setattr(ce, "_read_site_kinds", broken)
    run = _run(island)
    assert not (run / "psse").exists() and len(list(run.glob("*.csv"))) > 5
    error = ce.psse_bundles(island)["error"]
    assert error == ce.LOAD_KINDS_UNREADABLE


def test_the_recorded_reason_never_holds_a_path_of_the_server(hub, tmp_path, caplog):
    _site(hub, ("Load", "dc_load", "it"))
    got = ce._run_load_kinds(hub, tmp_path / "no_such.nc", {})
    assert (
        str(got)
        == "the load kinds of the project cannot be read; the log has the details"
    )
    assert "no_such.nc" in caplog.text


def test_kinds_that_cannot_be_read_never_cost_a_draft_or_a_refresh(
    hub, monkeypatch, caplog
):
    _site(hub, ("Load", "dc_load", "it"))
    ce.draft(hub)
    n = _ces.hub_network(priced=True)
    n.add("Load", "chillers", bus="mv", p_set=4.0)
    n.loads_t.p["chillers"] = 4.0
    n.export_to_netcdf(str(project_registry.project_dir(hub) / "network.nc"))

    def broken(*a, **k):
        raise RuntimeError("damaged file")

    monkeypatch.setattr(ce, "site_kinds", broken)
    cic.refresh_ratings(hub)
    loads = _loads(_units(hub))
    assert sorted(u["pypsa_name"] for u in loads.values() if "load_kind" not in u) == [
        "chillers"
    ]
    ce.draft(hub, overwrite=True)
    loads = _loads(_units(hub))
    assert len(loads) == 2 and all("load_kind" not in u for u in loads.values())
    assert "damaged file" in caplog.text


def test_a_declared_plants_case_gets_the_sites_kinds_too(island):
    from tests.test_campus_psse_declared_plant import _declare, _status

    _declare(island)
    run = _run(island)
    assert _status(run)["plant"] == "PV"
    rows, _ = _load_rows(island)
    assert {(r["load_kind"], r["kind_source"], r["status"]) for r in rows} == {
        ("it", "site_facts", "pending")
    }


def test_an_it_load_lists_the_assumed_share_as_a_field(island):
    _run(island)
    rows, _ = _load_rows(island)
    assert {r["assumed_fel"] for r in rows} == {0.9}


@pytest.mark.parametrize("error", [ValueError, RecursionError])
def test_a_draft_stands_when_the_metadata_cannot_be_parsed(hub, error, monkeypatch):
    from services import template_marker

    plain = ce.planned_draft(hub)[0]
    _site(hub, ("Load", "dc_load", "it"))

    class Json:
        @staticmethod
        def loads(text):
            raise error("not readable")

    monkeypatch.setattr(template_marker, "json", Json)
    assert ce.planned_draft(hub)[0] == plain


def test_a_case_lists_what_makes_it_incomplete(island):
    """The page says so beside the download (E3-05)."""
    run = _run(island)
    gaps = {"no_governor": ["GEN1"], "why": "This pack is incomplete."}
    first, *rest = sorted(run.glob("psse/*/manifest.json"))
    m = json.loads(first.read_text())
    first.write_text(json.dumps({**m, "incomplete": gaps}))
    listed = {b["name"]: b["incomplete"] for b in ce.psse_bundles(island)["bundles"]}
    assert listed.pop(first.parent.name) == gaps
    for f in rest:
        assert listed[f.parent.name] == json.loads(f.read_text()).get("incomplete")


@pytest.mark.parametrize(
    "kind, new, old",
    [
        ("capacitor_bank", "written", "left_out"),
        ("shunt_reactor", "written", "left_out"),
        ("statcom", "none", "none"),  # a converter: never left out
        (None, "none", "none"),
    ],
)
def test_a_case_says_whether_it_holds_the_campus_banks(island, kind, new, old):
    """A case from before the banks were written lists so, also one that knows its load kinds (E2-21)."""
    if kind:
        spec = yaml.safe_load(_file(island).read_text())
        spec["campus"]["compensation"] = [
            {
                "name": "C1",
                "bus": next(iter(spec["campus"]["units"].values()))["bus"],
                "kind": kind,
                "q_mvar": {"value": 5.0, "source": "assumed"},
                **({"steps": 1} if kind == "capacitor_bank" else {}),
            }
        ]
        _file(island).write_text(yaml.safe_dump(spec, sort_keys=False))
    run = _run(island)

    def written():
        return {b["shunts"] for b in ce.psse_bundles(island)["bundles"]}

    assert written() == {new}
    for f in run.glob("psse/*/manifest.json"):
        m = json.loads(f.read_text())
        m.pop("shunts", None)
        f.write_text(json.dumps(m))
    assert written() == {old}
    (run / ce.cs.CAMPUS_YAML).write_text("campus: [")
    assert written() == {"unknown"}


def test_a_case_whose_manifest_cannot_be_read_does_not_say_that_it_holds_the_banks(
    island,
):
    first, *rest = sorted(_run(island).glob("psse/*/manifest.json"))
    first.write_text("{")
    listed = {b["name"]: b["shunts"] for b in ce.psse_bundles(island)["bundles"]}
    assert listed.pop(first.parent.name) == "unknown"
    assert set(listed.values()) == ({"none"} if rest else set())
