"""Coherence 19 PR B (AC3): the data-centre preset carries kW per GPU.

GK B (92) GO conditions P1-P4 on both apply paths: the route the card's Apply preset
reads (`GET /results/business_case/preset`, then the client's PUT) and the chat path
(`preset_apply.plan` through `apply_business_case_preset`).
- P1: the preset's value passes the stored config's own check; an out-of-bounds one is
  refused, never stored.
- P2: one rule over values the case already holds (`presets.keep_stated`): the preset
  fills what is empty or assumed; a value the user stated stays.
- P3: the value carries its source and unit and reads as assumed.
- P4: a new kW per GPU makes a stored business-case report stale (its inputs digest);
  the network fingerprint does not move.
"""

from __future__ import annotations

import copy
import json
import pathlib
import shutil

import pytest

from harness import confirm, edit_card, edit_card_business_case  # noqa: F401  (adapters)
from services import chat_tools
from services.business_case import preset_apply
from services.business_case import presets as P
from services.business_case.runner import config_digest, config_or_422, staleness
from tests.test_business_case_chat_tools import _digest, _refused
from tests.test_business_case_chat_tools import bc as _bc_fixture

bc = _bc_fixture

PRESET_URL = "/api/results/business_case/preset"
INPUTS_URL = "/api/results/business_case/inputs"
KW = 1.275
SOURCE = (
    "NVIDIA DGX H100 system datasheet: 10.2 kW maximum for 8 GPUs, "
    "server share included"
)


@pytest.fixture
def template(monkeypatch):
    import routers.results as R

    monkeypatch.setattr(R, "_active_template_meta", lambda: {"id": "eh_datacenter"})


@pytest.fixture
def broken_kw(tmp_path, monkeypatch):
    """A fixture preset folder whose gpu_cloud kW per GPU is 0: inside its own stated
    range, so only the stored config's check (`gt=0`) can refuse it."""
    d = tmp_path / "business_case_presets"
    shutil.copytree(P.PRESETS_DIR, d)
    p = d / "eh_datacenter.json"
    data = json.loads(p.read_text())
    data["variants"]["gpu_cloud"]["kw_per_gpu"].update(value=0.0, range_low=0.0)
    p.write_text(json.dumps(data))
    real = P._files
    monkeypatch.setattr(P, "_files", lambda _d: real(d))


def _stored() -> dict | None:
    return chat_tools.get_business_case(detail="inputs")["business_case"]


def _store(cfg: dict | None) -> None:
    import routers.results as R

    R.put_business_case_inputs(R.BusinessCaseIn(business_case=cfg), if_match=None)


def _gpu_hours(**kw) -> dict:
    line = next(
        ln.model_dump(mode="json")
        for ln in P.preset("eh_datacenter", "gpu_cloud", currency="EUR").lines
        if ln.name == "GPU-hours"
    )
    return {**line, **kw}


# ── P1 / P3: the value, its source and unit, and the stored config's check ────


def test_p3_gpu_cloud_carries_kw_per_gpu_with_its_source_unit_and_range():
    a = P.kw_per_gpu("eh_datacenter", "gpu_cloud")
    assert (a.value, a.unit, a.source, a.source_year, a.status) == (
        KW,
        "kW/GPU",
        SOURCE,
        2023,
        "assumed",
    )
    assert a.range_low <= a.value <= a.range_high
    assert P.kw_per_gpu("eh_datacenter_staged", "gpu_cloud") == a
    assert P.kw_per_gpu("eh_datacenter", "colocation") is None  # no GPU-hour line
    with pytest.raises(LookupError):
        P.kw_per_gpu("eh_datacenter", "nope")


def test_p1_the_route_hands_the_value_and_the_put_stores_it(
    client, bc, template, session_state
):
    r = client.get(PRESET_URL, params={"variant": "gpu_cloud"})
    assert r.status_code == 200, r.text
    got = r.json()["business_case"]
    assert got["kw_per_gpu"] == KW and got["kw_per_gpu_assumed"]["source"] == SOURCE
    assert client.get(INPUTS_URL).json().get("business_case") is None  # read-only
    assert client.put(INPUTS_URL, json={"business_case": got}).status_code == 200
    stored = client.get(INPUTS_URL).json()["business_case"]
    assert stored["kw_per_gpu"] == KW
    assert stored["kw_per_gpu_assumed"]["unit"] == "kW/GPU"


