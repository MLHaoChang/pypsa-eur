"""The control-settings sheet of the picked intent-comparison row, beside the campus packs (DC 10a, slice 2).

The pack listing shows the pick with its row-status counts and whether it is fresh, stale or unknown against the
latest campus run (unknown never reads fresh); the download serves only the two sheet files, checked against the
sha256 the pick recorded.
"""

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from fastapi import HTTPException

from db.models import User
from services import campus_electrical_service as ce
from services import project_registry
from services.compare import chosen_sheet as C
from services.compare.intent_table import LOAD_RULE
from tests import test_campus_electrical_service as _ces
from tests.test_chosen_sheet import FP, _record

hub, user_and_db, study = _ces.hub, _ces.user_and_db, _ces.study


def _pdir(row):
    return project_registry.project_dir(row)


def _run(row, network=FP["network_sha256"], grid=FP["grid_code"]):
    """A latest campus run whose manifest pins `network` and that was held to grid code `grid` (None leaves it out)."""
    run = _pdir(row) / ce.SUBDIR / "run"
    run.mkdir(parents=True, exist_ok=True)
    (run / ce.cs.CAMPUS_MANIFEST).write_text(json.dumps({"network_sha256": network}))
    if grid is not None:
        (run / ce.PROFILE_USED_FILE).write_text(
            json.dumps({"profile": grid, "sha256": "c" * 64})
        )


def _pick(row, intent="A", rows=None):
    return C.choose(_pdir(row), _record(rows=rows), intent)


def test_no_pick_lists_unknown_and_nothing_to_download(hub):
    _run(hub)
    s = ce.control_settings_sheet(hub)
    assert (
        s["chosen"] is False
        and s["state"] == C.UNKNOWN
        and s["files"] == []
        and s["error"] is None
    )
    assert s == {
        "chosen": False,
        "error": None,
        "state": C.UNKNOWN,
        "state_reason": None,
        "intent": None,
        "outcome": None,
        "sheet_ok": None,
        "sheet_flag_count": None,
        "chosen_at": None,
        "job_id": None,
        "status_counts": {
            "set": 0,
            "ok": 0,
            "flagged": 0,
            "not checked": 0,
            "needs EMT": 0,
        },
        "files": [],
    }
    with pytest.raises(HTTPException) as exc:
        ce.control_settings_file(hub, C.SHEET_CSV)
    assert exc.value.status_code == 404


def test_a_pick_matching_the_run_is_fresh_with_its_row_statuses(hub):
    _run(hub)
    chosen = _pick(hub, "B")
    s = ce.control_settings_sheet(hub)
    assert s["chosen"] is True and s["state"] == C.FRESH
    assert s["job_id"] == chosen["job_id"] == "job-1"
    assert (s["intent"], s["outcome"], s["sheet_ok"], s["sheet_flag_count"]) == (
        "B",
        chosen["outcome"],
        chosen["sheet_ok"],
        chosen["sheet_flag_count"],
    )
    rows = json.loads((C.sheet_dir(_pdir(hub)) / C.SHEET_JSON).read_text())["rows"]
    assert sum(s["status_counts"].values()) == len(rows) > 0
    for st in ce.SHEET_STATUSES:
        assert s["status_counts"][st] == sum(r["status"] == st for r in rows)
    assert [f["name"] for f in s["files"]] == [C.SHEET_CSV, C.SHEET_JSON]
    assert all(f["size"] > 0 for f in s["files"])


@pytest.mark.parametrize(
    "network, grid", [("f" * 64, FP["grid_code"]), (FP["network_sha256"], "other-code")]
)
def test_a_run_on_another_network_or_grid_code_marks_the_sheet_stale(
    hub, network, grid
):
    _pick(hub)
    _run(hub, network=network, grid=grid)
    assert ce.control_settings_sheet(hub)["state"] == C.STALE
    assert ce.control_settings_file(hub, C.SHEET_CSV)[2] == C.STALE
    _run(hub, network="f" * 64)  # a change the user made is named first
    s = ce.control_settings_sheet(hub)
    assert (s["state"], s["state_reason"]) == (C.STALE, "inputs")


