# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC 12 slice 12b-2: the control-strategy proposal on a real campus run carries R5's
short-circuit rerun (``gridspine.drivers.campus_study.strength_rerun_campus``), read from the same
run, and falls back to same-bus credit only on a rerun limitation. GK A conditions S4 and S5."""

import pytest
import yaml
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import control_strategy as cst
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401 - fixtures
from tests.test_campus_scan_and_grid_code_since_run import SETTINGS, _publish

NO_RERUN = "remote GFM not credited (no rerun)"


@pytest.fixture(autouse=True)
def _fresh_reruns():
    cst._RERUNS.clear()
    yield
    cst._RERUNS.clear()


@pytest.fixture
def ran(hub):  # noqa: F811
    """A campus run of the shared hub with a second PCC transformer, so no N-1 islands the
    converters' bus and its worst-case fault level is finite."""
    _publish(hub)
    ce.draft(hub)
    path = ce.campus_dir(hub) / ce.CAMPUS_FILE
    spec = yaml.safe_load(path.read_text())
    trafos = spec["campus"]["transformers"]
    twin = {k: v for k, v in trafos["GRID_IMPORT"].items() if k != "pypsa_name"}
    trafos["GRID_IMP_B"] = twin
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    ce.run(hub, {**SETTINGS, "profile": "pq_test"})
    return hub


def test_a_run_with_one_connection_is_judged_from_the_table_the_study_wrote(hub):  # noqa: F811
    """Issue 23: the shared hub as drafted, with its one transformer. No table by hand, so a renamed
    column or another list format in ``campus_strength.csv`` fails here."""
    import pandas as pd

    _publish(hub)
    ce.draft(hub)
    ce.run(hub, {**SETTINGS, "profile": "pq_test"})
    table = pd.read_csv(ce.campus_dir(hub) / "run" / ce.cs.STRENGTH_CSV)
    assert table["sk_worst_mva"].isna().all() and (table["sk_intact_mva"] > 0).all()
    prop = cst.proposal(hub)
    assert prop["state"] == "ready" and prop["missing"] == []
    (bus,) = table["bus"].unique()
    assert prop["cut_off"] == [{"bus": bus, "outages": ["GRID-MV-1"]}]
    sk = table["sk_intact_mva"].min()
    assert cst.LINE_INTACT.format(bus=bus, sk=sk) in prop["ledger"]
    assert all(r["escr_worst"] > 0 for r in prop["rows"])


def test_a_campus_run_carries_the_rerun_and_names_its_basis(ran, monkeypatch):
    from gridspine.drivers import campus_study as gcd

    seen = []
    real = gcd.strength_rerun_campus

    def spy(run, units, buses):
        seen.append(run)
        return real(run, units, buses)

    monkeypatch.setattr(gcd, "strength_rerun_campus", spy)
    prop = cst.proposal(ran)
    assert prop["state"] == "ready"
    assert seen == [ce.campus_dir(ran) / "run"]  # the run the proposal reads (S5)
    assert not any(NO_RERUN in r["note"] for r in prop["rows"])
    assert not any(line.startswith("no short-circuit rerun") for line in prop["ledger"])
    m = __import__("json").loads((seen[0] / ce.cs.CAMPUS_MANIFEST).read_text())
    assert prop["basis"] == {
        "campus_sha256": m["campus_sha256"],
        "network_sha256": m["network_sha256"],
        "rerun": "iec60909",
    }


def test_a_rerun_limitation_falls_back_to_same_bus_credit_and_says_why(
    ran, monkeypatch
):
    from gridspine.drivers import campus_study as gcd

    def limited(run, units, buses):
        raise gcd.RerunUnavailable(
            "the tie to the grid is normally open: no grid infeed to rerun against"
        )

    monkeypatch.setattr(gcd, "strength_rerun_campus", limited)
    prop = cst.proposal(ran)
    assert prop["state"] == "ready" and prop["basis"]["rerun"] == "same_bus_only"
    assert all(NO_RERUN in r["note"] for r in prop["rows"] if r["unit"] != "PoC")
    assert (
        "no short-circuit rerun (the tie to the grid is normally open: no grid infeed to rerun "
        "against): only a GFM unit on the GFL unit's own bus is credited; remote GFM units are not"
    ) in prop["ledger"]