def test_p1_the_chat_apply_stores_the_value(bc, template):
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    stored = _stored()
    assert stored["kw_per_gpu"] == KW
    assert stored["kw_per_gpu_assumed"]["source_year"] == 2023


def test_p1_an_out_of_bounds_value_is_refused_by_the_route_not_stored(
    client, bc, template, broken_kw
):
    r = client.get(PRESET_URL, params={"variant": "gpu_cloud"})
    assert r.status_code == 422
    d = r.json()["detail"]
    assert d["code"] == "business_case_inputs_invalid"
    assert d["errors"][0]["loc"] == ["kw_per_gpu"]
    assert "greater than 0" in d["errors"][0]["msg"]
    assert _stored() is None


def test_p1_an_out_of_bounds_value_is_refused_by_the_chat_apply_not_stored(
    bc, template, broken_kw
):
    d = _refused(preset_apply.plan, {"if_match": _digest(), "variant": "gpu_cloud"})
    assert d["error_kind"] == "business_case_inputs_invalid" and d["status"] == 422
    assert d["errors"][0]["loc"] == ["kw_per_gpu"]
    assert _stored() is None


def test_p1_the_stored_config_refuses_an_assumed_record_of_another_value():
    a = P.kw_per_gpu("eh_datacenter", "gpu_cloud").model_dump(mode="json")
    with pytest.raises(Exception) as e:
        config_or_422({"kw_per_gpu": 1.5, "kw_per_gpu_assumed": a})
    assert "describes another value" in str(e.value.detail)
    assert config_or_422({"kw_per_gpu": KW, "kw_per_gpu_assumed": a}).kw_per_gpu == KW


# ── P2: one rule over values the case already holds ─────────────────────────


def _new(**kw) -> dict:
    inputs = P.preset("eh_datacenter", "gpu_cloud", currency="EUR")
    a = P.kw_per_gpu("eh_datacenter", "gpu_cloud")
    return {
        "inputs": inputs.model_dump(mode="json"),
        "kw_per_gpu": a.value,
        "kw_per_gpu_assumed": a.model_dump(mode="json"),
        **kw,
    }


def _line(cfg: dict, name: str) -> dict:
    return next(ln for ln in cfg["inputs"]["lines"] if ln["name"] == name)


def test_p2_a_typed_revenue_price_and_a_stated_kw_stay():
    old = {
        "inputs": {"lines": [_gpu_hours(price=3.1, money_year=2026)]},
        "kw_per_gpu": 1.5,
    }
    out = P.keep_stated(old, _new())
    assert _line(out, "GPU-hours")["price"] == 3.1
    assert _line(out, "GPU-hours")["money_year"] == 2026
    assert (out["kw_per_gpu"], out["kw_per_gpu_assumed"]) == (1.5, None)
    assert config_or_422(out).kw_per_gpu == 1.5


def test_p2_an_empty_or_assumed_kw_takes_the_presets():
    assumed_old = {**P.kw_per_gpu("eh_datacenter", "gpu_cloud").model_dump(mode="json")}
    assumed_old.update(value=1.0, range_low=0.5)
    for old in (
        None,
        {"kw_per_gpu": None},
        {"kw_per_gpu": 1.0, "kw_per_gpu_assumed": assumed_old},
    ):
        out = P.keep_stated(old, _new())
        assert out["kw_per_gpu"] == KW and out["kw_per_gpu_assumed"]["value"] == KW


def test_p2_a_preset_without_kw_leaves_the_old_one():
    old = {"kw_per_gpu": 1.5}
    out = P.keep_stated(old, _new(kw_per_gpu=None, kw_per_gpu_assumed=None))
    assert out["kw_per_gpu"] == 1.5


def test_p2_cost_lines_follow_the_same_rule():
    new = _new()
    fac = _line(new, "Facility, shell and M&E")
    typed = {**fac, "price": 8.0e6, "money_year": 2026, "assumed": {}}
    out = P.keep_stated({"inputs": {"lines": [typed]}}, new)
    got = _line(out, "Facility, shell and M&E")
    assert (got["price"], got["money_year"]) == (8.0e6, 2026)
    assert "price" not in got["assumed"] and "life_years" in got["assumed"]
    # An assumed price is the preset's to replace.
    assumed = {**fac, "price": 1.0, "assumed": {"price": fac["assumed"]["price"]}}
    out = P.keep_stated({"inputs": {"lines": [assumed]}}, new)
    assert _line(out, "Facility, shell and M&E")["price"] == fac["price"]
    # A typed share on a share line stays.
    ins = {**_line(new, "Insurance"), "quantity": 0.02, "assumed": {}}
    out = P.keep_stated({"inputs": {"lines": [ins]}}, new)
    assert _line(out, "Insurance")["quantity"] == 0.02