@pytest.mark.parametrize("setup", ["no_run", "no_grid_code", "unpinned_network"])
def test_a_side_that_does_not_say_is_unknown_never_fresh(hub, setup):
    _pick(hub)
    if setup == "no_grid_code":
        _run(hub, grid=None)
    elif setup == "unpinned_network":
        _run(hub, network=None)
    s = ce.control_settings_sheet(hub)
    assert s["chosen"] is True and s["state"] == C.UNKNOWN


def test_a_flagged_pick_of_a_failing_row_says_so(hub):
    from tests.test_chosen_sheet import _row as _crow
    from tests.test_control_settings import _sheet

    sheet = _sheet()
    sheet["ok"] = False
    sheet["flags"] = ["a check failed"]
    row = _crow("A", sheet=sheet) | {"outcome": "fail"}
    _run(hub)
    _pick(hub, "A", rows=[row])
    s = ce.control_settings_sheet(hub)
    assert (s["outcome"], s["sheet_ok"], s["sheet_flag_count"]) == ("fail", False, 1)


@pytest.mark.parametrize(
    "name, media", [(C.SHEET_CSV, "text/csv"), (C.SHEET_JSON, "application/json")]
)
def test_the_download_serves_the_picked_bytes(hub, name, media):
    _run(hub)
    chosen = _pick(hub)
    data, got_media, state = ce.control_settings_file(hub, name)
    assert hashlib.sha256(data).hexdigest() == chosen["files"][name]
    assert got_media.startswith(media) and state == C.FRESH


@pytest.mark.parametrize(
    "name", ["chosen.json", "../network.nc", "control_settings.txt", ""]
)
def test_only_the_two_sheet_files_are_served(hub, name):
    _pick(hub)
    with pytest.raises(HTTPException) as exc:
        ce.control_settings_file(hub, name)
    assert exc.value.status_code == 404


def test_a_sheet_file_changed_after_the_pick_is_refused_and_listed_unreadable(hub):
    _run(hub)
    _pick(hub)
    (C.sheet_dir(_pdir(hub)) / C.SHEET_CSV).write_text("id\nchanged\n")
    with pytest.raises(HTTPException) as exc:
        ce.control_settings_file(hub, C.SHEET_JSON)
    assert exc.value.status_code == 409 and "pick the row again" in exc.value.detail
    s = ce.control_settings_sheet(hub)
    assert (
        s["chosen"] is False
        and s["state"] == C.UNKNOWN
        and s["files"] == []
        and "pick the row again" in s["error"]
    )


def test_the_psse_listing_carries_the_sheet_with_or_without_a_run(hub):
    assert ce.psse_bundles(hub)["control_settings"]["chosen"] is False
    _pick(hub)
    listing = ce.psse_bundles(hub)
    assert listing["has_run"] is False
    assert (
        listing["control_settings"]["chosen"] is True
        and listing["control_settings"]["state"] == C.UNKNOWN
    )


def test_the_route_serves_the_file_with_its_state(
    client, _auth_db, seeded_identity, monkeypatch
):
    _engine, session_local = _auth_db
    with session_local() as db:
        project_registry.create_root(
            db, db.get(User, seeded_identity["user_id"]), "Sheet Hub"
        )
    calls = []

    def fake(project, name):
        calls.append(name)
        media = "text/csv; charset=utf-8" if name == C.SHEET_CSV else "application/json"
        return bodies[name], media, C.STALE

    monkeypatch.setattr(ce, "control_settings_file", fake)
    bodies = {C.SHEET_CSV: b"id,status\r\n", C.SHEET_JSON: b'{"rows": []}\n'}
    resp = client.get(
        f"/api/campus-electrical/Sheet Hub/control-settings/{C.SHEET_CSV}"
    )
    assert resp.status_code == 200, resp.text
    assert resp.content == b"id,status\r\n" and calls == [C.SHEET_CSV]
    assert resp.headers["x-sheet-state"] == C.STALE
    assert C.SHEET_CSV in resp.headers["content-disposition"]
    # GK B (90) R1: the route serves the file it was asked for, never the CSV for the JSON.
    resp = client.get(
        f"/api/campus-electrical/Sheet Hub/control-settings/{C.SHEET_JSON}"
    )
    assert resp.status_code == 200, resp.text
    assert resp.content == b'{"rows": []}\n' and calls == [C.SHEET_CSV, C.SHEET_JSON]
    assert resp.headers["content-type"].startswith("application/json")
    assert C.SHEET_JSON in resp.headers["content-disposition"]


