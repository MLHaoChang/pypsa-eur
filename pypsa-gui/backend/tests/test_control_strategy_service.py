# ruff: noqa: F811
"""DC 12 slice 12b: the control-strategy proposal of a hub project and its apply
(``services/control_strategy.py``), the shared write tail of the island applies,
and the exports that read the applied modes. GK B plan conditions P1-P7."""

from __future__ import annotations

import json
import threading

import pytest
import yaml
from fastapi import HTTPException

from gridspine.static.strength_outages import FULL_N1, PRESCREEN_N1
from services import campus_electrical_service as ce
from services import campus_island_tuning as cit
from services import control_strategy as cst
from services import project_registry
from tests.test_campus_island_cuts_e2e import _network, _sidecar, user_and_db  # noqa: F401
from tests.test_island_rows import _a

PROFILE = "eu_rfg_dcc_ce"


def _make(user_and_db, bess_control="gfm_droop", name="Control Hub"):  # noqa: F811
    db, user = user_and_db
    row = project_registry.create_root(db, user, name)
    d = project_registry.ensure_project_dir(row)
    _network().export_to_netcdf(str(d / "network.nc"))
    side = _sidecar()
    if bess_control != "gfm_droop":
        side["units"]["bess"] = {
            "kind": "bess",
            "control": bess_control,
            "pf_rated": _a(0.95),
            "qu_points": {
                "value": [[0.9, 0.33], [0.97, 0.0], [1.03, 0.0], [1.1, -0.33]],
                "source": "assumed",
            },
        }
    (d / "island_config.json").write_text(json.dumps(side))
    (d / "solver_config.json").write_text(json.dumps({"island_constraints": True}))
    ce.draft(row)
    return row


@pytest.fixture
def hub(user_and_db):  # noqa: F811
    return _make(user_and_db)


@pytest.fixture
def gfl_hub(user_and_db):  # noqa: F811
    """The BESS on a GFL control: the weak bus needs it made GFM (R5)."""
    return _make(user_and_db, bess_control="gfl_qu", name="GFL Hub")


def _campus(project):
    return yaml.safe_load((ce.campus_dir(project) / ce.CAMPUS_FILE).read_text())[
        "campus"
    ]


def _uid(project, name):
    return next(
        uid
        for uid, u in _campus(project)["units"].items()
        if u.get("pypsa_name") == name
    )


def _bus(project, name):
    return str(_campus(project)["units"][_uid(project, name)]["bus"])


def _sidecar_of(project):
    return json.loads(ce._island_paths(project)[0].read_text())


def _installed(project):
    """The installed MVA of the converters at the pv's bus (12a's P for the band)."""
    bus = _bus(project, "pv")
    return sum(
        float((u.get("s_mva") or u["p_mw"])["value"])
        for u in _campus(project)["units"].values()
        if u["kind"] in ("bess", "pv") and str(u["bus"]) == bus
    )


def _manifest(project, run):
    """The run's manifest as a campus run writes its pins: the campus file, network and island settings now."""
    import hashlib

    campus = ce.campus_dir(project) / ce.CAMPUS_FILE
    text = yaml.safe_dump(yaml.safe_load(campus.read_text()), sort_keys=False)
    nc = project_registry.project_dir(project) / "network.nc"
    settings = ce._island_paths(project)[0]
    if settings.is_file():  # a run keeps the island settings it used
        (run / settings.name).write_text(settings.read_text())
    (run / ce.cs.CAMPUS_MANIFEST).write_text(
        json.dumps(
            {
                "campus_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "network_sha256": ce._file_digest(nc),
            }
        )
    )


@pytest.fixture(autouse=True)
def _no_campus_run(monkeypatch):
    """These runs are a strength table and a manifest only, with no prepared campus to rerun on:
    the proposal falls back as for a campus that cannot carry the rerun (the real rerun is
    tests/test_control_strategy_rerun.py)."""
    from gridspine.drivers import campus_study as gcd

    def unavailable(run, units, buses):
        raise gcd.RerunUnavailable("the test run has no prepared campus")

    monkeypatch.setattr(gcd, "strength_rerun_campus", unavailable)
    cst._RERUNS.clear()
    yield
    cst._RERUNS.clear()


def _run(project, sk=None, q_c=0.0, extra=None):
    """A campus run's strength table at the converters' bus (default: ESCR 2.5, weak), and the
    profile it was held to."""
    sk = 2.5 * _installed(project) if sk is None else sk
    run = ce.campus_dir(project) / "run"
    run.mkdir(parents=True, exist_ok=True)
    rows = [
        {"stage": "1", "poc": b, "bus": b, "sk_worst_mva": s, "q_c_mvar": q}
        for b, s, q in [(_bus(project, "pv"), sk, q_c), *(extra or [])]
    ]
    import pandas as pd

    pd.DataFrame(rows).to_csv(run / ce.cs.STRENGTH_CSV, index=False)
    _manifest(project, run)
    (run / ce.PROFILE_USED_FILE).write_text(
        json.dumps(
            {"profile": PROFILE, "sha256": ce.profile_fingerprint(project, PROFILE)}
        )
    )
    return run


def _row(prop, unit):
    return next(r for r in prop["rows"] if r["unit"] == unit)


# ── the proposal ──────────────────────────────────────────────────────────────


def test_no_strength_table_is_not_run(hub):
    assert cst.proposal(hub)["state"] == "not_run"


def _off_grid():
    """An off-grid site: its own words say grid, but nothing in it is one."""
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "Microgrid bus", carrier="AC")
    n.add("Generator", "genset", bus="Microgrid bus", carrier="microgrid diesel")
    n.add("StorageUnit", "grid-forming BESS", bus="Microgrid bus", carrier="battery")
    return n


@pytest.mark.parametrize(
    "cause", ["no_connection", "unmarked_connection", "open_connection"]
)
def test_a_project_without_the_grid_is_not_asked_for_a_run(hub, cause):
    """Walkthrough issue 18: no campus run can give a grid strength here, so none is asked for.
    With a grid import whose bus is not marked, the mark is asked for first."""
    import pypsa

    path = project_registry.project_dir(hub) / "network.nc"
    n = pypsa.Network(str(path))
    if cause != "open_connection":
        n.buses["eh_poc"] = False
        if cause == "no_connection":
            n = _off_grid()
    else:
        n.links.loc["grid_import", ["p_min_pu", "p_max_pu"]] = 0.0
    n.export_to_netcdf(str(path))
    prop = cst.proposal(hub)
    assert (prop["state"], prop["cause"]) == ("not_run", cause)
    assert prop["reason"] == cst.NO_STRENGTH[cause]


def _heat_demo():
    from services.process_heat import build_two_level_heat_demo

    return build_two_level_heat_demo()


def _with(component, name, **attrs):
    def build():
        n = _off_grid()
        n.add("Bus", "far", carrier="AC")
        ends = {"bus": "far"} if component == "Generator" else {}
        if component == "Link":
            ends = {"bus0": "far", "bus1": "Microgrid bus"}
        n.add(component, name, **ends, **attrs)
        return n

    return build


@pytest.mark.parametrize(
    ("build", "cause"),
    [
        (_heat_demo, "unmarked_connection"),
        (_with("Bus", "Utility grid", carrier="AC"), "unmarked_connection"),
        (_with("Generator", "Grid supply", carrier="AC"), "unmarked_connection"),
        (_with("Generator", "utility", carrier="grid"), "unmarked_connection"),
        (_with("Link", "tie", carrier="grid_import"), "unmarked_connection"),
        (_with("Link", "tie", carrier="AC"), None),
    ],
)
def test_a_site_whose_connection_is_not_marked_is_never_called_off_grid(
    hub, build, cause
):
    """Only the mark is missing: a name or a carrier says grid. A plain AC link may be an import or an
    inner tie, so the run is asked for, whose refusal names what is missing."""
    path = project_registry.project_dir(hub) / "network.nc"
    build().export_to_netcdf(str(path))
    prop = cst.proposal(hub)
    assert (prop["state"], prop["cause"]) == ("not_run", cause)


def test_looking_for_a_grid_connection_reads_the_network_under_the_netcdf_lock(
    hub, monkeypatch
):
    """Every netCDF read of the process takes the one netCDF lock, and frees it again."""
    import pypsa

    def taken():
        """Asked from another thread: an RLock lets its own thread in again."""
        got = []

        def ask():
            lock = ce._netcdf_lock()
            free = lock.acquire(blocking=False)
            if free:
                lock.release()
            got.append(not free)

        t = threading.Thread(target=ask)
        t.start()
        t.join()
        return got[0]

    held = []

    def watched(self, *args, _real=pypsa.Network.import_from_netcdf, **kwargs):
        held.append(taken())
        return _real(self, *args, **kwargs)

    monkeypatch.setattr(pypsa.Network, "import_from_netcdf", watched)
    cst.proposal(hub)
    assert held and all(held)
    assert not taken()