@pytest.mark.parametrize(
    "change", [{"unit": "MWh"}, {"kind": "opex"}, {"quantity_source": "typed"}]
)
def test_p2_a_line_of_another_shape_is_the_presets(change):
    old = {"inputs": {"lines": [_gpu_hours(price=3.1, **change)]}}
    assert _line(P.keep_stated(old, _new()), "GPU-hours")["price"] is None


def test_p2_per_year_cells_stay_with_their_column():
    old = {"inputs": {"lines": [_gpu_hours(price_by_year={2030: 2.5})]}}
    got = _line(P.keep_stated(old, _new()), "GPU-hours")
    assert (got["price"], got["price_by_year"]) == (None, {2030: 2.5})


def test_p2_keep_stated_leaves_its_arguments_alone():
    old = {"inputs": {"lines": [_gpu_hours(price=3.1)]}, "kw_per_gpu": 1.5}
    new = _new()
    o, n = copy.deepcopy(old), copy.deepcopy(new)
    P.keep_stated(old, new)
    assert (old, new) == (o, n)


#: The P2 case table both twins read (GK B (94)): `presets.keep_stated` here and
#: `keepStated` in businessCaseModel.test.ts, so the two copies of the rule cannot drift.
_KEEP_STATED = json.loads(
    (
        pathlib.Path(__file__).resolve().parents[2]
        / "frontend/src/test/fixtures/keepStatedCases.json"
    ).read_text(encoding="utf-8")
)


@pytest.mark.parametrize(
    "case", _KEEP_STATED["cases"], ids=[c["name"] for c in _KEEP_STATED["cases"]]
)
def test_p2_the_shared_case_table(case):
    out = P.keep_stated(case["old"], case.get("preset", _KEEP_STATED["preset"]))
    got = {k: out.get(k) for k in ("kw_per_gpu", "kw_per_gpu_assumed")}
    assert {"lines": out["inputs"]["lines"], **got} == case["expected"]


def test_p2_the_chat_apply_keeps_a_typed_price_and_a_stated_kw(bc, template):
    _store({"inputs": {"lines": [_gpu_hours(price=3.1)]}, "kw_per_gpu": 1.5})
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    stored = _stored()
    assert (stored["kw_per_gpu"], stored["kw_per_gpu_assumed"]) == (1.5, None)
    assert _line(stored, "GPU-hours")["price"] == 3.1


def test_p2_the_chat_apply_replaces_an_assumed_kw(bc, template):
    a = P.kw_per_gpu("eh_datacenter", "gpu_cloud").model_dump(mode="json")
    a.update(value=1.0, range_low=0.5)
    _store({"inputs": {"lines": []}, "kw_per_gpu": 1.0, "kw_per_gpu_assumed": a})
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    assert _stored()["kw_per_gpu"] == KW


# ── P3: the card names its source and unit; an edit makes it stated ─────────


def test_p3_the_card_shows_the_unit_and_the_source_row(bc, template):
    card = preset_apply.plan({"if_match": _digest(), "variant": "gpu_cloud"})
    rows = {r["label"]: r for r in card["rows"]}
    assert rows["kw per gpu"]["unit"] == "kW/GPU"
    assert rows["kw per gpu"]["change"] == "set"
    assert rows["kw per gpu source"]["new"] == f"2023, assumed: {SOURCE}"
    stored = config_or_422(card["new"]).model_dump(mode="json")
    for r in card["rows"]:
        if r["path"][:1] in (["kw_per_gpu"], ["kw_per_gpu_assumed"]):
            assert preset_apply.read_cell(r, stored) == r["new"]


def test_p3_a_chat_edit_of_kw_makes_it_stated(bc, template):
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    chat_tools.set_business_case_lines(_digest(), set={"kw_per_gpu": 1.2})
    stored = _stored()
    assert (stored["kw_per_gpu"], stored["kw_per_gpu_assumed"]) == (1.2, None)


# ── P4: the report goes stale; the network fingerprint stays ────────────────