def test_a_pick_with_no_file_record_is_refused_not_a_500(hub, monkeypatch):
    _pick(hub)
    monkeypatch.setattr(C, "read_chosen", lambda d: {"fingerprint": dict(FP)})
    with pytest.raises(HTTPException) as exc:
        ce.control_settings_file(hub, C.SHEET_CSV)
    assert exc.value.status_code == 409


def test_a_failing_sheet_degrades_its_block_not_the_pack_listing(hub, monkeypatch):
    def boom(project):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(ce, "control_settings_sheet", boom)
    listing = ce.psse_bundles(hub)
    assert listing["has_run"] is False and listing["bundles"] == []
    assert (
        listing["control_settings"]["chosen"] is False
        and "disk on fire" in listing["control_settings"]["error"]
    )
    assert listing["control_settings"]["state"] == C.UNKNOWN


def test_a_copy_or_bundle_carries_no_pick_and_lists_no_sheet(
    client, api_project, project_storage_dir, project_row
):
    """GK A (50): the pick is bound to a run the copy never held, so none of its three files travels."""
    import io
    import zipfile

    name = api_project("sheet-copy-base")
    C.choose(project_storage_dir(name), _record(), "A")
    names = (C.CHOSEN_FILE, C.SHEET_JSON, C.SHEET_CSV)
    assert all((project_storage_dir(name) / C.SUBDIR / n).is_file() for n in names)

    r = client.get(f"/api/projects/{name}/bundle")
    assert r.status_code == 200
    members = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert not [m for m in members if m.rsplit("/", 1)[-1] in names]

    r = client.post(
        f"/api/projects/{name}/scenarios", json={"name": "sheet-copy-child"}
    )
    assert r.status_code in (200, 201), r.text
    child = project_storage_dir("sheet-copy-child")
    assert not any((child / C.SUBDIR / n).exists() for n in names)
    s = ce.control_settings_sheet(project_row("sheet-copy-child"))
    assert s["chosen"] is False and s["error"] is None and s["files"] == []


def test_a_recorded_file_that_is_gone_is_refused_409(hub, monkeypatch):
    """GK B (90) R2: the pick reads whole, then its file is gone before it is served: 409, never a 500."""
    chosen = _pick(hub)
    monkeypatch.setattr(C, "read_chosen", lambda d: chosen)
    (C.sheet_dir(_pdir(hub)) / C.SHEET_CSV).unlink()
    with pytest.raises(HTTPException) as exc:
        ce.control_settings_file(hub, C.SHEET_CSV)
    assert exc.value.status_code == 409 and "cannot be read" in exc.value.detail


@pytest.mark.parametrize(
    "action",
    [
        lambda p: ce.control_settings_sheet(p),
        lambda p: ce.control_settings_file(p, C.SHEET_CSV),
    ],
)
def test_both_refuse_a_project_of_another_kind(study, action):
    """GK B (90) R3: the sheet belongs to the campus study of a capacity-expansion project."""
    with pytest.raises(HTTPException) as exc:
        action(study)
    assert exc.value.status_code == 409
    assert exc.value.detail["error_kind"] == "campus_wrong_project_kind"


# ── a pick from before the transformer was in the compared costs (E8-01, C7) ──

#: `chosen_sheet.choose` as master wrote it before the fix, for the 24 h campus of `test_sizing_loop_runner.py`
#: (link `trafo` picked at 125 MVA, cost 68,090,177 EUR a year without the transformer).
OLD_PICK = Path(__file__).parent / "fixtures" / "chosen_sheet_before_e8_01"