def test_a_network_that_cannot_be_read_still_asks_for_a_run(hub):
    (project_registry.project_dir(hub) / "network.nc").write_bytes(b"damaged")
    prop = cst.proposal(hub)
    assert prop["cause"] is None and prop["reason"].startswith(
        "Run the campus study first"
    )


def _no_table(project, error=None, meta=None):
    """A finished run without a strength table, with what its strength stage recorded."""
    run = _run(project)
    (run / ce.cs.STRENGTH_CSV).unlink()
    if error is not None:
        (run / ce.STRENGTH_ERROR).write_text(json.dumps(error))
    if meta is not None:
        (run / ce.STRENGTH_META).write_text(json.dumps(meta))
    return run


OPEN = {"verdict": ce.STRENGTH_NOT_EVALUATED, "note": ce.STRENGTH_OPEN_TIE}
FAILED = {"error": "no fault level at LV2"}


def test_failed_does_not_apply_and_never_run_are_three_answers(hub):
    """Issue 23 A: a finished run gives the reason it recorded, never "run the study first"."""
    never = cst.proposal(hub)
    run = _no_table(hub, error=FAILED)
    failed = cst.proposal(hub)
    (run / ce.STRENGTH_ERROR).unlink()
    (run / ce.STRENGTH_META).write_text(json.dumps(OPEN))
    not_judged = cst.proposal(hub)
    (run / ce.STRENGTH_META).unlink()
    neither = cst.proposal(hub)
    assert never["state"] == "not_run"
    assert {failed["state"], not_judged["state"], neither["state"]} == {"not_evaluated"}
    assert never["cause"] is None
    for prop, cause in (
        (failed, "failed"),
        (not_judged, "open_connection"),
        (neither, "no_results"),
    ):
        assert prop["cause"] == cause and prop["reason"] == cst.NO_STRENGTH[cause]
    assert len(set(cst.NO_STRENGTH.values())) == len(cst.NO_STRENGTH) == 6
    assert all(p["rows"] == [] for p in (failed, not_judged, neither))


@pytest.mark.parametrize("error", [{}, {"error": None}, {"error": "KeyError: 'q'"}])
def test_a_failure_never_shows_the_exception_text(hub, error):
    _no_table(hub, error=error)
    prop = cst.proposal(hub)
    assert prop["cause"] == "failed" and prop["reason"] == cst.NO_STRENGTH["failed"]


@pytest.mark.parametrize("record", [{"error": FAILED}, {"meta": OPEN}, {}])
def test_a_recorded_reason_of_a_changed_project_or_unknown_run_is_not_shown(
    hub, monkeypatch, record
):
    """GK condition 1: unknown and out of date come before the recorded reason."""
    run = _no_table(hub, **record)
    monkeypatch.setattr(ce, "_grid_code_changed", lambda project, d: True)
    assert cst.proposal(hub)["state"] == "stale"
    monkeypatch.setattr(ce, "_grid_code_changed", lambda project, d: False)
    assert cst.proposal(hub)["state"] == "not_evaluated"
    (run / ce.cs.CAMPUS_MANIFEST).unlink()
    assert cst.proposal(hub)["state"] == ("unknown" if record else "not_run")


def test_an_unreadable_strength_record_is_a_422(hub):
    run = _no_table(hub)
    (run / ce.STRENGTH_ERROR).write_text("{")
    with pytest.raises(HTTPException) as exc:
        cst.proposal(hub)
    assert exc.value.detail["error_kind"] == "control_strategy_input_unreadable"


def _run_rows(project, *rows, method=FULL_N1):
    """A run whose strength table has the engine's columns: ``(sk_intact, sk_worst, outages)`` per
    stage at the converters' bus."""
    import pandas as pd

    run, bus = _run(project), _bus(project, "pv")
    pd.DataFrame(
        [
            {
                "stage": str(i),
                "poc": bus,
                "bus": bus,
                "sk_intact_mva": intact,
                "sk_worst_mva": worst,
                "islanding_outages": outages,
                "outage_method": method,
                "q_c_mvar": 0.0,
            }
            for i, (intact, worst, outages) in enumerate(rows, 1)
        ]
    ).to_csv(run / ce.cs.STRENGTH_CSV, index=False)
    return bus


def _escr(project):
    return _row(cst.proposal(project), _uid(project, "pv"))["escr_worst"]


def test_one_connection_takes_the_intact_value_and_names_the_outage(hub):
    """Issue 23 C: the outage of the only transformer leaves no worst case; the intact value counts,
    and the ledger says the settings are not checked for island operation."""
    mva = _installed(hub)
    bus = _run_rows(hub, (2.5 * mva, None, ["GRID-MV-1"]))
    prop = cst.proposal(hub)
    assert prop["state"] == "ready" and _escr(hub) == pytest.approx(2.5)
    cut = cst.LINE_CUT_OFF.format(bus=bus, outages="GRID-MV-1")
    assert "not checked for island operation" in cut
    assert cut in prop["ledger"]
    assert prop["cut_off"] == [{"bus": bus, "outages": ["GRID-MV-1"]}]
    assert cst.LINE_INTACT.format(bus=bus, sk=2.5 * mva) in prop["ledger"]


def test_an_empty_worst_case_counts_only_when_every_outage_was_solved(hub):
    """Above the study's cap one branch per bus is solved: another outage could leave a lower value."""
    bus = _run_rows(hub, (100.0, None, ["GRID-MV-1"]), method=PRESCREEN_N1)
    prop = cst.proposal(hub)
    assert prop["state"] == "incomplete" and prop["missing"] == [bus]


def test_a_stage_without_a_named_outage_is_not_covered_by_a_finite_one(hub):
    """GK point 2: decided per row, before the smallest value is taken. The table is read back from
    the CSV, where an empty list is the text "[]": it names no outage."""
    mva = _installed(hub)
    bus = _run_rows(hub, (4 * mva, 3 * mva, []), (2.5 * mva, None, []))
    text = (ce.campus_dir(hub) / "run" / ce.cs.STRENGTH_CSV).read_text()
    assert text.count("[]") == 2
    prop = cst.proposal(hub)
    assert prop["state"] == "incomplete" and prop["missing"] == [bus]
    assert prop["cause"] is None and prop["ledger"] == []


def test_the_ledger_names_the_lower_level_of_another_stage_when_that_one_is_used(hub):
    mva = _installed(hub)
    bus = _run_rows(hub, (4 * mva, 2.5 * mva, []), (4 * mva, None, ["B-1"]))
    line = cst.LINE_INTACT.format(bus=bus, sk=4 * mva)
    line += cst.LINE_INTACT_LOWER.format(sk=2.5 * mva)
    assert _escr(hub) == pytest.approx(2.5) and line in cst.proposal(hub)["ledger"]


def test_a_campus_without_a_converter_has_nothing_to_propose_and_no_failure(
    hub, monkeypatch
):
    """The strength study refuses such a campus, so its record is an error (``_gc03_strength``)."""
    _no_table(hub, error={"error": "the campus has no converter-interfaced unit"})
    spec = cst._spec(hub)
    kinds = (*cst.gcs.SOURCE_KINDS, "ups")
    units = {k: u for k, u in spec["campus"]["units"].items() if u["kind"] not in kinds}
    spec["campus"]["units"] = units
    monkeypatch.setattr(cst, "_spec", lambda project: spec)
    prop = cst.proposal(hub)
    assert (prop["state"], prop["cause"]) == ("not_evaluated", "no_converter")


def test_two_connections_take_the_worst_outage_as_before(hub):
    mva = _installed(hub)
    _run_rows(hub, (4 * mva, 2.5 * mva, []))
    prop = cst.proposal(hub)
    assert _escr(hub) == pytest.approx(2.5)
    assert not any("cuts it off" in line for line in prop["ledger"])
    assert prop["cut_off"] == []