@pytest.mark.parametrize(
    "exc",
    [
        "contract",
        "other",
    ],
)
def test_any_other_rerun_failure_is_a_422_never_a_silent_fallback(
    ran, monkeypatch, exc
):
    """S4: only RerunUnavailable falls back. A plain ContractError (the project changed since the
    run, a run file invalid) and any other exception (a run file unreadable) are a 422."""
    from gridspine.drivers import campus_study as gcd

    def broken(run, units, buses):
        if exc == "contract":
            raise ce.ContractError(
                "the project changed since this campus run was prepared"
            )
        raise RuntimeError("boom")

    monkeypatch.setattr(gcd, "strength_rerun_campus", broken)
    with pytest.raises(HTTPException) as got:
        cst.proposal(ran)
    assert got.value.status_code == 422
    if exc == "other":
        assert got.value.detail["error_kind"] == "control_strategy_rerun_failed"
        assert "boom" in got.value.detail["message"]
    else:
        assert "the project changed" in got.value.detail


def test_a_failure_inside_a_rerun_call_is_a_422(ran, monkeypatch):
    from gridspine.drivers import campus_study as gcd

    def builds(run, units, buses):
        def rerun(gfm):
            raise OSError("campus_hourly.csv: unreadable")

        return rerun, []

    monkeypatch.setattr(gcd, "strength_rerun_campus", builds)
    with pytest.raises(HTTPException) as got:
        cst.proposal(ran)
    assert got.value.status_code == 422
    assert got.value.detail["error_kind"] == "control_strategy_rerun_failed"
    assert "unreadable" in got.value.detail["message"]


def test_a_run_is_rerun_once_and_each_gfm_set_solved_once(ran, monkeypatch):
    """A GET, its card and its apply each propose: the rerun of one run is built once and each GFM
    set solved once, until a file the rerun reads changes."""
    from gridspine.drivers import campus_study as gcd

    built, solved = [], []
    real = gcd.strength_rerun_campus

    def spy(run, units, buses):
        built.append(run)
        one, lines = real(run, units, buses)

        def rerun(gfm):
            solved.append(frozenset(gfm))
            return one(gfm)

        return rerun, lines

    monkeypatch.setattr(gcd, "strength_rerun_campus", spy)
    first = cst.proposal(ran)
    n = len(solved)
    assert cst.proposal(ran) == first
    assert len(built) == 1 and len(solved) == n == len(set(solved))
    hourly = ce.campus_dir(ran) / "run" / gcd.HOURLY_CSV
    hourly.write_text(hourly.read_text() + "\n")
    cst.proposal(ran)
    assert len(built) == 2


def test_a_run_without_a_manifest_reads_unknown_and_proposes_nothing(ran):
    """S5 / 12b-3: ce._stale reads a missing manifest as fresh; the proposal fails closed."""
    (ce.campus_dir(ran) / "run" / ce.cs.CAMPUS_MANIFEST).unlink()
    prop = cst.proposal(ran)
    assert prop["state"] == "unknown" and prop["rows"] == [] and prop["basis"] is None
    with pytest.raises(HTTPException) as got:
        cst.apply(ran)
    assert got.value.status_code == 409


@pytest.mark.parametrize("broken", ["campus", "strength"])
def test_an_unreadable_input_is_a_422(ran, broken):
    """12b-3: an unreadable campus file or strength table is a 422, not a 500."""
    if broken == "campus":
        (ce.campus_dir(ran) / ce.CAMPUS_FILE).write_text("campus: [unclosed\n")
    else:
        (ce.campus_dir(ran) / "run" / ce.cs.STRENGTH_CSV).write_bytes(b"\xff\xfe\x00")
    with pytest.raises(HTTPException) as got:
        cst.proposal(ran)
    assert got.value.status_code == 422
    assert got.value.detail["error_kind"] == "control_strategy_input_unreadable"


def test_a_contract_refusal_inside_a_rerun_call_is_a_422_never_cached(ran, monkeypatch):
    from gridspine.drivers import campus_study as gcd

    def builds(run, units, buses):
        def rerun(gfm):
            raise ce.ContractError("no finite fault level at ['MV'] in any case")

        return rerun, []

    monkeypatch.setattr(gcd, "strength_rerun_campus", builds)
    for _ in range(2):
        with pytest.raises(HTTPException) as got:
            cst.proposal(ran)
        assert (
            got.value.status_code == 422 and "no finite fault level" in got.value.detail
        )


def test_the_cache_keeps_the_last_runs_and_drops_the_oldest(monkeypatch):
    keys = [(f"run{i}",) for i in range(cst._RERUNS_KEEP + 1)]
    monkeypatch.setattr(cst, "_rerun_key", lambda run, units, buses: keys[run])

    from gridspine.drivers import campus_study as gcd

    monkeypatch.setattr(
        gcd, "strength_rerun_campus", lambda run, units, buses: (None, [])
    )
    for i in range(cst._RERUNS_KEEP):
        cst._rerun(i, [], "PCC")
    assert list(cst._RERUNS) == keys[: cst._RERUNS_KEEP]
    cst._rerun(cst._RERUNS_KEEP, [], "PCC")
    assert list(cst._RERUNS) == keys[1:]