def _old_pick(row, *, same_network=True, load=None, electrolyser=False, **link):
    """The project's saved network with link `trafo` as given, and the old pick made on it."""
    import pypsa

    d = _pdir(row)
    d.mkdir(parents=True, exist_ok=True)
    n = pypsa.Network()
    n.add("Bus", ["poc", "mv"])
    n.add("Link", "other", bus0="poc", bus1="mv", capital_cost=9.0)
    n.add(
        "Link",
        "trafo",
        bus0="poc",
        bus1="mv",
        **{"p_nom_extendable": True, "p_nom_max": 125.0, **link},
    )
    if load is not None:
        n.add("Load", "dc", bus="mv", p_set=10.0, q_set=load)
    if electrolyser:
        n.add("Bus", "h2", carrier="H2")
        n.add("Link", "electrolyser", bus0="mv", bus1="h2", p_nom=5.0)
    n.export_to_netcdf(str(d / ce.NETWORK_FILE))
    sha = hashlib.sha256((d / ce.NETWORK_FILE).read_bytes()).hexdigest()
    shutil.copytree(OLD_PICK, C.sheet_dir(d))
    path = C.sheet_dir(d) / C.CHOSEN_FILE
    chosen = json.loads(path.read_text())
    chosen["fingerprint"]["network_sha256"] = sha if same_network else "e" * 64
    path.write_text(json.dumps(chosen))
    _run(
        row,
        network=chosen["fingerprint"]["network_sha256"],
        grid=chosen["fingerprint"]["grid_code"],
    )


@pytest.mark.parametrize(
    "link",
    [
        {"capital_cost": 100_000.0},
        {"overnight_cost": 1e6, "discount_rate": 0.07, "lifetime": 40.0},
        {"fom_cost": 5.0},
        {"p_nom_extendable": False, "p_nom": 110.0},
        # Below the need: the old loop resized a transformer the user fixed.
        {"p_nom_extendable": False, "p_nom": 90.0},
        {"p_nom_set": 110.0},
        {"p_nom_max": 110.0},
        {"p_nom": 130.0, "p_nom_max": 200.0},
        {"p_nom_min": 130.0, "p_nom_max": 200.0},
        # 110 MVA stands there and covers the need; the pick's loop offered library sizes only.
        {"p_nom": 110.0, "p_nom_max": 130.0},
    ],
    ids=lambda link: next(iter(link)),
)
def test_an_old_pick_the_new_cost_rule_can_move_is_out_of_date_with_its_reason(
    hub, link
):
    _old_pick(hub, **link)
    s = ce.control_settings_sheet(hub)
    assert s["chosen"] is True and s["error"] is None
    assert (s["state"], s["state_reason"]) == (C.STALE, "transformer_cost")
    assert ce.control_settings_file(hub, C.SHEET_CSV)[2] == C.STALE


@pytest.mark.parametrize(
    "link", [{}, {"p_nom": 40.0}, {"p_nom": 125.0}, {"p_nom_min": 125.0}]
)
def test_an_old_pick_the_new_cost_rule_cannot_move_stays_as_it_is(hub, link):
    _old_pick(hub, **link)
    s = ce.control_settings_sheet(hub)
    assert (s["state"], s["state_reason"]) == (C.FRESH, None)
    assert ce.control_settings_file(hub, C.SHEET_CSV)[2] == C.FRESH
    _run(hub, network="f" * 64)
    s = ce.control_settings_sheet(hub)
    assert (s["state"], s["state_reason"]) == (C.STALE, "inputs")