def test_an_outage_that_cuts_the_bus_off_beside_a_finite_worst_case_is_only_named(hub):
    """One connection and a branch behind the bus: that branch's outage gives the worst case."""
    mva = _installed(hub)
    bus = _run_rows(hub, (4 * mva, 2.5 * mva, ["GRID-MV-1"]))
    prop = cst.proposal(hub)
    assert _escr(hub) == pytest.approx(2.5)
    assert cst.LINE_CUT_OFF.format(bus=bus, outages="GRID-MV-1") in prop["ledger"]
    assert prop["cut_off"] == [{"bus": bus, "outages": ["GRID-MV-1"]}]
    assert not any("every connection in service" in line for line in prop["ledger"])


def test_an_intact_value_below_the_worst_outage_is_the_smallest(hub):
    mva = _installed(hub)
    _run_rows(hub, (2.5 * mva, 3 * mva, []))
    assert _escr(hub) == pytest.approx(2.5)


def test_the_smallest_stage_counts_and_every_outage_is_named_once(hub):
    mva = _installed(hub)
    bus = _run_rows(hub, (4 * mva, 3 * mva, ["X-1"]), (2.5 * mva, None, ["X-1", "A-1"]))
    prop = cst.proposal(hub)
    assert _escr(hub) == pytest.approx(2.5)
    assert prop["cut_off"] == [{"bus": bus, "outages": ["A-1", "X-1"]}]
    assert [x for x in prop["ledger"] if x.startswith(f"bus {bus}:")] == [
        cst.LINE_CUT_OFF.format(bus=bus, outages="A-1 or X-1"),
        cst.LINE_INTACT.format(bus=bus, sk=2.5 * mva),
    ]


@pytest.mark.parametrize(
    "intact, worst, outages",
    [
        (100.0, None, []),  # GK condition 2: empty with no outage named
        (100.0, 0.0, ["GRID-MV-1"]),
        (100.0, -5.0, ["GRID-MV-1"]),
        (100.0, float("inf"), ["GRID-MV-1"]),
        (None, None, ["GRID-MV-1"]),
        (0.0, None, ["GRID-MV-1"]),
        (float("inf"), None, ["GRID-MV-1"]),
        (100.0, "bad", ["GRID-MV-1"]),
    ],
)
def test_a_missing_worst_case_is_only_replaced_when_an_outage_explains_it(
    hub, intact, worst, outages
):
    bus = _run_rows(hub, (intact, worst, outages))
    prop = cst.proposal(hub)
    assert prop["state"] == "incomplete" and prop["missing"] == [bus]


def test_a_weak_bus_proposes_q_of_v_for_the_gfl_unit_and_keeps_the_island_former(hub):
    _run(hub)
    prop = cst.proposal(hub)
    assert prop["state"] == "ready" and prop["label"] == "screening; confirm in EMT/RMS"
    pv, bess = _row(prop, _uid(hub, "pv")), _row(prop, _uid(hub, "bess"))
    assert pv["band"] == "weak" and pv["mode"] == "gfl_qu" and pv["q_mode"] == "q_of_v"
    assert pv["q_droop_pct"] == 4.0
    assert (
        bess["mode"] == "gfm_droop"
        and bess["q_mode"] == "inherent_qv"
        and "R7" in bess["rules"]
    )
    assert all("confirm in EMT/RMS" in r["note"] for r in prop["rows"])
    assert all(
        "remote GFM not credited" in r["note"] for r in prop["rows"]
    )  # no rerun (A12-6)


def test_a_ready_rows_bess_names_its_pypsa_unit_and_component_class(hub):
    _run(hub)
    bess = _row(cst.proposal(hub), _uid(hub, "bess"))
    assert bess["pypsa_name"] == "bess" and bess["component"] == "StorageUnit"


