"""
LG-09: one US commercial/industrial TOU delivery tariff through the URDB importer.

The fixture is SYNTHETIC and URDB-shaped (owner decision LG09-LIPA: user-scoped
only; no published LIPA or URDB charge ships). Its structure follows a
three-period weekday/weekend tariff with a 15-minute demand interval. Expected
values are literals worked by hand from the fixture's invented numbers:

  June 2026 (Mon 1 June; 22 weekdays, 8 weekend days), 100 kW all month plus one
  15-minute spike to 500 kW on Tue 2026-06-16 14:00-14:15 (inside the weekday
  on-peak window 12:00-20:00).

  hours: off-peak 240, on-peak 176, intermediate 304 (= 720)
  kWh:   off 24 000, on 17 600 + 100 (spike), intermediate 30 400
  energy rate + adj: 0.02 / 0.06 / 0.04 USD/kWh -> 480 + 1 062 + 1 216 = 2 758.00
  energy, rate only:  0.01 / 0.05 / 0.03        -> 240 +   885 +   912 = 2 037.00
  demand (15 min): on-peak 500 kW x 40 + intermediate 100 kW x 10 = 21 000.00
  demand (hourly): on-peak hour mean (500+3x100)/4 = 200 kW x 40 + 100 x 10 = 9 000.00
  fixed: 2.00 USD/day x 30 = 60.00
"""

from __future__ import annotations

import copy
import json
import pathlib

import numpy as np
import pandas as pd
import pytest

from services.commercial.binding import tariff_currency_mismatch
from services.commercial.tariff_engine import rate
from services.library import urdb as U

FIXTURE = (
    pathlib.Path(__file__).parent
    / "fixtures"
    / "library"
    / "lipa_284_secondary_2026_synthetic.json"
)
CENT = 0.005


def _record() -> dict:
    return json.loads(FIXTURE.read_text())


def _june_trace() -> pd.DataFrame:
    idx = pd.date_range("2026-06-01", "2026-06-30 23:45", freq="15min")
    kw = np.full(len(idx), 100.0)
    kw[idx.get_loc(pd.Timestamp("2026-06-16 14:00"))] = 500.0
    return pd.DataFrame({"import_mw": kw / 1000.0, "export_mw": 0.0}, index=idx)


def _bill(tariff):
    return rate(_june_trace(), tariff, step_hours=0.25, timezone=None)


def test_lg09_02_a_short_spike_bills_on_the_15_minute_peak():
    tariff, refusals, _ = U.urdb_to_tariff(_record(), name="syn")
    assert refusals == []
    res = _bill(tariff)
    assert res.per_item["demand"] == pytest.approx(21000.00, abs=CENT)
    assert res.per_item["energy"] == pytest.approx(2758.00, abs=CENT)
    assert res.per_item["fixed"] == pytest.approx(60.00, abs=CENT)


def test_lg09_02_the_same_spike_bills_lower_on_an_hourly_interval():
    tariff, _, _ = U.urdb_to_tariff(_record(), name="syn")
    hourly = tariff.model_copy(
        update={
            "items": [
                it.model_copy(update={"settlement": "h"}) if it.kind == "demand" else it
                for it in tariff.items
            ]
        }
    )
    assert _bill(hourly).per_item["demand"] == pytest.approx(9000.00, abs=CENT)


def test_lg09_01_a_folded_rider_is_disclosed_not_silent():
    _, _, notes = U.urdb_to_tariff(_record(), name="syn")
    assert "rider_adj_folded_into_rate:energyratestructure" in notes
    clean = _record()
    for per in clean["energyratestructure"]:
        for t in per:
            t.pop("adj")
    tariff, _, notes = U.urdb_to_tariff(clean, name="syn")
    assert not any(n.startswith("rider_adj_folded_into_rate") for n in notes)
    assert _bill(tariff).per_item["energy"] == pytest.approx(2037.00, abs=CENT)