@pytest.mark.parametrize("why", ["changed", "gone", "damaged", "being written"])
def test_an_old_pick_whose_link_cannot_be_read_is_never_fresh(hub, why):
    import threading

    _old_pick(hub, same_network=why != "changed")
    nc = _pdir(hub) / ce.NETWORK_FILE
    if why == "gone":
        nc.unlink()
    elif why == "damaged":
        nc.write_bytes(b"not a network")
        path = C.sheet_dir(_pdir(hub)) / C.CHOSEN_FILE
        chosen = json.loads(path.read_text())
        chosen["fingerprint"]["network_sha256"] = hashlib.sha256(
            nc.read_bytes()
        ).hexdigest()
        path.write_text(json.dumps(chosen))
        _run(
            hub,
            network=chosen["fingerprint"]["network_sha256"],
            grid=chosen["fingerprint"]["grid_code"],
        )
    if why != "being written":
        s = ce.control_settings_sheet(hub)
        assert (s["state"], s["state_reason"]) == (C.UNKNOWN, "transformer_cost")
        return
    held, release = threading.Event(), threading.Event()

    def write():
        with ce._netcdf_lock():
            held.set()
            release.wait(30)

    writer = threading.Thread(target=write)
    writer.start()
    try:
        assert held.wait(10)
        assert ce.control_settings_sheet(hub)["state"] == C.UNKNOWN
    finally:
        release.set()
        writer.join()
    assert ce.control_settings_sheet(hub)["state"] == C.FRESH


def test_a_pick_made_since_never_reads_the_saved_network(hub, monkeypatch):
    _run(hub)
    _pick(hub)
    monkeypatch.setattr(
        ce, "_saved_link", lambda *a: pytest.fail("a new pick needs no network")
    )
    assert ce.control_settings_sheet(hub)["state"] == C.FRESH


@pytest.mark.parametrize(
    "row",
    [
        None,
        [],
        {"assets": []},
        {"assets": {"trafo": 125.0}},
        {"assets": {"trafo": {}}},
        {"assets": {"trafo": {"value": "x"}}},
        {"assets": {"trafo": {"value": 125.0}}, "checks": {"a": 1}},
    ],
)
def test_an_old_pick_with_a_damaged_row_reads_unknown(hub, row):
    _old_pick(hub)
    path = C.sheet_dir(_pdir(hub)) / C.CHOSEN_FILE
    path.write_text(json.dumps({**json.loads(path.read_text()), "row": row}))
    assert ce.control_settings_sheet(hub)["state"] == C.UNKNOWN
    assert ce.control_settings_file(hub, C.SHEET_CSV)[2] == C.UNKNOWN


@pytest.mark.parametrize("field", ["size", "need"])
def test_an_old_pick_with_a_number_too_large_for_a_float_reads_unknown(hub, field):
    _old_pick(hub)
    path = C.sheet_dir(_pdir(hub)) / C.CHOSEN_FILE
    chosen = json.loads(path.read_text())
    if field == "size":
        chosen["row"]["assets"]["trafo"]["value"] = 10**400
    else:
        check = next(c for c in chosen["row"]["checks"] if c["name"] == "transformer")
        check["value"] = 10**400
    path.write_text(json.dumps(chosen))
    s = ce.control_settings_sheet(hub)
    assert (s["state"], s["state_reason"]) == (C.UNKNOWN, "transformer_cost")
    assert ce.control_settings_file(hub, C.SHEET_CSV)[2] == C.UNKNOWN


def test_a_network_file_the_netcdf_library_refuses_reads_unknown(hub, monkeypatch):
    import xarray as xr

    def refuse(*a, **kw):
        raise RuntimeError("NetCDF: HDF error")

    _old_pick(hub)
    monkeypatch.setattr(xr, "open_dataset", refuse)
    s = ce.control_settings_sheet(hub)
    assert (s["state"], s["state_reason"]) == (C.UNKNOWN, "transformer_cost")


def test_a_row_without_one_grid_link_names_none():
    assert C.grid_link({"row": {"assets": {"q_ss": {}, "store:b": {}}}}) is None
    assert C.grid_link({"row": {"assets": {"a": {}, "b": {}}}}) is None
    assert (
        C.grid_link({"row": {"assets": {"a": {}, "charger:b": {}, "e_sm": {}}}}) == "a"
    )
    assert C.grid_link({}) is None


def test_a_sheet_that_cannot_be_checked_says_so_in_the_file(hub, monkeypatch):
    from services import out_of_date

    _run(hub)
    _pick(hub)
    fresh = ce.control_settings_file(hub, C.SHEET_CSV)[0]
    monkeypatch.setattr(ce, "_sheet_state", lambda *a: (C.UNKNOWN, "transformer_cost"))
    data, _media, state = ce.control_settings_file(hub, C.SHEET_CSV)
    words = out_of_date.words("intent comparison", "unknown")
    assert words.startswith("Not checked: ")
    assert (data, state) == (f"# {words}\n".encode() + fresh, C.UNKNOWN)