def test_the_component_index_is_read_once_per_network_file_state(hub, monkeypatch):
    import os

    import pypsa

    _run(hub)
    monkeypatch.setattr(cst, "_CLASSES", {})
    real, reads = pypsa.Network, []

    def counted(*a, **k):
        reads.append(a)
        return real(*a, **k)

    monkeypatch.setattr(pypsa, "Network", counted)
    nc = ce._network(hub)
    cst.proposal(hub)
    cst.proposal(hub)
    n_first = len(reads)
    assert n_first >= 1
    cst.proposal(hub)
    assert len(reads) == n_first  # unchanged file: no re-read
    st = nc.stat()
    os.utime(nc, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    monkeypatch.setattr(
        cst.ce, "_stale", lambda *a: False
    )  # the touch alone is no edit here
    cst.proposal(hub)
    assert len(reads) == n_first + 1  # a changed file is read again


def test_no_network_file_still_gives_a_ready_proposal_with_no_component(
    hub, monkeypatch
):
    _run(hub)
    monkeypatch.setattr(cst, "_CLASSES", {})
    nc = project_registry.project_dir(hub) / "network.nc"
    nc.unlink()
    monkeypatch.setattr(cst.ce, "_stale", lambda *a: False)
    monkeypatch.setattr(cst.ce, "_grid_code_changed", lambda *a: False)
    prop = cst.proposal(hub)
    bess = _row(prop, _uid(hub, "bess"))
    assert prop["state"] == "ready"
    assert bess["pypsa_name"] == "bess" and bess["component"] is None
    assert cst._CLASSES == {}  # the failure is not cached


def test_a_name_in_two_classes_takes_its_kinds_class_or_none(monkeypatch):
    index = {
        "pv1": {"Generator", "Link"},
        "b1": {"StorageUnit", "Link"},
        "g1": {"Generator", "Link"},  # a genset is drafted from either: still ambiguous
        "solo": {"Store"},  # no kind is drafted from a Store
        "wrong": {"Generator"},  # a bess is never drafted from a Generator
        "fc": {"Link"},
    }
    monkeypatch.setattr(cst, "_class_index", lambda project: index)
    got = cst._component_classes(
        None,
        {
            "pv1": "pv",
            "b1": "bess",
            "g1": "genset",
            "solo": "bess",
            "wrong": "bess",
            "fc": "fuel_cell",
            "none": "pv",
        },
    )
    assert got == {"pv1": "Generator", "b1": "StorageUnit", "fc": "Link"}


def test_the_drafting_tables_the_lookup_reads_are_pinned():
    """``_kind_classes`` reads gridspine's private drafting tables outside the guarded read: a
    rename there fails here by name, not as a 500 on the proposal."""
    assert cst.campus_draft._SERIES == (
        ("generators", "generators_t", ("pv", "wind", "genset")),
        ("storage_units", "storage_units_t", ("bess", "ups")),
        ("loads", "loads_t", ("load",)),
        ("links", "links_t", ("load", "fuel_cell", "genset")),
    )
    assert cst.campus_draft._COMPONENT == {
        "generators": "Generator",
        "storage_units": "StorageUnit",
        "loads": "Load",
        "links": "Link",
    }
    assert cst._kind_classes() == {
        "pv": {"Generator"},
        "wind": {"Generator"},
        "genset": {"Generator", "Link"},
        "bess": {"StorageUnit"},
        "ups": {"StorageUnit"},
        "load": {"Load", "Link"},
        "fuel_cell": {"Link"},
    }


def _nc(tmp_path, name, *adds):
    import pypsa

    n = pypsa.Network()
    n.add("Bus", "b")
    for c, x in adds:
        n.add(c, x, bus="b") if c != "Link" else n.add(c, x, bus0="b", bus1="b")
    nc = tmp_path / f"{name}.nc"
    n.export_to_netcdf(str(nc))
    return nc


def test_the_index_holds_every_drafted_table_and_no_store(tmp_path, monkeypatch):
    nc = _nc(
        tmp_path,
        "all",
        ("Generator", "gen"),
        ("StorageUnit", "su"),
        ("Link", "lk"),
        ("Load", "ld"),
        ("Store", "st"),
        ("Link", "su"),
    )
    monkeypatch.setattr(cst, "_CLASSES", {})
    monkeypatch.setattr(cst.ce, "_network", lambda project: nc)
    assert cst._class_index(None) == {
        "gen": {"Generator"},
        "su": {"StorageUnit", "Link"},
        "lk": {"Link"},
        "ld": {"Load"},
    }


def test_the_index_cache_drops_its_oldest_file_at_the_bound(tmp_path, monkeypatch):
    ncs = [_nc(tmp_path, f"n{i}", ("Generator", f"g{i}")) for i in range(3)]
    monkeypatch.setattr(cst, "_CLASSES", {})
    monkeypatch.setattr(cst, "_CLASSES_MAX", 2)
    for nc in ncs:
        monkeypatch.setattr(cst.ce, "_network", lambda project, nc=nc: nc)
        cst._class_index(None)
    assert [k[0] for k in cst._CLASSES] == [str(ncs[1]), str(ncs[2])]


def test_an_ambiguous_name_takes_its_kinds_class_through_the_proposal(hub, monkeypatch):
    """A Link and a Store share the bess's name: the bess still opens its StorageUnit."""
    import pypsa

    _run(hub)
    nc = project_registry.project_dir(hub) / "network.nc"
    n = pypsa.Network(str(nc))
    n.add("Link", "bess", bus0="mv", bus1="mv")
    n.add("Store", "bess", bus="mv")
    n.export_to_netcdf(str(nc))
    monkeypatch.setattr(cst, "_CLASSES", {})
    monkeypatch.setattr(cst.ce, "_stale", lambda *a: False)
    bess = _row(cst.proposal(hub), _uid(hub, "bess"))
    assert bess["pypsa_name"] == "bess" and bess["component"] == "StorageUnit"


def _no_index(hub, monkeypatch):
    _run(hub)
    monkeypatch.setattr(cst, "_CLASSES", {})
    monkeypatch.setattr(cst.ce, "_stale", lambda *a: False)
    monkeypatch.setattr(cst.ce, "_grid_code_changed", lambda *a: False)


def test_a_corrupt_network_file_gives_no_component_and_logs_why(
    hub, monkeypatch, caplog
):
    _no_index(hub, monkeypatch)
    (project_registry.project_dir(hub) / "network.nc").write_bytes(b"not a netcdf file")
    with caplog.at_level("WARNING", logger=cst.logger.name):
        prop = cst.proposal(hub)
    assert prop["state"] == "ready"
    assert _row(prop, _uid(hub, "bess"))["component"] is None
    (rec,) = [r for r in caplog.records if r.name == cst.logger.name]
    assert rec.getMessage() == f"control strategy: no component classes for {hub.name}"
    assert rec.exc_info and isinstance(rec.exc_info[1], ValueError)


def test_a_network_file_gone_after_the_check_gives_no_component(hub, monkeypatch):
    _no_index(hub, monkeypatch)
    gone = project_registry.project_dir(hub) / "gone.nc"
    monkeypatch.setattr(cst.ce, "_network", lambda project: gone)
    assert _row(cst.proposal(hub), _uid(hub, "bess"))["component"] is None


def test_a_programming_error_in_the_lookup_is_not_swallowed(hub, monkeypatch):
    _no_index(hub, monkeypatch)

    def broken(project):
        raise KeyError("bug")

    monkeypatch.setattr(cst, "_class_index", broken)
    with pytest.raises(KeyError):
        cst.proposal(hub)


#: The remote-credit ledger line, whole (12b-3).
REMOTE_LINE = (
    "the credit is IEC 60909's Type-A current-source term, solved on a max-case probe given the "
    "minimum case's grid impedance (S_sc scaled by c_max / c_min); its branches keep the max "
    "case's impedances (lines at 20 degC), so a remote GFM unit's transfer is slightly optimistic "
    "(assumed)"
)


def test_the_ledger_carries_the_remote_credit_line_and_the_assumed_k_gfm_min(hub):
    """P5: the user-facing evidence, pinned by its text."""
    _run(hub)
    prop = cst.proposal(hub)
    assert REMOTE_LINE in prop["ledger"]
    assert (
        f"unit {_uid(hub, 'bess')}: k_gfm_min assumed 1 pu (the campus file gives no guaranteed value)"
        in prop["ledger"]
    )
    assert prop["k_gfm_assumed"] == [_uid(hub, "bess")]
    assert (
        "no short-circuit rerun (the test run has no prepared campus): only a GFM unit on the GFL "
        "unit's own bus is credited; remote GFM units are not"
    ) in prop["ledger"]
    assert prop["basis"]["rerun"] == "same_bus_only"


def test_the_poc_without_a_strength_row_takes_the_grid_sk_min_and_says_so(hub):
    _run(hub)
    prop = cst.proposal(hub)
    pcc = str(_campus(hub)["pcc"]["bus"])
    assert prop["poc"]["bus"] == pcc
    assert any(
        line.startswith(f"the PoC bus {pcc} carries no converter")
        for line in prop["ledger"]
    )


@pytest.mark.parametrize("sk", ["nan", 0.0, -5.0])
def test_a_bus_without_a_finite_positive_fault_level_is_incomplete_never_banded(
    hub, sk
):
    """P2: a missing or bad S_k'' is never strong."""
    _run(hub, sk=float(sk))
    prop = cst.proposal(hub)
    assert prop["state"] == "incomplete" and prop["rows"] == []
    assert prop["missing"] == [_bus(hub, "pv")] and _bus(hub, "pv") in prop["reason"]


def test_two_links_that_may_be_one_connection_are_the_reason_for_no_proposal(hub):
    run = _run(hub, sk=float("nan"))
    why = "the project does not say whether the links “a” and “b” are one connection."
    (run / ce.STRENGTH_META).write_text(
        json.dumps({"unstated_connections": {"reason": why, "links": ["a", "b"]}})
    )
    prop = cst.proposal(hub)
    assert prop["state"] == "incomplete" and prop["rows"] == []
    assert prop["reason"] == f"Grid strength not judged: {why}"
    assert prop["not_judged"] == why  # the sentence the screen shows
    # a summary without the question or its reason, or none that can be read, keeps the general reason
    for text in (
        "{}",
        "[]",
        "not json",
        '{"unstated_connections": {"links": ["a", "b"]}}',
    ):
        (run / ce.STRENGTH_META).write_text(text)
        prop = cst.proposal(hub)
        assert prop["reason"].startswith("No finite worst-case")
        assert "not_judged" not in prop


def test_a_bus_with_no_row_is_incomplete(hub):
    run = _run(hub)
    (run / ce.cs.STRENGTH_CSV).write_text("stage,poc,bus,sk_worst_mva,q_c_mvar\n")
    assert cst.proposal(hub)["state"] == "incomplete"


def test_a_nan_q_c_is_escr_not_run(hub):
    _run(hub, q_c=float("nan"))
    prop = cst.proposal(hub)
    assert "ESCR not run; SCR used" in _row(prop, _uid(hub, "pv"))["note"]
    _run(hub, q_c=0.0)
    assert "ESCR not run" not in _row(cst.proposal(hub), _uid(hub, "pv"))["note"]


def test_a_changed_campus_file_or_profile_makes_it_stale(hub, monkeypatch):
    """P1: the run's fingerprint is the campus study's plus the profile's."""
    _run(hub)
    monkeypatch.setattr(ce, "_stale", lambda project, d: True)
    assert cst.proposal(hub)["state"] == "stale"
    monkeypatch.setattr(ce, "_stale", lambda project, d: False)
    monkeypatch.setattr(ce, "_grid_code_changed", lambda project, d: True)
    assert cst.proposal(hub)["state"] == "stale"
    monkeypatch.setattr(ce, "_grid_code_changed", lambda project, d: False)
    assert cst.proposal(hub)["state"] == "ready"
    (ce.campus_dir(hub) / "run" / ce.PROFILE_USED_FILE).unlink()
    assert cst.proposal(hub)["state"] == "stale"


# ── the apply ─────────────────────────────────────────────────────────────────


def test_apply_writes_the_gfl_q_of_v_points_into_both_files(hub):
    _run(hub)
    study = ce._island_paths(hub)[1]
    study.write_text("{}")
    out = cst.apply(hub)
    pv = _uid(hub, "pv")
    want = {
        "value": [[0.93, 0.33], [0.97, 0.0], [1.03, 0.0], [1.07, -0.33]],
        "source": "assumed",
    }
    assert _campus(hub)["units"][pv]["island"]["qu_points"] == want
    assert _sidecar_of(hub)["units"]["pv"]["qu_points"] == want
    assert _sidecar_of(hub)["units"]["pv"]["kind"] == "pv"
    assert {(c["unit"], c["field"]) for c in out["changes"]} == {(pv, "qu_points")}
    assert all(c["source"] == "control_strategy" for c in out["changes"])
    assert not study.is_file()
    assert out["hub_resolve_needed"] is True


def test_apply_makes_a_gfl_bess_gfm_with_every_preset_value_tagged_assumed(gfl_hub):
    _run(gfl_hub)
    bess = _uid(gfl_hub, "bess")
    assert _row(cst.proposal(gfl_hub), bess)["mode"] == "gfm_droop"
    out = cst.apply(gfl_hub)
    block = _campus(gfl_hub)["units"][bess]["island"]
    assert block["control"] == "gfm_droop"
    for field, value in (
        ("droop_pct", 4.0),
        ("q_droop_pct", 4.0),
        ("i_max_pu", 1.2),
        ("tau_f_s", 0.1),
        ("k_gfm_min", 1.0),
    ):
        assert block[field] == {"value": value, "source": "assumed"}, field
    assert "qu_points" not in block
    assert _sidecar_of(gfl_hub)["units"]["bess"] == {"kind": "bess", **block}
    assert ("control", "gfl_qu", "gfm_droop") in [
        (c["field"], c["from"], c["to"]) for c in out["changes"] if c["unit"] == bess
    ]
    assert cst.LINE_START in out["ledger"]


def test_an_island_former_and_a_strong_bus_gfl_unit_are_left_byte_identical(
    user_and_db,  # noqa: F811
):
    """R7 and P6: with a silent profile, a strong bus's GFL unit keeps its own Q control."""
    project = _make(user_and_db, name="Strong Hub")
    spec = yaml.safe_load((ce.campus_dir(project) / ce.CAMPUS_FILE).read_text())
    pv = _uid(project, "pv")
    spec["campus"]["units"][pv]["island"] = {
        "control": "gfl_pf",
        "pf_rated": _a(0.95),
        "cos_phi": _a(0.98),
    }
    (ce.campus_dir(project) / ce.CAMPUS_FILE).write_text(
        yaml.safe_dump(spec, sort_keys=False)
    )
    _run(project, sk=1000.0)
    prop = cst.proposal(project)
    assert _row(prop, pv)["band"] == "strong" and _row(prop, pv)["q_mode"] is None
    before = (
        (ce.campus_dir(project) / ce.CAMPUS_FILE).read_bytes(),
        ce._island_paths(project)[0].read_bytes(),
    )
    with pytest.raises(HTTPException) as exc:
        cst.apply(project)
    assert exc.value.status_code == 422 and "nothing to apply" in exc.value.detail
    assert (
        (ce.campus_dir(project) / ce.CAMPUS_FILE).read_bytes(),
        ce._island_paths(project)[0].read_bytes(),
    ) == before


def test_a_load_row_is_skipped():
    assert (
        cst._new_block("u", {}, {"control": "gfl_pq"}, {"mode": "load"}, 3.0, [])
        is None
    )


def test_a_gfl_fw_row_says_its_q_droop_goes_to_the_emt_model():
    lines = []
    row = {"mode": "gfl_fw", "q_mode": "q_of_v", "q_droop_pct": 4.0}
    block = cst._new_block(
        "b1",
        {"p_mw": {"value": 6.0}},
        {"control": "gfl_qu", "pf_rated": _a(0.95)},
        row,
        3.0,
        lines,
    )
    assert block["control"] == "gfl_fw" and block["fw_p_limit_mw"] == {
        "value": 6.0,
        "source": "assumed",
    }
    assert lines == [cst.LINE_FW_Q.format(unit="b1", droop=4.0)]


@pytest.mark.parametrize(
    "state, code",
    [("not_run", 409), ("stale", 409), ("incomplete", 422), ("not_evaluated", 422)],
)
def test_apply_refuses_a_proposal_that_is_not_ready(hub, monkeypatch, state, code):
    _run(hub)
    monkeypatch.setattr(
        cst, "proposal", lambda project: {"state": state, "reason": "why"}
    )
    before = _sidecar_of(hub)
    with pytest.raises(HTTPException) as exc:
        cst.apply(hub)
    assert exc.value.status_code == code and _sidecar_of(hub) == before


def test_no_apply_while_the_project_is_busy_and_its_positive_twin(hub, monkeypatch):
    """P4: the 409 busy refusal, then the same project applies once the job is gone."""
    _run(hub)
    monkeypatch.setattr(
        cit, "_project_busy", lambda project: "the project has a campus job running"
    )
    before = _sidecar_of(hub)
    with pytest.raises(HTTPException) as exc:
        cst.apply(hub)
    assert exc.value.status_code == 409 and _sidecar_of(hub) == before
    monkeypatch.setattr(cit, "_project_busy", lambda project: None)
    assert cst.apply(hub)["changes"]


def test_an_invalid_block_writes_neither_file(hub, monkeypatch):
    _run(hub)
    monkeypatch.setattr(
        cst, "_qu_points", lambda droop, band: [[1.2, 0.33], [0.9, 0.0]]
    )
    before = _sidecar_of(hub), _campus(hub)
    with pytest.raises(HTTPException) as exc:
        cst.apply(hub)
    assert exc.value.status_code == 422 and (_sidecar_of(hub), _campus(hub)) == before


def test_the_record_keeps_every_ledger_line_across_a_second_apply(hub):
    """P5: gfm_applied.json keeps the remote-credit and k_gfm_min lines; a later apply merges."""
    _run(hub)
    out = cst.apply(hub)
    rec = cit.applied_record(hub)
    remote = REMOTE_LINE
    assert remote in out["ledger"]
    k_line = cst.LINE_K_GFM.format(unit=_uid(hub, "bess"), k=1.0)
    assert (
        remote in rec["ledger"]
        and k_line in rec["ledger"]
        and rec["ledger"] == out["ledger"]
    )
    cit.record_applied(
        hub,
        [{"unit": "x", "field": "droop_pct", "from": 4.0, "to": 3.0}],
        ledger=["a new line"],
    )
    again = cit.applied_record(hub)
    assert again["ledger"] == [*out["ledger"], "a new line"]
    assert {c["unit"] for c in again["changes"]} == {_uid(hub, "pv"), "x"}


def test_the_card_binding_changes_with_each_input(hub):
    """P1: the digest's binding moves with the campus file, the sidecar, the strength table and
    the profile, so a card made before any of them changed is no longer current."""
    run = _run(hub)
    first = cst.fingerprint(hub)
    (run / ce.cs.STRENGTH_CSV).write_text((run / ce.cs.STRENGTH_CSV).read_text() + "\n")
    second = cst.fingerprint(hub)
    assert second["strength"] != first["strength"]
    side = ce._island_paths(hub)[0]
    side.write_text(side.read_text() + "\n")
    assert cst.fingerprint(hub)["sidecar"] != second["sidecar"]
    campus = ce.campus_dir(hub) / ce.CAMPUS_FILE
    campus.write_text(campus.read_text() + "\n")
    assert cst.fingerprint(hub)["campus"] != second["campus"]
    (run / ce.PROFILE_USED_FILE).write_text(
        json.dumps({"profile": "generic_assumed", "sha256": "x"})
    )
    assert cst.fingerprint(hub)["profile"] == "generic_assumed"


def test_the_card_binding_changes_with_the_profile_s_content(hub, monkeypatch):
    """12b-3: the same profile id with a changed file moves the binding (profile_sha256)."""
    _run(hub)
    first = cst.fingerprint(hub)
    monkeypatch.setattr(ce, "profile_fingerprint", lambda project, pid: "changed")
    second = cst.fingerprint(hub)
    assert second["profile"] == first["profile"]
    assert second["profile_sha256"] == "changed" != first["profile_sha256"]


def test_the_apply_lock_is_the_island_sidecar_s_lock(hub):
    """12b-3: the routes hold this lock from require_current to the write; it is the one the
    sidecar's PUT and PATCH take, so neither a second apply nor an edit runs in between."""
    lock = cst.apply_lock(hub)
    assert lock is ce._lock(ce._island_paths(hub)[0])
    assert lock.acquire(blocking=False)
    lock.release()


# ── the shared write tail (P3) ────────────────────────────────────────────────


def test_the_sidecar_is_written_before_the_campus_file(tmp_path, monkeypatch):
    import services.atomic_io as aio

    order = []
    monkeypatch.setattr(
        aio, "atomic_write_text", lambda path, text, *a, **k: order.append(path.name)
    )
    side, campus, study = (
        tmp_path / "island_config.json",
        tmp_path / "campus.yaml",
        tmp_path / "study.json",
    )
    study.write_text("{}")
    side.write_text("{}")
    campus.write_text("read")
    cit.write_island_files(side, campus, study, "{}", "new", "new")
    assert order == ["island_config.json", "campus.yaml"] and not study.is_file()


def test_a_failed_campus_write_restores_the_old_sidecar_and_keeps_the_study(
    tmp_path, monkeypatch
):
    import services.atomic_io as aio

    side, campus, study = (
        tmp_path / "island_config.json",
        tmp_path / "campus.yaml",
        tmp_path / "study.json",
    )
    side.write_text("old")
    campus.write_text("read")
    study.write_text("{}")
    real = aio.atomic_write_text

    def failing(path, text, *a, **k):
        if path == campus:
            raise OSError("disk full")
        return real(path, text, *a, **k)

    monkeypatch.setattr(aio, "atomic_write_text", failing)
    with pytest.raises(OSError):
        cit.write_island_files(side, campus, study, "old", "new", "new")
    assert side.read_text() == "old" and study.is_file()


# ── the exports read the applied modes (P7) ───────────────────────────────────


def test_the_psse_bundle_and_the_emt_workbook_carry_the_applied_modes(gfl_hub):
    from gridspine.drivers.campus_study import build_campus
    from gridspine.handoff import campus_bundle, emt_workbook, psse_pack

    _run(gfl_hub)
    bess, pv = _uid(gfl_hub, "bess"), _uid(gfl_hub, "pv")
    before = build_campus({"campus": _campus(gfl_hub)})
    assert psse_pack.grid_following(before, bess)  # GFL before the apply
    assert (
        emt_workbook.workbook(before)[0]["converters"]
        .pipe(lambda f: f.set_index(f.columns[0]) if bess not in f.index else f)
        .loc[bess, "control"]
        == "gfl_qu"
    )
    cst.apply(gfl_hub)
    campus = build_campus({"campus": _campus(gfl_hub)})
    assert not psse_pack.grid_following(campus, bess) and psse_pack.grid_following(
        campus, pv
    )
    rows = campus_bundle._gfm_rows(campus, bess, campus.island["units"][bess], 1, "1")
    assert {r["model"] for r in rows} == {"REGFM_A1"}  # gfm_droop
    frames, _ = emt_workbook.workbook(campus)
    conv = frames["converters"]
    by_unit = conv.set_index(conv.columns[0]) if bess not in conv.index else conv
    assert (
        by_unit.loc[bess, "control"] == "gfm_droop"
        and by_unit.loc[pv, "control"] == "gfl_qu"
    )


# ── the card binds what the rows come from (P1) ───────────────────────────────


def _edit(project, what):
    run = ce.campus_dir(project) / "run"
    if what == "strength":
        _run(project, sk=2.4 * _installed(project))
    elif what == "sidecar":
        side = ce._island_paths(project)[0]
        side.write_text(
            json.dumps(
                {
                    **json.loads(side.read_text()),
                    "units": {
                        **json.loads(side.read_text())["units"],
                        "pv": {"kind": "pv", "control": "gfl_pq", "pf_rated": _a(0.95)},
                    },
                }
            )
        )
    elif what == "campus":
        path = ce.campus_dir(project) / ce.CAMPUS_FILE
        path.write_text(path.read_text() + "\n# edited\n")
    elif what == "profile":
        (run / ce.PROFILE_USED_FILE).write_text(
            json.dumps({"profile": "generic_assumed", "sha256": "x"})
        )


@pytest.mark.parametrize("what", ["strength", "sidecar", "campus", "profile"])
def test_a_card_made_before_an_input_changed_is_refused_with_nothing_written(
    hub, monkeypatch, what
):
    from harness import edit_card

    _run(hub)
    monkeypatch.setattr(
        ce, "_stale", lambda project, d: False
    )  # the run's own pins are tested above
    monkeypatch.setattr(ce, "_grid_code_changed", lambda project, d: False)
    with edit_card.for_project(hub):
        card = edit_card.preview("campus_apply_control_strategy", {}, with_state=False)
        _edit(hub, what)
        before = (
            (ce.campus_dir(hub) / ce.CAMPUS_FILE).read_bytes(),
            ce._island_paths(hub)[0].read_bytes(),
        )
        with pytest.raises(HTTPException):
            edit_card.require_current(
                "campus_apply_control_strategy", {}, {"digest": card["digest"]}
            )
    assert (
        (ce.campus_dir(hub) / ce.CAMPUS_FILE).read_bytes(),
        ce._island_paths(hub)[0].read_bytes(),
    ) == before


def test_a_current_card_is_accepted_and_its_rows_read_back_after_the_apply(hub):
    from harness import edit_card

    _run(hub)
    with edit_card.for_project(hub):
        card = edit_card.preview("campus_apply_control_strategy", {}, with_state=False)
        edit_card.require_current(
            "campus_apply_control_strategy", {}, {"digest": card["digest"]}
        )
        cst.apply(hub)
    typed = [r for r in card["rows"] if r.get("role") == "typed"]
    assert typed and all(v is not None for v in cst.card_readback(hub, typed))


# ── review fixes ──────────────────────────────────────────────────────────────


def test_a_poc_row_with_a_bad_fault_level_is_missing_not_replaced(hub):
    """P2: the grid S_k''min stands in only for a PoC with no row at all."""
    pcc = str(_campus(hub)["pcc"]["bus"])
    _run(hub, extra=[(pcc, float("nan"), 0.0)])
    prop = cst.proposal(hub)
    assert prop["state"] == "incomplete" and prop["missing"] == [pcc]


def test_a_profile_slope_sets_the_droop_but_no_q_mode(hub, monkeypatch):
    """R8: a moderate or strong bus keeps its own Q control even when the profile states a slope."""
    monkeypatch.setattr(
        ce.cs,
        "load_grid_code",
        lambda pid, extra_dirs=(): {
            "q_v_slope_pct": {"value": 5.0, "clause": "a slope clause"}
        },
    )
    profile, _ = cst._profile(hub, PROFILE)
    assert profile.q_mode is None and profile.q_droop_pct == 5.0
    assert profile.clauses == {"q": "a slope clause"}


def test_q_mode_none_writes_no_q_control_even_without_a_block():
    """P6: no block, or a non-GFL one, is not given a Q control the proposal did not ask for."""
    row = {"mode": "gfl_qu", "q_mode": None}
    assert cst._new_block("u", {}, {}, row, 3.0, []) is None


def test_a_gfl_fw_unit_on_a_q_of_v_row_keeps_its_frequency_watt_control():
    lines = []
    row = {"mode": "gfl_qu", "q_mode": "q_of_v", "q_droop_pct": 4.0}
    assert cst._new_block("b1", {}, {"control": "gfl_fw"}, row, 3.0, lines) is None
    assert lines == [cst.LINE_FW_Q.format(unit="b1", droop=4.0)]


def test_files_that_disagree_on_a_units_control_are_refused(gfl_hub):
    """The sidecar's control differs from the campus file's: refused, nothing written."""
    side = ce._island_paths(gfl_hub)[0]
    config = json.loads(side.read_text())
    config["units"]["bess"]["control"] = "gfl_pq"
    config["units"]["bess"].pop("qu_points")
    side.write_text(json.dumps(config))
    _run(
        gfl_hub
    )  # the run of these files, so the refusal is not the run being out of date
    before = side.read_bytes(), (ce.campus_dir(gfl_hub) / ce.CAMPUS_FILE).read_bytes()
    with pytest.raises(HTTPException) as exc:
        cst.apply(gfl_hub)
    assert exc.value.status_code == 422 and "in the island data" in exc.value.detail
    assert (
        side.read_bytes(),
        (ce.campus_dir(gfl_hub) / ce.CAMPUS_FILE).read_bytes(),
    ) == before


def test_the_ledger_names_the_assumed_k_gfm_min_the_unit_holds(hub):
    path = ce.campus_dir(hub) / ce.CAMPUS_FILE
    spec = yaml.safe_load(path.read_text())
    spec["campus"]["units"][_uid(hub, "bess")]["island"]["k_gfm_min"] = _a(0.8)
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    _run(hub)
    assert (
        cst.LINE_K_GFM.format(unit=_uid(hub, "bess"), k=0.8)
        in cst.proposal(hub)["ledger"]
    )


def test_a_later_apply_keeps_the_gfm_settings_own_record_keys(hub):
    """P3: a control-strategy apply after a GFM-settings one keeps its recommendation_mtime."""
    cit.record_applied(
        hub,
        [],
        from_basis="the recommendation's current value",
        recommendation_mtime=12.5,
    )
    cit.record_applied(
        hub, [{"unit": "u", "field": "control", "from": "a", "to": "b"}], ledger=["l"]
    )
    rec = cit.applied_record(hub)
    assert (
        rec["recommendation_mtime"] == 12.5
        and rec["from_basis"] == "the recommendation's current value"
    )
    assert rec["ledger"] == ["l"]


def test_an_island_gfm_pv_without_k_gfm_min_is_labelled_assumed(hub):
    """GK A: propose() credits every R7 island GFM unit at 1.0 pu when it has no k, not only BESS."""
    path = ce.campus_dir(hub) / ce.CAMPUS_FILE
    spec = yaml.safe_load(path.read_text())
    pv = _uid(hub, "pv")
    spec["campus"]["units"][pv]["island"] = {
        "control": "gfm_droop",
        "pf_rated": _a(0.95),
        "droop_pct": _a(4.0),
        "q_droop_pct": _a(4.0),
        "tau_f_s": _a(0.1),
        "i_max_pu": _a(1.2),
    }
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    _run(hub)
    prop = cst.proposal(hub)
    assert _row(prop, pv)["mode"] == "gfm_droop"
    assert pv in prop["k_gfm_assumed"]
    assert cst.LINE_K_GFM.format(unit=pv, k=1.0) in prop["ledger"]


# ── mutant survivors ──────────────────────────────────────────────────────────


def _edit_campus(project, edit):
    path = ce.campus_dir(project) / ce.CAMPUS_FILE
    spec = yaml.safe_load(path.read_text())
    edit(spec["campus"])
    path.write_text(yaml.safe_dump(spec, sort_keys=False))


GFM_ROW = {
    "gfm_droop_pct_range": [3.0, 5.0],
    "h_s_range": [0.5, 10.0],
    "q_droop_pct": 4.0,
    "i_max_pu": 1.2,
}


@pytest.mark.parametrize("bad", ["nan", "inf"])
def test_one_non_finite_stage_makes_the_bus_missing(hub, bad):
    """P2: a NaN or inf worst-case S_k'' in any stage is missing, even beside a finite one."""
    bus = _bus(hub, "pv")
    _run(hub, extra=[(bus, float(bad), 0.0)])
    prop = cst.proposal(hub)
    assert prop["state"] == "incomplete" and prop["missing"] == [bus]


@pytest.mark.parametrize("drop_s_mva", [False, True])
def test_the_unit_mva_is_s_mva_else_p_mw(hub, drop_s_mva):
    """The fixture's units have s_mva != p_mw; without s_mva the unit's p_mw is its MVA."""
    pv = _uid(hub, "pv")
    if drop_s_mva:
        _edit_campus(hub, lambda c: c["units"][pv].pop("s_mva"))
    mva = cst._units(_campus(hub))[0]
    want = 8.0 if drop_s_mva else 8.0 / 0.95
    assert next(u.mva for u in mva if u.id == pv) == pytest.approx(want)
    _run(hub)  # sk = 2.5 x the installed MVA, s_mva or p_mw per unit
    assert _row(cst.proposal(hub), pv)["escr_worst"] == pytest.approx(2.5)


def test_a_gfl_bess_without_k_gfm_min_is_listed_as_assumed(gfl_hub):
    _run(gfl_hub)
    bess = _uid(gfl_hub, "bess")
    assert "k_gfm_min" not in _campus(gfl_hub)["units"][bess]["island"]
    assert cst.proposal(gfl_hub)["k_gfm_assumed"] == [bess]


@pytest.mark.parametrize("k", [0.8, {"value": 0.8, "source": "datasheet"}])
def test_a_gfm_unit_with_a_stated_k_gfm_min_is_not_assumed(hub, k):
    bess = _uid(hub, "bess")
    _edit_campus(hub, lambda c: c["units"][bess]["island"].update(k_gfm_min=k))
    _run(hub)
    prop = cst.proposal(hub)
    assert prop["state"] == "ready" and prop["k_gfm_assumed"] == []
    assert not any("k_gfm_min assumed" in line for line in prop["ledger"])


@pytest.mark.parametrize("sk", [0, -5.0, float("nan"), "n/a"])
def test_a_poc_fallback_without_a_usable_grid_sk_min_stays_missing(hub, sk):
    _edit_campus(hub, lambda c: c["pcc"].update(sk_min_mva=_a(sk)))
    _run(hub)
    pcc = str(_campus(hub)["pcc"]["bus"])
    prop = cst.proposal(hub)
    assert prop["state"] == "incomplete" and prop["missing"] == [pcc]


def test_a_contract_error_from_propose_is_a_422(hub, monkeypatch):
    import gridspine.static.control_strategy as gcs

    def refuse(*a, **k):
        raise ce.ContractError("a refused unit")

    monkeypatch.setattr(gcs, "propose", refuse)
    _run(hub)
    with pytest.raises(HTTPException) as exc:
        cst.proposal(hub)
    assert exc.value.status_code == 422 and exc.value.detail == "a refused unit"


def test_apply_leaves_a_gfm_unit_already_in_the_proposed_mode_alone(hub):
    bess = _uid(hub, "bess")
    _edit_campus(
        hub,
        lambda c: c["units"][bess]["island"].update(droop_pct=_a(3.0), tau_f_s=_a(0.2)),
    )
    _run(hub)
    before = _campus(hub)["units"][bess]["island"]
    out = cst.apply(hub)
    assert _campus(hub)["units"][bess]["island"] == before
    assert all(c["unit"] != bess for c in out["changes"])


@pytest.mark.parametrize("mode", ["gfm_droop", "gfm_vsm", "gfl_qu"])
def test_a_blocks_own_pf_rated_and_k_gfm_min_are_kept(mode):
    pf, k = {"value": 0.9, "source": "datasheet"}, {"value": 1.1, "source": "datasheet"}
    block = {"control": "gfl_pq", "pf_rated": pf, "k_gfm_min": k}
    row = {"mode": mode, "q_mode": "q_of_v", **GFM_ROW}
    new = cst._new_block("u", {}, block, row, 3.0, [])
    assert new["pf_rated"] == pf
    if mode != "gfl_qu":
        assert new["k_gfm_min"] == k


def test_a_gfl_fw_unit_on_a_gfl_fw_row_is_unchanged():
    lines = []
    row = {"mode": "gfl_fw", "q_mode": "q_of_v", "q_droop_pct": 4.0}
    assert cst._new_block("u", {}, {"control": "gfl_fw"}, row, 3.0, lines) is None
    assert lines == []


@pytest.mark.parametrize(
    "row, detail",
    [
        ({"mode": "gfm_x"}, "unit u: mode gfm_x is not one the island data holds"),
        (
            {"mode": "gfl_qu", "q_mode": "pf_fixed"},
            "unit u: Q mode pf_fixed is not one the island data holds",
        ),
    ],
)
def test_an_unknown_mode_or_q_mode_is_a_422(row, detail):
    with pytest.raises(HTTPException) as exc:
        cst._new_block("u", {}, {"control": "gfl_pq"}, row, 3.0, [])
    assert exc.value.status_code == 422 and exc.value.detail == detail


def test_apply_without_an_island_sidecar_is_a_422(hub):
    ce._island_paths(hub)[0].unlink()
    _run(hub)
    with pytest.raises(HTTPException) as exc:
        cst.apply(hub)
    assert exc.value.status_code == 422 and "no island sidecar" in exc.value.detail


def test_an_unchanged_unit_keeps_its_sidecar_entry_under_a_preset(gfl_hub):
    """The unchanged unit sorts before the changed BESS, so the loop must go on past it."""
    old = _uid(gfl_hub, "pv")
    _edit_campus(gfl_hub, lambda c: c["units"].update(APV=c["units"].pop(old)))
    _run(gfl_hub)
    pv = _uid(gfl_hub, "pv")
    want = next(
        c["to"]
        for c in cst._plan(gfl_hub)["changes"]
        if c["unit"] == pv and c["field"] == "qu_points"
    )
    _edit_campus(gfl_hub, lambda c: c["units"][pv]["island"].update(qu_points=_a(want)))
    side = ce._island_paths(gfl_hub)[0]
    config = json.loads(side.read_text())
    config["units"]["pv"] = {"kind": "pv", **_campus(gfl_hub)["units"][pv]["island"]}
    config["preset"] = "voltage_support"
    side.write_text(json.dumps(config))
    _run(gfl_hub)
    before = _sidecar_of(gfl_hub)["units"]["pv"]
    out = cst.apply(gfl_hub)
    assert {c["unit"] for c in out["changes"]} == {_uid(gfl_hub, "bess")}
    assert _sidecar_of(gfl_hub)["units"]["pv"] == before
    assert _sidecar_of(gfl_hub)["units"]["bess"]["preset"] is None


def test_the_island_byte_cap_refuses_above_and_passes_at_it(hub, monkeypatch):
    _run(hub)
    size = len(cst._plan(hub)["sidecar_text"].encode())
    monkeypatch.setattr(ce, "MAX_ISLAND_BYTES", size - 1)
    with pytest.raises(HTTPException) as exc:
        cst.apply(hub)
    assert exc.value.status_code == 422
    assert (
        exc.value.detail == f"the island config would be larger than {size - 1} bytes"
    )
    monkeypatch.setattr(ce, "MAX_ISLAND_BYTES", size)
    assert cst.apply(hub)["changes"]


def test_jsonable_lists_tuples_drops_non_finite_and_unwraps_numpy():
    import numpy as np

    out = cst._jsonable((1, (np.float64(2.5), float("nan")), np.float64("inf"), "x"))
    assert out == [1, [2.5, None], None, "x"]
    assert type(out[1][0]) is float
    assert cst._jsonable(float("-inf")) is None
    assert type(cst._jsonable(np.int64(3))) is int
    assert cst._jsonable(np.bool_(True)) is True


def test_a_converter_without_an_island_block_is_proposed_and_applied(hub):
    pv = _uid(hub, "pv")
    _edit_campus(hub, lambda c: c["units"][pv].pop("island"))
    side = ce._island_paths(hub)[0]
    config = json.loads(side.read_text())
    config["units"].pop("pv", None)
    side.write_text(json.dumps(config))
    _run(hub)
    assert _row(cst.proposal(hub), pv)["mode"] == "gfl_qu"
    cst.apply(hub)
    assert _campus(hub)["units"][pv]["island"]["control"] == "gfl_qu"


def test_a_card_row_for_a_missing_unit_reads_back_none(hub):
    row = {"role": "typed", "name": "GONE", "field": "droop_pct"}
    assert cst.card_readback(hub, [row]) == [None]


def test_the_binding_of_a_project_without_a_run_has_no_profile(hub):
    got = cst.fingerprint(hub)
    assert got["profile"] is None and got["profile_sha256"] is None
    assert got["strength"] is None and got["campus"]


def test_apply_takes_the_deadband_of_the_profile_the_run_was_held_to(hub, monkeypatch):
    real = ce.cs.load_grid_code

    def code(pid, extra_dirs=()):
        out = dict(real(pid, extra_dirs=extra_dirs))
        if pid == PROFILE:
            out["voltage_deadband_pct"] = 1.0
        return out

    monkeypatch.setattr(ce.cs, "load_grid_code", code)
    _run(hub)
    cst.apply(hub)
    got = _campus(hub)["units"][_uid(hub, "pv")]["island"]["qu_points"]["value"]
    assert got == cst._qu_points(4.0, 1.0)


# ── 12b-3: unreadable inputs, a manifest that is not a record (GK B (96) asks 2-4) ──


@pytest.mark.parametrize(
    "case, text, cls",
    [
        ("campus file a directory", None, IsADirectoryError),
        ("campus not a mapping", "campus: 5\n", TypeError),
        ("campus without units", "campus: {}\n", KeyError),
        ("units not a mapping", "campus: {units: []}\n", AttributeError),
        ("campus not YAML", "campus: [unclosed\n", yaml.YAMLError),
    ],
)
def test_each_unreadable_campus_file_is_a_logged_422(
    hub, monkeypatch, caplog, case, text, cls
):
    """Each class UNREADABLE names, raised by a campus file, is a 422 with its error kind and a
    logged traceback (the freshness check is held fresh so the file reaches the reader)."""
    _run(hub)
    monkeypatch.setattr(ce, "_stale", lambda project, d: False)
    campus = ce.campus_dir(hub) / ce.CAMPUS_FILE
    campus.unlink()
    if text is None:
        campus.mkdir()
    else:
        campus.write_text(text)
    with (
        caplog.at_level("WARNING", logger=cst.__name__),
        pytest.raises(HTTPException) as got,
    ):
        cst.proposal(hub)
    assert got.value.status_code == 422
    assert got.value.detail["error_kind"] == "control_strategy_input_unreadable"
    (rec,) = [r for r in caplog.records if r.name == cst.__name__]
    assert rec.exc_info and isinstance(rec.exc_info[1], cls)


def test_a_manifest_that_is_not_json_is_a_422(hub):
    run = _run(hub)
    (run / ce.cs.CAMPUS_MANIFEST).write_text("{not json")
    with pytest.raises(HTTPException) as got:
        cst.proposal(hub)
    assert got.value.status_code == 422
    assert got.value.detail["error_kind"] == "control_strategy_input_unreadable"


@pytest.mark.parametrize("text", ["[]", "null", '"x"', "3"])
def test_a_manifest_that_is_not_a_record_reads_unknown(hub, text):
    run = _run(hub)
    (run / ce.cs.CAMPUS_MANIFEST).write_text(text)
    prop = cst.proposal(hub)
    assert (
        prop["state"] == "unknown"
        and prop["rows"] == []
        and "manifest" in prop["reason"]
    )


@pytest.mark.parametrize("text", ["[]", "null"])
def test_apply_against_a_manifest_that_is_not_a_record_is_a_409(hub, text):
    run = _run(hub)
    (run / ce.cs.CAMPUS_MANIFEST).write_text(text)
    before = _sidecar_of(hub)
    with pytest.raises(HTTPException) as exc:
        cst.apply(hub)
    assert exc.value.status_code == 409 and _sidecar_of(hub) == before


@pytest.mark.parametrize(
    "make, kind",
    [
        (
            lambda: cst._unreadable(OSError("unreadable")),
            "control_strategy_input_unreadable",
        ),
        (
            lambda: cst._rerun_failed(RuntimeError("probe broke")),
            "control_strategy_rerun_failed",
        ),
    ],
)
def test_the_card_keeps_the_proposal_s_error_kind(hub, monkeypatch, make, kind):
    """The card path (card_rows through cit._card_refusal) keeps the 422's kind and message."""
    _run(hub)

    def refuse(project):
        raise make()

    monkeypatch.setattr(cst, "proposal", refuse)
    with pytest.raises(HTTPException) as got:
        cst.card_rows(hub)
    assert got.value.status_code == 422
    assert got.value.detail["error_kind"] == kind
    assert isinstance(got.value.detail["message"], str)
    assert "error_kind" not in got.value.detail["message"]


def test_a_rerun_failure_is_logged(hub, monkeypatch, caplog):
    from gridspine.drivers import campus_study as gcd

    _run(hub)

    def broken(run, units, buses):
        raise RuntimeError("probe broke")

    monkeypatch.setattr(gcd, "strength_rerun_campus", broken)
    with (
        caplog.at_level("WARNING", logger=cst.__name__),
        pytest.raises(HTTPException) as got,
    ):
        cst.proposal(hub)
    assert got.value.detail["error_kind"] == "control_strategy_rerun_failed"
    (rec,) = [r for r in caplog.records if r.name == cst.__name__]
    assert isinstance(rec.exc_info[1], RuntimeError)


@pytest.mark.parametrize(
    "make, kind",
    [
        (
            lambda: cst._unreadable(OSError("campus.yaml: unreadable")),
            "control_strategy_input_unreadable",
        ),
        (
            lambda: cst._rerun_failed(RuntimeError("probe broke")),
            "control_strategy_rerun_failed",
        ),
    ],
)
def test_the_read_tool_carries_the_error_kind(monkeypatch, make, kind):
    """Through loop.dispatch_tool_call, the proposal's 422 reaches the tool_error frame with its
    error kind."""
    from contextlib import contextmanager
    from types import SimpleNamespace

    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession
    from services import chat_tools

    @contextmanager
    def acting():
        yield "db", "user"

    monkeypatch.setattr(chat_tools, "_acting", acting)
    monkeypatch.setattr(
        chat_tools,
        "_gridspine_project",
        lambda db, user, pid: SimpleNamespace(name=pid),
    )

    def refuse(project):
        raise make()

    monkeypatch.setattr(cst, "proposal", refuse)
    frames = list(
        dispatch_tool_call(
            ChatSession(model="m"),
            {
                "id": "tu_1",
                "name": "campus_control_strategy",
                "input": {"project_id": "p"},
            },
            [],
            offered_tool_names={"campus_control_strategy"},
        )
    )
    kinds = [p.get("error_kind") for e, p in frames if e == "tool_error"]
    assert kinds == [kind], frames


def test_the_rerun_line_leads_the_service_lines(hub):
    """The rerun's own lines (here the fallback) come before the service's other lines."""
    _run(hub)
    ledger = cst.proposal(hub)["ledger"]
    fallback = next(
        i for i, line in enumerate(ledger) if line.startswith("no short-circuit rerun")
    )
    assert fallback < ledger.index(cst.LINE_NO_SERVICES)