def _fingerprints(session_ctx, client):
    from services.workflow_tools import _network_input_fingerprint

    c = session_ctx(client)
    return _network_input_fingerprint(c), _network_input_fingerprint(c, exact=True)


def test_p4_a_new_kw_stales_a_report_on_its_inputs_digest():
    before = {"inputs": {"lines": [_gpu_hours(price=3.1)]}, "kw_per_gpu": None}
    after = config_or_422(P.keep_stated(before, _new())).model_dump(mode="json")
    report = {"inputs_digest": config_digest(before), "ic_assumptions_hash": "ic"}
    st = staleness(report, inputs_raw=after, ic_current=("ic", None))
    assert st["stale"] is True and st["changed"] == ["business_case_inputs"]
    # kW per GPU alone moves it: the same lines without it read current.
    same = {**after, "kw_per_gpu": None, "kw_per_gpu_assumed": None}
    report = {"inputs_digest": config_digest(same), "ic_assumptions_hash": "ic"}
    assert staleness(report, inputs_raw=after, ic_current=("ic", None))["stale"] is True


def test_p4_the_chat_apply_moves_the_digest(bc, template):
    """The chat path ends in the same PUT handler as the route; the route test below
    pins the fingerprint (reading a client session here would switch the chat's)."""
    _store({"inputs": {"lines": [_gpu_hours(price=3.1)]}})
    d0 = _digest()
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    assert _stored()["kw_per_gpu"] == KW
    assert _digest() != d0


def test_p4_the_route_apply_moves_the_digest_not_the_network(
    client, bc, template, session_ctx
):
    got = client.get(PRESET_URL, params={"variant": "gpu_cloud"}).json()
    no_kw = {**got["business_case"], "kw_per_gpu": None, "kw_per_gpu_assumed": None}
    assert client.put(INPUTS_URL, json={"business_case": no_kw}).status_code == 200
    d0 = client.get(INPUTS_URL).json()["digest"]
    fp = _fingerprints(session_ctx, client)
    r = client.put(
        INPUTS_URL,
        json={"business_case": got["business_case"]},
        headers={"If-Match": d0},
    )
    assert r.status_code == 200, r.text
    assert client.get(INPUTS_URL).json()["digest"] != d0
    assert _fingerprints(session_ctx, client) == fp


# ── P7: the mutants' edges ──────────────────────────────────────────────────


def test_p7_an_unknown_variant_names_itself():
    with pytest.raises(LookupError, match="has no business-case preset 'nope'"):
        P.kw_per_gpu("eh_datacenter", "nope")


def test_p7_keep_stated_takes_configs_without_lines_or_keys():
    assert P.keep_stated(None, {"kw_per_gpu": None}) == {
        "kw_per_gpu": None,
        "kw_per_gpu_assumed": None,
    }
    assert P.keep_stated({"inputs": {}}, {"inputs": {}})["inputs"] == {}
    # Raw lines may lack `assumed` and the per-year cells.
    old = {"inputs": {"lines": [{**_gpu_hours(price=3.1)}]}}
    for k in ("assumed", "price_by_year"):
        old["inputs"]["lines"][0].pop(k)
    new = _new()
    _line(new, "GPU-hours").pop("assumed")
    got = _line(P.keep_stated(old, new), "GPU-hours")
    assert (got["price"], got["price_by_year"]) == (3.1, {})
    assert config_or_422(P.keep_stated(old, new)).kw_per_gpu == KW


def test_p7_an_old_line_with_nothing_typed_leaves_the_presets_values():
    new = _new()
    fac = _line(new, "Facility, shell and M&E")
    old = {"inputs": {"lines": [{**fac, "price": None, "assumed": {}}]}}
    assert (
        _line(P.keep_stated(old, new), "Facility, shell and M&E")["price"]
        == (fac["price"])
    )


def test_p7_an_assumed_kw_stays_when_the_preset_has_none():
    a = P.kw_per_gpu("eh_datacenter", "gpu_cloud").model_dump(mode="json")
    old = {"kw_per_gpu": KW, "kw_per_gpu_assumed": a}
    out = P.keep_stated(old, _new(kw_per_gpu=None, kw_per_gpu_assumed=None))
    assert (out["kw_per_gpu"], out["kw_per_gpu_assumed"]) == (KW, a)