@pytest.mark.parametrize("name", [C.SHEET_CSV, C.SHEET_JSON])
def test_a_sheet_out_of_date_says_so_in_the_file(hub, name):
    from services import out_of_date

    _run(hub)
    _pick(hub)
    fresh = ce.control_settings_file(hub, name)[0]
    _run(hub, network="f" * 64)
    data, _media, state = ce.control_settings_file(hub, name)
    words = out_of_date.words("intent comparison")
    assert state == C.STALE
    if name == C.SHEET_CSV:
        assert data == f"# {words}\n".encode() + fresh
    else:
        assert json.loads(data) == {"freshness_note": words, **json.loads(fresh)}


def test_an_old_pick_that_counted_a_load_at_power_factor_1_is_out_of_date(hub):
    """LOAD-PF-2: a comparison from before the rule sized the converters for 0 Mvar of a load nobody gave one."""
    _old_pick(hub, load=0.0)
    s = ce.control_settings_sheet(hub)
    assert (s["state"], s["state_reason"]) == (C.STALE, "load_power_factor")
    path = C.sheet_dir(_pdir(hub)) / C.CHOSEN_FILE
    chosen = json.loads(path.read_text())
    chosen["row"]["load_rule"] = LOAD_RULE  # a pick made since
    path.write_text(json.dumps(chosen))
    s = ce.control_settings_sheet(hub)
    assert (s["state"], s["state_reason"]) == (C.FRESH, None)


@pytest.mark.parametrize("electrolyser", [True, False])
def test_a_pick_that_counted_a_link_at_power_factor_1_is_out_of_date(hub, electrolyser):
    """The comparison counted the open load already, but not what the electrolyser draws."""
    _old_pick(hub, load=0.0, electrolyser=electrolyser)
    path = C.sheet_dir(_pdir(hub)) / C.CHOSEN_FILE
    chosen = json.loads(path.read_text())
    chosen["row"]["load_rule"] = "power_factor"
    path.write_text(json.dumps(chosen))
    s = ce.control_settings_sheet(hub)
    want = (C.STALE, "load_power_factor") if electrolyser else (C.FRESH, None)
    assert (s["state"], s["state_reason"]) == want


def test_an_old_pick_with_a_stated_reactive_demand_keeps_its_state(hub):
    _old_pick(hub, load=3.0)
    s = ce.control_settings_sheet(hub)
    assert (s["state"], s["state_reason"]) == (C.FRESH, None)


@pytest.mark.parametrize("why", ["edited", "unreadable"])
def test_an_old_pick_whose_loads_cannot_be_read_now_is_not_called_fresh(
    hub, monkeypatch, why
):
    _old_pick(hub, load=3.0)
    monkeypatch.setattr(C, "cost_left_out", lambda *a: False)
    if why == "edited":  # the network on disk is no longer the compared one
        monkeypatch.setattr(ce, "_file_digest", lambda path: "another")
    else:
        monkeypatch.setattr(ce, "_read_sized_at_pf_one", _raise_os_error)
    s = ce.control_settings_sheet(hub)
    assert (s["state"], s["state_reason"]) == (C.UNKNOWN, "load_power_factor")


@pytest.mark.parametrize(
    "row",
    [{"cost_rule": 1, "assets": 5}, {"cost_rule": 1, "assets": [1]}, ["cost_rule"]],
)
def test_a_damaged_row_is_unknown_and_never_an_error(hub, row):
    _old_pick(hub, load=3.0)
    path = C.sheet_dir(_pdir(hub)) / C.CHOSEN_FILE
    chosen = json.loads(path.read_text())
    path.write_text(json.dumps({**chosen, "row": row}))
    s = ce.control_settings_sheet(hub)
    assert (s["state"], s["state_reason"]) == (C.UNKNOWN, "load_power_factor")


def _raise_os_error(*a):
    raise OSError("gone")