def _recipe():
    import importlib.util

    path = (
        pathlib.Path(__file__).resolve().parents[3]
        / ".scratch"
        / "library-gap-implementation"
        / "research"
        / "lg09_recipe.py"
    )
    spec = importlib.util.spec_from_file_location("lg09_recipe", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize(
    "kind,period,base,delta,matches",
    [
        ("energy", 1, 0.05, 5.0e-5, True),
        ("energy", 1, 0.05, 4.9e-5, True),
        ("energy", 1, 0.05, 5.1e-5, False),
        ("demand", 1, 40.0, 5.0e-3, True),
        ("demand", 1, 40.0, 4.9e-3, True),
        ("demand", 1, 40.0, 5.1e-3, False),
    ],
)
def test_lg09_01_recipe_tolerance_is_a_literal(kind, period, base, delta, matches):
    mod = _recipe()
    assert mod.ENERGY_TOL == 5e-5 and mod.DEMAND_TOL == 5e-3
    official = {"energy": [0.01, 0.05, 0.03], "demand": [0.0, 40.0, 10.0]}
    official[kind][period] = base + delta
    assert mod.compare_to_official(_record(), official) == (
        [] if matches else [f"{kind}.{period}"]
    )


def test_lg09_03_unsupported_minimum_and_a_folded_rider_together_give_no_total():
    rec = _record()
    rec["mincharge"] = 100.0
    with pytest.raises(U.UrdbRefused) as exc:
        U.urdb_to_tariff(rec, name="syn")
    assert [r["field"] for r in exc.value.refusals] == ["mincharge"]
    tariff, refusals, notes = U.urdb_to_tariff(rec, name="syn", accept_partial=True)
    assert tariff.unsupported_fields == ["mincharge"]
    assert "rider_adj_folded_into_rate:energyratestructure" in notes
    res = _bill(tariff)  # the consumer that shows the bill total
    assert res.total is None and not res.complete
    assert res.flags.get("tariff_incomplete") or any(res.flags.values())


def test_lg09_04_a_usd_tariff_is_refused_for_a_cad_or_eur_project_without_conversion():
    tariff, _, _ = U.urdb_to_tariff(_record(), name="syn")
    for cur in ("CAD", "EUR"):
        msg = tariff_currency_mismatch(tariff, cur)
        assert (
            msg is not None and "priced in USD" in msg and "Nothing is converted" in msg
        )
    assert tariff_currency_mismatch(tariff, "USD") is None


def test_a_tier_with_only_an_adj_bills_the_adj():
    rec = _record()
    rec["energyratestructure"][1] = [{"adj": 0.07, "unit": "kWh"}]
    tariff, _, _ = U.urdb_to_tariff(rec, name="syn")
    assert 0.07 in {
        round(p.rate, 6) for it in tariff.items if it.id == "energy" for p in it.periods
    }


def test_a_no_adj_import_stores_the_same_item_bytes_as_master():
    """The whole stored item (payload, meta and the digest over both) of a record with
    no adj equals master's: the digest below was computed with master's urdb.py."""
    from services.library import items as I

    rec = _record()
    for per in rec["energyratestructure"]:
        for t in per:
            t.pop("adj")
    tariff, _, notes = U.urdb_to_tariff(rec, name="syn")
    meta = {
        "source": "urdb",
        "provider": "OpenEI URDB",
        "notes": notes,
        "description": None,
    }
    digest = I.prepare_item(
        "tariff", "syn", tariff.model_dump(mode="json"), meta
    ).digest
    assert digest == "bbacbb5fdc953e5a5f9b5c2fbcea03abc91591c841cef42685d78de2debe0564"


def test_lg09_01_the_rider_note_reaches_the_chat_import_and_read_back(
    client, install_network, tmp_projects_dir
):
    from services import chat_tools, upload_service
    from tests.fixtures.investment_case.edge_15min import build_edge_15min

    install_network(build_edge_15min(), name="P")
    (tmp_projects_dir / "P").mkdir(parents=True, exist_ok=True)
    (tmp_projects_dir / "P" / "network.nc").write_bytes(b"")
    up = upload_service.add_upload(
        "P",
        json.dumps({"items": [_record()]}).encode(),
        "rate.json",
        "application/json",
    )
    out = chat_tools.DISPATCHERS["import_urdb_tariff"](
        file_id=up.file_id, name="syn_nam", valid_from="2026-01-01"
    )
    assert "rider_adj_folded_into_rate:energyratestructure" in out["notes"]
    assert all(len(n) < 80 for n in out["notes"])
    got = chat_tools.DISPATCHERS["get_library_item"](kind="tariff", name="syn_nam")
    assert "rider_adj_folded_into_rate:energyratestructure" in got["meta"]["notes"]


def test_the_import_changes_no_stored_tariff_bytes():
    """Default behaviour is unchanged: the same record gives the same tariff dump as
    on master (rate + adj), so a saved project and its sidecars keep their bytes."""
    tariff, _, _ = U.urdb_to_tariff(_record(), name="syn")
    rates = {
        it.id: sorted({round(p.rate, 6) for p in it.periods}) for it in tariff.items
    }
    assert rates["energy"] == [0.02, 0.04, 0.06]
    assert rates["demand"] == [0.0, 10.0, 40.0]
    assert "notes" not in tariff.model_dump(mode="json")


def test_lg09_05_import_save_reload_in_own_org_and_refuse_another(
    client, other_org_client
):
    body = {
        "urdb_response": _record(),
        "name": "syn_nam",
        "valid_from": "2026-01-01",
        "jurisdiction": "US",
    }
    r = client.post("/api/library/items/tariff/import_urdb", json=body)
    assert r.status_code == 200, r.text
    assert "rider_adj_folded_into_rate:energyratestructure" in r.json()["notes"]
    got = client.get("/api/library/items/tariff/syn_nam").json()
    assert got["meta"]["source"] == "urdb"
    assert "rider_adj_folded_into_rate:energyratestructure" in got["meta"]["notes"]
    assert got["payload"]["valid_from"] == "2026-01-01"
    assert {i["id"] for i in got["payload"]["items"]} == {"energy", "demand", "fixed"}
    assert other_org_client.get("/api/library/items/tariff/syn_nam").status_code == 404
    org = got["ref"].get("org_id") if isinstance(got["ref"], dict) else None
    if org:
        assert (
            other_org_client.get(
                "/api/library/items/tariff/syn_nam", params={"org_id": org}
            ).status_code
            == 403
        )
    assert copy.deepcopy(got["payload"]) == got["payload"]