def test_p7_the_card_shows_a_stated_kw_kept_with_its_unit(bc, template):
    _store({"inputs": {"lines": []}, "kw_per_gpu": 1.5})
    card = preset_apply.plan({"if_match": _digest(), "variant": "gpu_cloud"})
    rows = {r["label"]: r for r in card["rows"]}
    assert rows["kw per gpu"]["change"] == "kept"
    assert rows["kw per gpu"]["unit"] == "kW/GPU"
    assert "kw per gpu source" not in rows


def test_p7_read_cell_of_the_source_row_without_a_record_is_none():
    row = {"path": ["kw_per_gpu_assumed"], "new": "x"}
    assert preset_apply.read_cell(row, None) is None
    assert preset_apply.read_cell(row, {"kw_per_gpu": 1.5}) is None


# ── DCCOH19B-Q7-1: a stated line the preset left out stays ────────────────


def _staff(**kw) -> dict:
    row = next(r for r in P.offered_rows("eh_datacenter") if r.label == "Staff")
    return {**row.line.model_dump(mode="json"), **kw}


def test_p2_the_chat_apply_keeps_a_stated_line_the_preset_lacks(bc, template):
    _store({"inputs": {"lines": [_staff(price=4.0, money_year=2026), _gpu_hours()]}})
    before = _line(_stored(), "Staff")
    card = preset_apply.plan({"if_match": _digest(), "variant": "gpu_cloud"})
    change = {r["label"]: r["change"] for r in card["rows"]}
    # The preset's own lines read replaced (stored before) or added, never kept.
    assert (change["GPU-hours"], change["IT hardware"]) == ("replaced", "added")
    staff = [r for r in card["rows"] if r["line"] == "Staff"]
    assert staff and {r["change"] for r in staff} == {"kept"}
    assert all(r["old"] == r["new"] for r in staff)
    assert "Staff" not in preset_apply.says(card["rows"])
    stored = config_or_422(card["new"]).model_dump(mode="json")
    for r in staff:
        assert preset_apply.read_cell(r, stored) == r["new"]
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    import routers.results as R  # the whole stored config: the chat read cuts lines

    whole = dict(R.get_business_case_inputs())["business_case"]
    names = [ln["name"] for ln in whole["inputs"]["lines"]]
    assert names.count("Staff") == 1 and names[-1] == "Staff"
    assert _line(whole, "Staff") == before


def test_p2_a_kept_line_leaves_the_presets_other_inputs_alone():
    new = _new()
    out = P.keep_stated({"inputs": {"lines": [_staff(price=4.0)]}}, new)
    assert {k: v for k, v in out["inputs"].items() if k != "lines"} == {
        k: v for k, v in new["inputs"].items() if k != "lines"
    }
    assert out["inputs"]["preset"] == new["inputs"]["preset"] is not None
    assert [ln["name"] for ln in out["inputs"]["lines"]][-1] == "Staff"
    # A config without inputs takes the kept line as its only one.
    assert P.keep_stated({"inputs": {"lines": [_staff(price=4.0)]}}, {})["inputs"] == {
        "lines": [_staff(price=4.0)]
    }


def test_p2_the_chat_apply_drops_an_unstated_line_the_preset_lacks(bc, template):
    _store({"inputs": {"lines": [_staff()]}})
    card = preset_apply.plan({"if_match": _digest(), "variant": "gpu_cloud"})
    assert {r["change"] for r in card["rows"] if r["line"] == "Staff"} == {"removed"}
    assert "removed: Staff" in preset_apply.says(card["rows"])


# ── kW per GPU is asked for a gpus_added reader as for a linked GPU-hour line ──


def test_to_ask_names_kw_per_gpu_for_a_gpus_added_reader():
    def asks(*lines) -> bool:
        case = {"inputs": {"lines": list(lines)}}
        return any(a.get("setting") == "kw_per_gpu" for a in preset_apply.to_ask(case))

    typed_gpu_h = _gpu_hours(quantity_source="typed", quantity=1.0, price=3.0)
    hw = {
        "name": "IT hardware",
        "kind": "capex",
        "category": "it_hardware",
        "unit": "unit",
        "quantity_source": "linked:gpus_added@1",
        "price": 8000.0,
    }
    assert asks(typed_gpu_h, hw)
    assert not asks(typed_gpu_h)
    assert not asks(typed_gpu_h, {**hw, "quantity_source": "linked:it_mw_added@1"})
    assert asks(_gpu_hours(price=3.0))  # the linked GPU-hour line still asks
