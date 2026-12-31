"""Business case 14: "Is this plant worth building?" (GK B (56) plan GO, B1-B9).

`apply_business_case_preset` (the template's preset, every default filled by the server),
the report's list of assumed defaults (stored report, workbook sheet, chat summary), and
the verdict the chat summary carries.
"""

from __future__ import annotations

import copy
import math

import pytest

from harness import confirm, edit_card, edit_card_business_case  # noqa: F401  (adapters)
from services import chat_tools
from services.business_case import presets as P
from services.business_case import preset_apply
from services.business_case.verdict import verdict
from services.chat_tools_schema import TOOL_ROUTES, TOOLS, safety_tier_for
from tests.test_business_case_chat_tools import _cite, _digest, _refused, _say
from tests.test_business_case_chat_tools import bc as _bc_fixture  # the `bc` fixture

bc = _bc_fixture  # pytest finds a fixture by its module name; the tests ask for `bc`

TOOL = "apply_business_case_preset"


@pytest.fixture
def template(monkeypatch):
    """The active project's template id, as `_active_template_meta` reads it."""
    import routers.results as R

    current = {"id": "eh_datacenter"}
    monkeypatch.setattr(R, "_active_template_meta", lambda: dict(current))
    return current


def _args(**kw) -> dict:
    return {"if_match": _digest(), **kw}


def _rows(card) -> dict:
    return {r["label"]: r for r in card["rows"]}


def _stored() -> dict:
    return chat_tools.get_business_case(detail="inputs")["business_case"]


# ── the catalogue ───────────────────────────────────────────────────────────


def test_the_tool_is_a_carded_write_on_the_preset_and_inputs_routes():
    tool = next(t for t in TOOLS if t["name"] == TOOL)
    assert tool["input_schema"]["required"] == ["if_match"]
    assert set(tool["input_schema"]["properties"]) == {"if_match", "variant", "rows"}
    assert safety_tier_for(TOOL) == "write"
    assert TOOL_ROUTES[TOOL] == [
        ("GET", "/api/results/business_case/preset"),
        ("PUT", "/api/results/business_case/inputs"),
    ]
    assert TOOL in confirm.ALWAYS_CARD_TOOLS and TOOL in edit_card.ADAPTERS


# ── B2: only members of the server's own lists ──────────────────────────────


@pytest.mark.parametrize(
    "kw",
    [
        {},
        {"variant": "gpu"},
        {"variant": ["gpu_cloud"]},
        {"variant": "gpu_cloud", "rows": ["Staff"]},
    ],
)
def test_a_variant_template_refuses_anything_but_one_of_its_variants(bc, template, kw):
    d = _refused(preset_apply.plan, _args(**kw))
    assert d["error_kind"] == "preset_variant_required" and d["status"] == 422
    assert d["variants"] == {
        "gpu_cloud": "GPU cloud (GPU-hour)",
        "colocation": "Colocation (wholesale)",
    } or set(d["variants"]) == {"gpu_cloud", "colocation"}


@pytest.mark.parametrize(
    "kw",
    [
        {},
        {"rows": []},
        {"rows": ["Staff", "Staff"]},
        {"rows": ["staff"]},
        {"rows": ("Staff",)},
        {"rows": ["Staff", 3]},
        {"rows": "Staff"},
        {"rows": ["Staff"], "variant": "x"},
    ],
)
def test_a_blank_table_refuses_anything_but_offered_labels_each_once(bc, template, kw):
    template["id"] = "eh_site"
    d = _refused(preset_apply.plan, _args(**kw))
    assert d["error_kind"] == "preset_rows_required" and d["status"] == 422
    assert d["offered"] == P.offered_labels("eh_site") and "Staff" in d["offered"]


def test_a_template_with_no_preset_offers_the_generic_rows(bc, template):
    template["id"] = "eh_ipp"
    assert not P.has_preset("eh_ipp")
    d = _refused(preset_apply.plan, _args())
    assert d["error_kind"] == "preset_rows_required"
    assert d["offered"] == P.offered_labels("eh_site")
    out = preset_apply.plan(_args(rows=["Product sales", "Staff"]))
    assert [ln["name"] for ln in out["new"]["inputs"]["lines"]] == [
        "Product sales",
        "Staff",
    ]


def test_extra_argument_keys_never_reach_the_write(bc, template):
    plain = preset_apply.plan(_args(variant="gpu_cloud"))
    forged = copy.deepcopy(plain["new"])
    forged["inputs"]["lines"][1]["price"] = 1.0
    extra = preset_apply.plan(
        _args(
            variant="gpu_cloud",
            business_case=forged,
            price=1.0,
            assumed={"price": {"value": 1.0}},
            citations=[{"line": "x"}],
        )
    )
    assert extra["new"] == plain["new"] and extra["rows"] == plain["rows"]


# ── the other refusals, each with its status ────────────────────────────────


def test_a_project_not_made_from_a_template_is_refused(bc, template):
    template.clear()
    d = _refused(preset_apply.plan, _args(variant="gpu_cloud"))
    assert d["error_kind"] == "template_not_known" and d["status"] == 422


def test_a_stale_if_match_is_business_case_changed(bc, template):
    d = _refused(preset_apply.plan, {"if_match": '"0" * 8', "variant": "gpu_cloud"})
    assert d["error_kind"] == "business_case_changed" and d["status"] == 412


@pytest.mark.parametrize("tag", ["", "*", None])
def test_if_match_is_required(bc, template, tag):
    d = _refused(preset_apply.plan, {"if_match": tag, "variant": "gpu_cloud"})
    assert d["error_kind"] == "business_case_if_match_required" and d["status"] == 422


def test_without_finance_inputs_the_currency_is_missing(bc, template):
    import routers.simulation as SIM

    SIM.put_finance(SIM.FinanceIn(finance=None), if_match=None)
    d = _refused(preset_apply.plan, _args(variant="gpu_cloud"))
    assert d["error_kind"] == "finance_inputs_missing" and d["status"] == 422


def test_a_moved_pack_is_preset_invalid(bc, template, monkeypatch):
    def moved(_f):
        raise P.PresetInvalid("eh_datacenter: pack 'a' is now 'b'")

    monkeypatch.setattr(P, "_pack", moved)
    d = _refused(preset_apply.plan, _args(variant="gpu_cloud"))
    assert d["error_kind"] == "preset_invalid" and d["status"] == 422


# ── B1: the card shows (and binds) everything the write stores ──────────────


def test_the_card_shows_variant_pack_every_line_value_source_and_kept_settings(
    bc, template
):
    import routers.results as R

    tid = _say(bc, "It sells at 45 USD/t.")
    chat_tools.set_business_case_lines(
        _digest(),
        {
            "inputs": {
                "lines": [
                    dict(
                        name="old line",
                        kind="revenue",
                        category="product_sale",
                        unit="t",
                        quantity=1.0,
                        price=45.0,
                        escalation="opex",
                    )
                ]
            },
            "kw_per_gpu": 1.2,
            "break_even_line": "old line",
        },
        citations=[_cite(tid, "45 USD/t", line="old line")],
    )
    card = edit_card.preview(TOOL, _args(variant="gpu_cloud"))
    rows = _rows(card)
    assert rows["preset"]["new"].startswith("eh_datacenter preset 'gpu_cloud'")
    stamp = P.pinned_pack("eh_datacenter")
    assert rows["defaults pack"]["new"] == stamp
    # A stated line the preset lacks stays (GK B P2), and so its break-even choice.
    assert rows["old line"]["change"] == "kept"
    assert rows["old line · price"]["new"] == rows["old line · price"]["old"] == 45.0
    assert rows["kw per gpu"]["change"] == "kept" and rows["kw per gpu"]["new"] == 1.2
    assert rows["break-even line"]["old"] == "old line"
    assert rows["break-even line"]["new"] == "old line"
    assert rows["GPU-hours · price"]["new"] == preset_apply.EMPTY
    assert "linked:it_energy@1" in rows["GPU-hours"]["new"]
    assert rows["Insurance · quantity"]["new"] == 0.005
    assert rows["Insurance · quantity"]["unit"] == "share/year"
    src = rows["Insurance · quantity source"]["new"]
    assert src.startswith(
        "2026, assumed: "
    )  # the year first: a long source is cut after it
    new = preset_apply.plan(_args(variant="gpu_cloud"))["new"]
    for ln in new["inputs"]["lines"]:  # every stored value and default is on the card
        assert ln["name"] in rows
        for col, a in (ln.get("assumed") or {}).items():
            assert rows[f"{ln['name']} · {col.replace('_', ' ')}"]["new"] == ln[col]
            assert (
                str(a["source_year"])
                in rows[f"{ln['name']} · {col.replace('_', ' ')} source"]["new"]
            )
    assert (
        R._state["solver_config"].business_case["inputs"]["lines"][0]["name"]
        == "old line"
    )


def test_a_pack_change_after_the_card_is_edit_preview_stale(bc, template, monkeypatch):
    card = edit_card.preview(TOOL, _args(variant="gpu_cloud"))
    edit_card.require_current(
        TOOL, _args(variant="gpu_cloud"), card
    )  # unchanged: passes
    monkeypatch.setattr(P, "pinned_pack", lambda _t, **_k: "other@2:sha256:" + "0" * 64)
    d = _refused(edit_card.require_current, TOOL, _args(variant="gpu_cloud"), card)
    assert d["error_kind"] == "edit_preview_stale" and d["status"] == 409


def test_a_template_change_after_the_card_is_refused(bc, template):
    card = edit_card.preview(TOOL, _args(variant="gpu_cloud"))
    template["id"] = "eh_h2_hub"
    d = _refused(edit_card.require_current, TOOL, _args(variant="gpu_cloud"), card)
    assert d["error_kind"] == "preset_variant_required"


# ── the write, through the same PUT ─────────────────────────────────────────


def test_apply_writes_through_the_put_and_the_receipt_verifies(
    bc, template, monkeypatch
):
    import routers.results as R
    from tests.test_edit_card import _dispatch

    seen = []
    put = R.put_business_case_inputs
    monkeypatch.setattr(
        R,
        "put_business_case_inputs",
        lambda body, if_match: seen.append(if_match) or put(body, if_match),
    )
    args = _args(variant="gpu_cloud")
    _f, cards, shown = _dispatch(bc["session"], TOOL, args)
    assert len(cards) == 1 and seen
    # A preset card's receipt is long, so the chat spills the result (receipt first).
    assert (
        "to_ask" in shown["spill"]["shape"]
        and "_edit_receipt" in shown["spill"]["shape"]
    )
    receipt = edit_card.receipt(cards[0]["edit_card"], args)
    assert receipt["outcome"] == "verified"
    stored = _stored()
    assert stored["inputs"]["preset"] == "eh_datacenter.gpu_cloud@1"
    assert stored["break_even_line"] == "GPU-hours"


def test_the_result_names_what_to_ask_and_each_default_compactly(bc, template):
    import json

    result = chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    assert result["digest"] == _digest() and result["lines"] == 7  # Q7-1
    asks = {
        (a.get("line") or a.get("setting"), a.get("column")) for a in result["to_ask"]
    }
    assert ("GPU-hours", "price") in asks and ("kw_per_gpu", None) not in asks
    # The IT hardware count is linked to the IT load (19b); its price is asked here
    # because this case is in USD and the pack row in EUR (never converted).
    assert ("IT hardware", "price") in asks and ("IT hardware", "quantity") not in asks
    assert ("Insurance", "share") not in asks  # a default is offered, never asked
    assert result["assumed_total"] == len(result["assumed"]) >= 4
    kw = [a for a in result["assumed"] if a.startswith("kW per GPU")]
    assert kw == [
        "kW per GPU: 1.275 kW/GPU (2023; NVIDIA DGX H100 system datasheet: "
        "10.2 kW maximum for 8 GPUs, server …)"
    ]
    assert all("(2026; " in a for a in result["assumed"] if a not in kw)
    assert len(json.dumps(result, default=str)) < 4000, (
        "the tool's own part fits one result"
    )
    summary = chat_tools.get_business_case()
    assert summary["to_ask"] == result["to_ask"]


def _config():
    import routers.results as R

    return copy.deepcopy(R._state["solver_config"].business_case)


def test_a_price_the_user_never_gave_stays_refused_after_the_preset(bc, template):
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    before = _config()
    d = _refused(
        chat_tools.set_business_case_lines, _digest(), set={"GPU-hours": {"price": 2.5}}
    )
    assert d["error_kind"] == "price_not_from_user" and d["status"] == 422
    tid = _say(bc, "Maybe around three dollars, I am not sure.")
    d = _refused(
        chat_tools.set_business_case_lines,
        _digest(),
        set={"GPU-hours": {"price": 2.5}},
        citations=[_cite(tid, "2.5 USD", line="GPU-hours", unit="USD/GPU_h")],
    )
    assert d["error_kind"] == "price_not_from_user"
    assert _config() == before, "nothing is written"


def test_keep_all_leaves_each_default_assumed(bc, template):
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    before = _config()
    tid = _say(bc, "GPU-hours sell at 2.5 USD/GPU_h.")
    chat_tools.set_business_case_lines(
        _digest(),
        set={"GPU-hours": {"price": 2.5}},
        citations=[_cite(tid, "2.5 USD/GPU_h", line="GPU-hours", unit="USD/GPU_h")],
    )
    after = _config()
    # S2: exactly that cell changed; every other value, default and line is ==.
    before["inputs"]["lines"][0]["price"] = 2.5
    assert after == before
    lines = {ln["name"]: ln for ln in after["inputs"]["lines"]}
    assert lines["Insurance"]["assumed"]["quantity"]["status"] == "assumed"
    assert lines["Insurance"]["assumed"]["quantity"]["source_year"] == 2026


def test_a_two_cell_set_changes_exactly_those_cells(bc, template):
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    before = _config()
    tid = _say(bc, "2.5 USD/GPU_h; IT hardware costs 30000 USD/unit.")
    out = preset_card = edit_card.preview(
        "set_business_case_lines",
        {
            "if_match": _digest(),
            "set": {"GPU-hours": {"price": 2.5}, "IT hardware": {"price": 30000}},
            "citations": [
                _cite(tid, "2.5 USD/GPU_h", line="GPU-hours", unit="USD/GPU_h"),
                _cite(tid, "30000 USD/unit", line="IT hardware", unit="USD/unit"),
            ],
        },
    )
    changed = {
        (r["line"], r["label"]) for r in out["rows"] if r["change"] != "unchanged"
    }
    assert changed == {
        ("GPU-hours", "GPU-hours · Price"),
        ("IT hardware", "IT hardware · Price"),
    }, preset_card["rows"]
    assert not any(r["change"] == "removed" for r in out["rows"])
    chat_tools.set_business_case_lines(
        _digest(),
        set={"GPU-hours": {"price": 2.5}, "IT hardware": {"price": 30000}},
        citations=[
            _cite(tid, "2.5 USD/GPU_h", line="GPU-hours", unit="USD/GPU_h"),
            _cite(tid, "30000 USD/unit", line="IT hardware", unit="USD/unit"),
        ],
    )
    before["inputs"]["lines"][0]["price"] = 2.5
    # The IT hardware count is linked (19b) and Staff is an offered row (Q7-1), so
    # the second cell is the IT hardware price, asked in a USD case.
    before["inputs"]["lines"][2]["price"] = 30000.0
    assert _config() == before


def test_a_non_price_cell_over_a_default_needs_the_users_words(bc, template):
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    before = _config()
    for value in (
        0.004,
        0.005,
    ):  # equal to the default still needs the user's word (S3)
        d = _refused(
            chat_tools.set_business_case_lines,
            _digest(),
            set={"Insurance": {"quantity": value}},
        )
        assert d["error_kind"] == "price_not_from_user" and d["status"] == 422
        assert d["reason"] == "no_citation"
        assert _config() == before
    tid = _say(bc, "Insurance is 0.004 share/year of capex.")
    chat_tools.set_business_case_lines(
        _digest(),
        set={"Insurance": {"quantity": 0.004}},
        citations=[
            _cite(
                tid,
                "0.004 share/year",
                line="Insurance",
                unit="share/year",
                column="quantity",
            )
        ],
    )
    ins = {ln["name"]: ln for ln in _config()["inputs"]["lines"]}["Insurance"]
    assert ins["quantity"] == 0.004 and "quantity" not in ins["assumed"]


def test_a_money_year_over_a_price_default_claims_the_price_too(
    bc, template, monkeypatch
):
    monkeypatch.setattr(
        preset_apply, "_currency", lambda _cfg: "EUR"
    )  # the pack's money
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    rows = {ln["name"]: ln for ln in _config()["inputs"]["lines"]}
    assert "price" in rows["Facility, shell and M&E"]["assumed"]
    tid = _say(bc, "Use 2025 money.")
    d = _refused(
        chat_tools.set_business_case_lines,
        _digest(),
        set={"Facility, shell and M&E": {"money_year": 2025}},
        citations=[
            _cite(
                tid,
                "2025",
                line="Facility, shell and M&E",
                unit="year",
                column="money_year",
            )
        ],
    )
    assert d["error_kind"] == "price_not_from_user" and d["reason"] == "no_citation"
    assert "price" in d["message"]


@pytest.mark.parametrize(
    "kw, kind, status",
    [
        ({"set": {"No such line": {"price": 1.0}}}, "business_case_set_invalid", 422),
        ({"set": {"GPU-hours": {"unit": "kg"}}}, "business_case_set_invalid", 422),
        # GK B F1: a numeric column outside SET_COLUMNS, never a KeyError 500.
        (
            {"set": {"GPU-hours": {"escalation": 0.02}}},
            "business_case_set_invalid",
            422,
        ),
        ({"set": {"GPU-hours": {"assumed": {}}}}, "business_case_set_invalid", 422),
        (
            {"set": {"GPU-hours": {"price": 1.0}}, "business_case": {"inputs": {}}},
            "business_case_set_invalid",
            422,
        ),
        (
            {"set": {"GPU-hours": {"price": 1.0}}, "clear": True},
            "business_case_set_invalid",
            422,
        ),
        ({}, "business_case_clear_invalid", 422),
        ({"set": {}}, "empty_edit", 422),
        ({"set": ["GPU-hours"]}, "business_case_set_invalid", 422),
        ({"set": {"GPU-hours": {"price": math.nan}}}, "business_case_set_invalid", 422),
        ({"set": {"GPU-hours": {"price": math.inf}}}, "business_case_set_invalid", 422),
        ({"set": {"GPU-hours": {"price": True}}}, "business_case_set_invalid", 422),
        (
            {"set": {"GPU-hours": {"price_by_year": {"x": 1.0}}}},
            "business_case_set_invalid",
            422,
        ),
        ({"set": {"GPU-hours": {}}}, "business_case_set_invalid", 422),
        (
            {"set": {"GPU-hours": {"money_year": 2025.5}}},
            "business_case_set_invalid",
            422,
        ),
        ({"set": {"kw_per_gpu": -1.0}}, "business_case_inputs_invalid", 422),
        ({"set": {"break_even_line": 3}}, "business_case_set_invalid", 422),
        ({"set": {"GPU-hours": {"price": 10**400}}}, "business_case_set_invalid", 422),
        ({"set": {"kw_per_gpu": 10**400}}, "business_case_set_invalid", 422),
        (
            {"set": {"GPU-hours": {"price_by_year": {"\u00b2": 1.0}}}},
            "business_case_set_invalid",
            422,
        ),
    ],
)
def test_each_bad_set_is_a_typed_refusal_and_writes_nothing(
    bc, template, kw, kind, status
):
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    before = _config()
    d = _refused(chat_tools.set_business_case_lines, _digest(), **kw)
    assert (d["error_kind"], d["status"]) == (kind, status), d
    assert _config() == before


def test_a_set_card_binds_its_values_and_its_digest(bc, template):
    # GK B F2: the card digest covers each row's new value.
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    tid = _say(
        bc, "2.5 USD/GPU_h, or maybe 3 USD/GPU_h. IT hardware costs 30000 USD/unit."
    )
    words = {2.5: "2.5 USD/GPU_h", 3.0: "3 USD/GPU_h"}

    def args(price, if_match=None):
        return {
            "if_match": if_match or _digest(),
            "set": {"GPU-hours": {"price": price}},
            "citations": [_cite(tid, words[price], line="GPU-hours", unit="USD/GPU_h")],
        }

    tool = "set_business_case_lines"
    card = edit_card.preview(tool, args(2.5))
    edit_card.require_current(tool, args(2.5), card)  # unchanged: passes
    d = _refused(edit_card.require_current, tool, args(3.0), card)
    assert d["error_kind"] == "edit_preview_stale" and d["status"] == 409
    # The card binds what it shows, not the if_match (edit_card._digest): an edit
    # to another line leaves it valid, and the call's own if_match is then stale.
    stale = _digest()
    chat_tools.set_business_case_lines(
        _digest(),
        set={"IT hardware": {"price": 30000}},
        citations=[_cite(tid, "30000 USD/unit", line="IT hardware", unit="USD/unit")],
    )
    assert _digest() != stale
    d = _refused(edit_card.require_current, tool, args(2.5, stale), card)
    assert d["error_kind"] == "business_case_changed" and d["status"] == 412
    edit_card.require_current(tool, args(2.5), card)  # same rows: still the card


def test_a_set_on_a_stale_digest_is_business_case_changed(bc, template):
    stale = _digest()
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    d = _refused(
        chat_tools.set_business_case_lines, stale, set={"GPU-hours": {"price": 1.0}}
    )
    assert d["error_kind"] == "business_case_changed" and d["status"] == 412


def test_a_set_and_the_whole_object_store_the_same_and_show_the_same_rows(bc, template):
    template["id"] = "eh_microgrid"
    chat_tools.apply_business_case_preset(_digest(), variant="microgrid")
    start = _config()
    tid = _say(bc, "Residential pays 0.25 USD/MWh.")
    cite = [
        _cite(tid, "0.25 USD/MWh", line="Energy tariff, residential", unit="USD/MWh")
    ]
    patch = {"Energy tariff, residential": {"price": 0.25}}
    whole = copy.deepcopy(start)
    next(
        ln
        for ln in whole["inputs"]["lines"]
        if ln["name"] == "Energy tariff, residential"
    )["price"] = 0.25
    by_set = edit_card.preview(
        "set_business_case_lines",
        {"if_match": _digest(), "set": patch, "citations": cite},
    )
    by_whole = edit_card.preview(
        "set_business_case_lines",
        {"if_match": _digest(), "business_case": whole, "citations": cite},
    )
    assert by_set["rows"] == by_whole["rows"]
    chat_tools.set_business_case_lines(_digest(), set=patch, citations=cite)
    via_set = _config()
    chat_tools.set_business_case_lines(_digest(), business_case=start)
    chat_tools.set_business_case_lines(_digest(), business_case=whole, citations=cite)
    assert _config() == via_set


def test_a_linked_preset_line_the_ic_ledger_prices_is_refused_at_run(bc, template):
    """B3: the clash is the run's own check (`_refuse_clashes`), the same for a preset
    stored here as for lines set by hand."""
    from models.business_case import BusinessCaseInputs
    from services.business_case import linked_outputs as L
    from services.finance.business_case import DoubleCount, build_business_case
    from services.finance.case import TemplateLine
    from tests.test_business_case_engine import _ic

    template["id"] = "eh_microgrid"
    chat_tools.apply_business_case_preset(_digest(), variant="microgrid")
    raw = _stored()["inputs"]
    for d in raw[
        "lines"
    ]:  # the asked values a run needs; the clash is refused before them
        if d["kind"] == "revenue":
            d.update(price=10.0, indexation=0.0)
    ln = next(
        x
        for x in BusinessCaseInputs.model_validate(raw).lines
        if x.quantity_source.startswith("linked:served_load")
    )
    inputs = BusinessCaseInputs(lines=[ln])
    ic = _ic(lines=(TemplateLine("eaas", "eaas_fee", 120.0, "export"),))
    out = L.Series(
        ln.quantity_source.split(":", 1)[1].rsplit("@", 1)[0], "MWh", {None: 10.0}, {}
    )
    with pytest.raises(DoubleCount) as e:
        build_business_case(
            ic, inputs, {x.name: out for x in inputs.lines if x.source == "linked"}
        )
    assert e.value.stream == "eaas_fee"


# ── B4: every default the report relies on ──────────────────────────────────


def _assumed_inputs():
    from models.business_case import BusinessCaseInputs

    return BusinessCaseInputs.model_validate(
        P.preset("eh_datacenter", "gpu_cloud", currency="EUR").model_dump()
    )


def test_the_report_lists_every_assumed_default_with_source_and_year():
    from services.business_case.runner import assumed_defaults

    inputs = _assumed_inputs()
    rows = assumed_defaults(inputs)
    want = sum(len(ln.assumed) for ln in inputs.lines)
    assert len(rows) == want >= 4
    for r in rows:
        assert r["source"] and isinstance(r["source_year"], int) and r["pack"]
        assert r["line"] in {ln.name for ln in inputs.lines}
    assert assumed_defaults(type(inputs)()) == []


def test_the_workbook_sheet_has_the_assumed_defaults_table():
    from openpyxl import Workbook

    from services.results_workbook.business_case import write_business_case_sheet

    report = {
        "basis": {"label": "the project on its own"},
        "kpis": {},
        "break_even": {},
        "pnl": {},
        "assumed": [
            {
                "line": "Insurance",
                "column": "quantity",
                "value": 0.005,
                "unit": "share/year",
                "source": "assumed; X",
                "source_year": 2026,
            }
        ],
    }
    wb = Workbook()
    ws = wb[write_business_case_sheet(wb, report, {"stale": False})]
    cells = [[c.value for c in row] for row in ws.iter_rows()]
    at = next(i for i, r in enumerate(cells) if r[0] == "Assumed default")
    assert cells[at + 1][:4] == [
        "Insurance (quantity)",
        0.005,
        "share/year",
        "assumed; X, 2026 (assumed)",
    ]
    report["assumed"] = []
    wb = Workbook()
    ws = wb[write_business_case_sheet(wb, report, {"stale": False})]
    cells = [[c.value for c in row] for row in ws.iter_rows()]
    at = next(i for i, r in enumerate(cells) if r[0] == "Assumed default")
    assert cells[at + 1][0] == "none: every value is the user's"


def test_the_summary_carries_the_assumed_list_its_total_and_the_verdict(
    bc, monkeypatch
):
    from tests.test_business_case_chat_tools import _report

    import routers.results as R

    rep = _report(project_npv={"value": 10.0, "status": "ok"})
    rep["assumed"] = [
        {
            "line": f"L{i}",
            "column": "price",
            "value": 1.0,
            "unit": "EUR/MW",
            "source": "S",
            "source_year": 2026,
        }
        for i in range(3)
    ]
    R._state["business_case_report"] = rep
    monkeypatch.setattr(R, "_bc_staleness_now", lambda s, ic_key=None: {"stale": False})
    out = chat_tools.get_business_case()
    assert out["assumed_total"] == 3
    assert out["assumed"][0] == "L0 price: 1 EUR/MW (assumed; S, 2026)"
    assert out["verdict"]["status"] == "worth_building"
    assert out["verdict"]["rests_on_defaults"] == ["L0", "L1", "L2"]


# ── B5: the verdict ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "npv, want",
    [
        ({"status": "ok", "value": 0.0}, "worth_building"),
        ({"status": "ok", "value": 1.0}, "worth_building"),
        ({"status": "ok", "value": -1e-9}, "not_worth_building"),
        ({"status": "ok", "value": math.nan}, "not_established"),
        ({"status": "ok", "value": math.inf}, "not_established"),
        ({"status": "ok", "value": None}, "not_established"),
        ({"status": "ok", "value": True}, "not_established"),
        (
            {"status": "not_established", "value": 5.0, "reason": "tax"},
            "not_established",
        ),
        (None, "not_established"),
    ],
)
def test_the_verdict_reads_only_an_established_project_npv(npv, want):
    kpis = {} if npv is None else {"project_npv": npv}
    v = verdict({"kpis": kpis})
    assert v["status"] == want
    if npv and npv.get("reason"):
        assert v["reason"] == "tax"


@pytest.mark.parametrize(
    "be, pct",
    [
        ({"status": "ok", "price_scale": 0.8, "price": 40.0}, -20.0),
        ({"status": "ok", "price_scale": 1.25, "price": 50.0}, 25.0),
        ({"status": "ok", "price_scale": math.inf, "price": math.inf}, None),
        ({"status": "ok", "price_scale": None, "price": None}, None),
        ({"status": "break_even_not_bracketed", "price_scale": 0.5}, None),
    ],
)
def test_the_break_even_change_is_finite_or_none(be, pct):
    import json

    flip = verdict({"kpis": {}, "break_even": be})["could_flip_it"]
    assert flip["change_to_npv_zero_pct"] == pct
    json.dumps(flip, allow_nan=False)  # never inf or NaN in the JSON


def test_a_verdict_without_defaults_says_none_and_quotes_the_figures():
    v = verdict(
        {
            "kpis": {
                "project_npv": {"status": "ok", "value": -3.0, "unit": "EUR"},
                "ebitda_margin_net": {"status": "ok", "value": 0.3},
            },
            "break_even": {
                "status": "ok",
                "line": "GPU-hours",
                "price_scale": 1.1,
                "basis": "project_post_tax_npv@wacc_nominal",
            },
            "assumed": [],
        }
    )
    assert v["status"] == "not_worth_building" and v["rests_on_defaults"] == []
    assert v["figures"]["project_npv"]["value"] == -3.0
    assert set(v["figures"]) == {"project_npv", "ebitda_margin_net"}
    assert v["basis"] == "project_post_tax_npv@wacc_nominal"
    assert v["could_flip_it"]["line"] == "GPU-hours"


@pytest.mark.parametrize(
    "report",
    [
        None,
        {},
        {"kpis": None, "break_even": None},
        {"kpis": {"project_npv": {"status": "not_established"}}},
        {"kpis": {"project_npv": None}, "break_even": {"line": "GPU-hours"}},
    ],
)
def test_a_report_missing_its_parts_reads_not_established_with_its_defaults(report):
    v = verdict(report)
    assert v["status"] == "not_established"
    assert v["reason"] == "project NPV not established"
    assert v["basis"] == "project post-tax NPV"
    assert set(v["figures"]) <= {"project_npv"}  # a part present is quoted
    assert v["could_flip_it"]["status"] == "not_established"
    assert v["could_flip_it"]["change_to_npv_zero_pct"] is None
    assert v["rests_on_defaults"] is None


# ── review and mutant follow-ups ────────────────────────────────────────────


@pytest.mark.parametrize("key, value", [("kw_per_gpu", 5.0), ("break_even_line", None)])
def test_a_set_key_that_is_both_a_setting_and_a_line_is_refused(key, value):
    # GK B N2: never read as the setting while a line has that name.
    from fastapi import HTTPException

    from services.business_case.chat_edit import apply_set

    old = {"inputs": {"lines": [{"name": key, "price": 1.0}]}}
    with pytest.raises(HTTPException) as e:
        apply_set(old, {key: value})
    assert e.value.detail["error_kind"] == "business_case_set_invalid"
    assert e.value.status_code == 422


def _set_refused(old, patch) -> str:
    from fastapi import HTTPException

    from services.business_case.chat_edit import apply_set

    with pytest.raises(HTTPException) as e:
        apply_set(old, patch)
    return e.value.detail["error_kind"]


def test_set_cells_clear_take_year_maps_and_refuse_other_shapes_typed():
    from services.business_case.chat_edit import apply_set

    old = {"inputs": {"lines": [{"name": "L", "unit": "t", "price": 1.0}]}}
    new, claimed = apply_set(old, {"L": {"price": None}})  # null clears a cell
    assert _lines_of(new)["L"]["price"] is None
    # No `assumed` on the line: nothing is claimed, and it stores an empty one.
    assert _lines_of(new)["L"]["assumed"] == {} and claimed == {}
    new, _c = apply_set(old, {"L": {"price_by_year": {"2030": 2}}})
    assert _lines_of(new)["L"]["price_by_year"] == {"2030": 2.0}
    new, _c = apply_set(old, {"break_even_line": None, "kw_per_gpu": None})
    assert new["break_even_line"] is None and new["kw_per_gpu"] is None
    new, _c = apply_set(old, {"break_even_line": "L"})
    assert new["break_even_line"] == "L"
    for patch in (
        {"L": {"price_by_year": [1.0]}},
        {"L": {"price_by_year": {"2030": None}}},
        {"L": {"price": "1.0"}},  # a text, never a TypeError 500
        {"L": 5},
        {"L": ["price"]},
    ):
        assert _set_refused(old, patch) == "business_case_set_invalid", patch


def _lines_of(doc) -> dict:
    return {ln["name"]: ln for ln in doc["inputs"]["lines"]}


def test_a_set_claims_only_its_defaults_group_in_the_cells_own_unit():
    from services.business_case.chat_edit import apply_set

    old = {
        "inputs": {
            "lines": [
                {
                    "name": "Q",
                    "unit": "t",
                    "money_year": 2020,
                    "assumed": {"quantity": {"value": 1.0}},  # no unit: the line's
                },
                {"name": "Y", "assumed": {"life_years": {"value": 20}}},  # no unit
                {"name": "P", "unit": "t", "assumed": {"price": {"value": 1.0}}},
            ]
        }
    }
    _new, claimed = apply_set(
        old,
        {
            "Q": {"quantity": 5, "life_years": 10},
            "Y": {"life_years": 25},
            "P": {"price_by_year": {"2030": 2.0}},
        },
    )
    # Only the overridden group (never life_years, never money_year beside a quantity).
    assert claimed["Q"] == {("quantity",): "t"}
    assert claimed["Y"] == {("life_years",): ""}
    # Each patched year of a price default's group (no money year stored: none).
    assert claimed["P"] == {("price_by_year", "2030"): ""}


def test_citation_matches_its_own_line_year_and_column_only():
    from services.business_case.chat_edit import _citation

    c = {"line": "L", "year": 2030}
    assert _citation(["not a citation", c], "L", 2030) is c
    assert _citation([c], "M", 2030) is None
    assert _citation([c], "L", None) is None
    assert _citation([c], "L", 2030, "quantity") is None


def test_a_cited_cell_is_read_in_its_columns_type_unit_and_money_year(monkeypatch):
    from services import run_intake
    from services.business_case.chat_edit import _cited

    seen = []

    def read(cites, fields, host):
        seen.append(fields["price"])
        return {"gaps": [], "rows": [{"value": 2025, "source": {"raw": 1, "a": 2}}]}

    monkeypatch.setattr(run_intake, "read", read)
    monkeypatch.setattr(run_intake, "describe_source", lambda _r: "said")
    host = type("H", (), {"get": lambda self: None})()
    cite = [{"line": "L", "column": "money_year", "turn_id": "t", "quote": "2025"}]
    got = _cited("L", {}, None, 2025, cite, host, None, column="money_year")
    assert got == {"source": {"a": 2}, "price_source": "said"}
    assert seen[-1]["native_type"] == "int" and seen[-1]["kind"] == "year"
    assert seen[-1]["unit_storage"] == ""  # no unit given: blank, never None
    line = {"unit": "t", "money_year": 2020}
    _cited("L", line, None, 2025, [{"line": "L"}], host, ("EUR", 2025))
    assert seen[-1]["native_type"] == "float" and seen[-1]["unit_storage"] == "EUR/t"
    assert seen[-1]["money"] == {"currency": "EUR", "money_year": 2020}


def test_card_rows_cite_new_and_claimed_cells_and_keep_the_rest(monkeypatch):
    from services.business_case import chat_edit as CE

    calls = []

    def cited(
        name, line, year, value, citations, host, money, column="price", unit=None
    ):
        calls.append((name, column, value, money, unit))
        return {"source": {"s": 1}, "price_source": f"cited {column}"}

    monkeypatch.setattr(CE, "_cited", cited)
    monkeypatch.setattr(CE, "_money", lambda _f: ("EUR", 2025))
    ln = {"name": "L", "kind": "revenue", "unit": "t", "price": 1.0, "quantity": 2.0}
    old = {"inputs": {"lines": [{**ln, "life_years": 5}]}}
    new = {"inputs": {"lines": [{**ln, "quantity": 3.0}]}}
    # No `claimed`: nothing is claimed; an unchanged value is no row, but an
    # unchanged price of a changed line is shown with its kept source.
    out = {r["field"]: r for r in CE.rows(old, new, [], None)}
    assert set(out) == {
        "inputs.lines.L.price",
        "inputs.lines.L.quantity",
        "inputs.lines.L.life_years",
    }
    assert out["inputs.lines.L.price"]["change"] == "unchanged"
    assert out["inputs.lines.L.price"]["price_source"] == "unchanged" and not calls
    claimed = {"L": {("price",): "", ("quantity",): "t", ("life_years",): ""}}
    out = {r["field"]: r for r in CE.rows(old, new, [], None, claimed)}
    # A claimed price is read in the case's money; a claimed cell in its own unit;
    # a claimed cell the edit removes asks nothing.
    assert sorted(calls, key=str) == [
        ("L", "price", 1.0, ("EUR", 2025), None),
        ("L", "quantity", 3.0, None, "t"),
    ]
    assert out["inputs.lines.L.price"]["price_source"] == "cited price"
    assert out["inputs.lines.L.quantity"]["value_source"] == "cited quantity"
    assert out["inputs.lines.L.quantity"]["source"] == {"s": 1}
    assert "value_source" not in out["inputs.lines.L.life_years"]


def test_no_preset_line_carries_a_year_map_or_a_settings_name():
    # GK B N1: a scalar price `set` leaves price_by_year uncited, so no preset may
    # fill one; N2: a `set` key named like a run setting never reaches a line.
    from services.business_case.chat_edit import SET_SETTINGS

    for path in P._files(P.PRESETS_DIR):
        f = P.load(path)
        for tid in f.templates:
            for variant in f.variants:
                case = P.preset(tid, variant, currency="EUR")
                for ln in case.lines:
                    assert not ln.price_by_year and not ln.quantity_by_year, (
                        tid,
                        ln.name,
                    )
                    assert ln.name not in SET_SETTINGS, (tid, ln.name)
        for row in f.offered:
            ln = row.line
            assert not ln.price_by_year and not ln.quantity_by_year, row.label
            assert ln.name not in SET_SETTINGS and row.label not in SET_SETTINGS


def test_a_price_over_a_price_default_also_asks_its_money_year(
    bc, template, monkeypatch
):
    monkeypatch.setattr(
        preset_apply, "_currency", lambda _cfg: "EUR"
    )  # the pack's money
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    before = _config()
    fac = {ln["name"]: ln for ln in before["inputs"]["lines"]}[
        "Facility, shell and M&E"
    ]
    assert "price" in fac["assumed"] and fac["money_year"] is not None
    tid = _say(bc, "The facility costs 10000000 USD/MW.")
    d = _refused(
        chat_tools.set_business_case_lines,
        _digest(),
        set={"Facility, shell and M&E": {"price": 10000000}},
        citations=[
            _cite(tid, "10000000 USD/MW", line="Facility, shell and M&E", unit="USD/MW")
        ],
    )
    assert d["error_kind"] == "price_not_from_user" and d["reason"] == "no_citation"
    assert "money_year" in d["message"] and _config() == before


def test_a_share_is_asked_as_its_quantity_and_set_as_one(bc, template):
    template["id"] = "eh_h2_hub"
    out = chat_tools.apply_business_case_preset(_digest(), variant="h2_offtake")
    ins = next(a for a in out["to_ask"] if a.get("line") == "Insurance")
    assert ins["column"] == "quantity" and ins["share_of"] == "capex"
    chat_tools.set_business_case_lines(_digest(), set={"Insurance": {"quantity": 0.01}})
    assert {ln["name"]: ln for ln in _config()["inputs"]["lines"]}["Insurance"][
        "quantity"
    ] == 0.01
    assert not any(a.get("setting") == "kw_per_gpu" for a in out["to_ask"])


def test_kw_per_gpu_is_asked_only_while_it_is_empty(bc, template):
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    chat_tools.set_business_case_lines(_digest(), set={"kw_per_gpu": 1.2})
    assert not any(
        a.get("setting") == "kw_per_gpu"
        for a in chat_tools.get_business_case()["to_ask"]
    )


def test_a_report_from_before_the_list_reads_not_established(bc, monkeypatch):
    from openpyxl import Workbook

    import routers.results as R
    from services.results_workbook.business_case import write_business_case_sheet
    from tests.test_business_case_chat_tools import _report

    rep = _report()  # no "assumed" key: stored before business case 14
    R._state["business_case_report"] = rep
    monkeypatch.setattr(R, "_bc_staleness_now", lambda s, ic_key=None: {"stale": False})
    out = chat_tools.get_business_case()
    assert out["assumed"] == out["assumed_total"] == "not established"
    assert out["verdict"]["rests_on_defaults"] == "not established"
    wb = Workbook()
    ws = wb[
        write_business_case_sheet(
            wb, {**rep, "basis": {"label": "x"}}, {"stale": False}
        )
    ]
    cells = [[c.value for c in row] for row in ws.iter_rows()]
    at = next(i for i, r in enumerate(cells) if r[0] == "Assumed default")
    assert cells[at + 1][0] == "not established" and "again" in cells[at + 1][3]


def test_the_workbook_row_without_a_unit_is_blank_never_none():
    from openpyxl import Workbook

    from services.results_workbook.business_case import _assumed_rows

    wb = Workbook()
    ws = wb.active
    _assumed_rows(
        ws,
        1,
        [
            {
                "line": "L",
                "column": "price",
                "value": 1.0,
                "unit": None,
                "source": "S",
                "source_year": 2026,
            }
        ],
    )
    assert (
        ws.cell(row=2, column=3).value in ("", None)
        or ws.cell(row=2, column=3).value != "not_established"
    )
    assert ws.cell(row=2, column=3).value != "None"


@pytest.mark.parametrize("labels", [[], ["Nope"], ["Staff", "Staff"]])
def test_offered_case_refuses_unknown_repeated_or_no_labels(labels):
    with pytest.raises(LookupError) as e:
        P.offered_case("eh_site", labels, currency="EUR")
    assert "Staff" in str(e.value) and "Product sales" in str(e.value)


def test_offered_case_keeps_the_picked_order():
    case = P.offered_case("eh_site", ["Staff", "Product sales"], currency="EUR")
    assert [ln.name for ln in case.lines] == ["Staff", "Product sales"]


def test_the_receipt_reads_a_removed_line_and_an_unknown_cell_as_nothing():
    row = {"path": ["inputs", "lines", "gone"]}
    assert preset_apply.read_cell(row, {"inputs": {"lines": []}}) is None
    assert (
        preset_apply.read_cell(
            {"path": ["inputs", "lines", "a", "nope"]},
            {"inputs": {"lines": [{"name": "a"}]}},
        )
        is None
    )
    assert (
        preset_apply.read_cell({"path": ["inputs", "x"]}, {"inputs": {"lines": []}})
        is None
    )
    assert preset_apply.read_cell({"path": ["preset"], "new": "p"}, None) == "p"


def test_a_solve_in_flight_refuses_the_preset(bc, template, monkeypatch):
    import routers.results as R

    args = _args(variant="gpu_cloud")
    with monkeypatch.context() as m:  # undone before the fixture clears the inputs
        m.setattr(R, "_solver_in_flight", lambda: True)
        d = _refused(preset_apply.plan, args)
    assert d["error_kind"] == "solver_in_flight" and d["status"] == 409


@pytest.mark.parametrize("cap", ["rows", "chars"])
def test_an_oversize_preset_card_is_refused(bc, template, monkeypatch, cap):
    monkeypatch.setattr(
        preset_apply, "CARD_ROW_CAP" if cap == "rows" else "CARD_CHARS", 3
    )
    d = _refused(preset_apply.plan, _args(variant="gpu_cloud"))
    assert d["error_kind"] == "business_case_card_too_large" and d["status"] == 422


def test_a_pack_unit_mismatch_is_typed(bc, template, monkeypatch):
    from models.business_case import DefaultUnitMismatch

    def bad(*_a, **_k):
        raise DefaultUnitMismatch("lines[1].default_keys[price]")

    monkeypatch.setattr(P, "preset", bad)
    d = _refused(preset_apply.plan, _args(variant="gpu_cloud"))
    assert d["error_kind"] == "default_unit_mismatch" and d["status"] == 422


def test_a_line_named_twice_is_refused(bc, template, monkeypatch):
    template["id"] = "eh_site"
    real = P.offered_case

    def twice(t, labels, **k):
        case = real(t, labels, **k)
        return case.model_copy(update={"lines": case.lines + case.lines[:1]})

    monkeypatch.setattr(P, "offered_case", twice)
    d = _refused(preset_apply.plan, _args(rows=["Staff"]))
    assert d["error_kind"] == "business_case_inputs_invalid" and "twice" in d["message"]


def test_invalid_finance_inputs_are_typed(bc, template, monkeypatch):
    import routers.results as R

    monkeypatch.setattr(R._state["solver_config"], "finance", {"currency": 5})
    d = _refused(preset_apply.plan, _args(variant="gpu_cloud"))
    assert d["error_kind"] == "finance_inputs_invalid" and d["status"] == 422


def _ln(**kw) -> dict:
    return {"name": "L", "kind": "cost", "category": "opex", "unit": "t", **kw}


def test_cells_columns_follow_the_quantity_source_and_the_stored_years():
    def paths(line):
        return [p for p, _l, _v, _u in preset_apply.cells(line)]

    assert preset_apply._source({}) == "typed"
    assert "quantity" not in preset_apply.cells(_ln())[0][2]
    assert paths(_ln(life_years=20)) == ["", "quantity", "price", "life_years"]
    linked = _ln(quantity_source="linked:it_energy@1", money_year=2026)
    assert paths(linked) == ["", "price", "money_year"]
    assert paths(_ln(quantity_source="share_of:capex", money_year=2026)) == [
        "",
        "quantity",
    ]


def test_cells_show_a_year_map_only_for_an_empty_scalar_in_the_lines_unit():
    by = {
        p: (v, u)
        for p, _l, v, u in preset_apply.cells(
            _ln(quantity=2.0, price=3.0, price_by_year={2030: 4.0}, life_years=20)
        )
    }
    assert by["quantity"] == (2.0, "t") and by["price"] == (3.0, "per t")
    assert by["life_years"] == (20, "years")
    yearly = {p: v for p, _l, v, _u in preset_apply.cells(_ln(price_by_year={2030: 4}))}
    assert yearly["price"] == "2030: 4" and yearly["quantity"] == preset_apply.EMPTY
    no_unit = {p: u for p, _l, _v, u in preset_apply.cells({"name": "L"})}
    assert no_unit["quantity"] == ""


def test_describe_joins_the_line_text_then_each_labelled_cell():
    assert preset_apply.describe(_ln(quantity=2.0, price=3.0)) == (
        "cost/opex, per t; quantity 2.0 t; price 3.0 per t"
    )


def test_to_ask_names_only_the_empty_values_the_user_must_give():
    assert preset_apply.to_ask({}) == [] == preset_apply.to_ask({"inputs": {}})
    lines = [
        _ln(name="given", quantity=1.0, price=2.0),
        _ln(name="yearly", quantity_by_year={2030: 1.0}, price_by_year={2030: 2.0}),
        _ln(name="linked", unit="GPU_h", quantity_source="linked:it_energy@1", price=1),
        _ln(name="gpu typed", unit="GPU_h", quantity=1.0, price=1.0),
    ]
    assert preset_apply.to_ask({"inputs": {"lines": lines[:2]}}) == []
    asks = preset_apply.to_ask({"inputs": {"lines": lines[2:3]}})
    assert asks == [{"setting": "kw_per_gpu", "per": "kW per GPU", "hint": None}]
    assert preset_apply.to_ask({"inputs": {"lines": lines[3:]}}) == []


def test_the_break_even_line_is_never_a_share_of_revenue():
    share = _ln(name="s", kind="revenue", quantity_source="share_of:capex")
    assert preset_apply._break_even_line(None, [share]) is None


def test_rows_mark_a_kept_name_replaced_and_a_break_even_change():
    old = {"inputs": {"lines": [_ln(quantity=1.0)]}, "break_even_line": "L"}
    rows = {r["label"]: r for r in preset_apply._rows(old, old, "p", "s", {"L"})}
    assert rows["L"]["change"] == "replaced" and rows["break-even line"]["change"] == (
        "kept"
    )
    new = {"inputs": {"lines": [_ln(name="M")]}, "break_even_line": "M"}
    rows = {r["label"]: r for r in preset_apply._rows(old, new, "p", "s", {"M"})}
    assert rows["M"]["change"] == "added" and rows["L"]["change"] == "removed"
    assert rows["break-even line"]["change"] == "changed"


def test_read_cell_reads_lines_only_under_inputs_lines_and_a_pathless_row_whole():
    stored = {"inputs": {"lines": [_ln()]}, "x": {"y": {"z": 5}}}
    assert preset_apply.read_cell({"path": ["x", "y", "z"]}, stored) == 5
    assert preset_apply.read_cell({"path": ["inputs", "lines"]}, stored) == (
        edit_card._setting(stored["inputs"]["lines"])
    )
    assert preset_apply.read_cell({}, {"a": 1}) == '{"a":1}'


def test_says_names_each_changed_line_once_and_otherwise_no_change():
    assert preset_apply.says([]) == "business-case preset; no line change"
    rows = [
        {"change": "added", "line": "a"},
        {"change": "added", "line": "a"},
        {"change": "added", "line": None},
        {"change": "kept", "line": "k"},
        {"change": "removed", "line": "b"},
    ]
    assert preset_apply.says(rows) == "business-case preset; added: a; removed: b"


def test_no_template_meta_at_all_is_template_not_known(bc, template, monkeypatch):
    import routers.results as R

    monkeypatch.setattr(R, "_active_template_meta", lambda: None)
    d = _refused(preset_apply.plan, _args(variant="gpu_cloud"))
    assert d["error_kind"] == "template_not_known"


@pytest.mark.parametrize("cap", ["rows", "chars"])
def test_a_card_exactly_at_its_cap_is_allowed(bc, template, monkeypatch, cap):
    import json

    rows = preset_apply.plan(_args(variant="gpu_cloud"))["rows"]
    size = len(rows) if cap == "rows" else len(json.dumps(rows, default=str))
    monkeypatch.setattr(
        preset_apply, "CARD_ROW_CAP" if cap == "rows" else "CARD_CHARS", size
    )
    assert preset_apply.plan(_args(variant="gpu_cloud"))["rows"] == rows


@pytest.mark.parametrize(
    "detail, message, errors",
    [
        ({"message": "bad line", "errors": [{"loc": "x"}]}, "bad line", [{"loc": "x"}]),
        ({"message": "bad line"}, "bad line", []),
        ("plain text", "plain text", []),
    ],
)
def test_an_invalid_merged_case_passes_its_message_and_errors_on(
    bc, template, monkeypatch, detail, message, errors
):
    from fastapi import HTTPException

    from services.business_case import runner

    def bad(_merged):
        raise HTTPException(422, detail)

    monkeypatch.setattr(runner, "config_or_422", bad)
    d = _refused(preset_apply.plan, _args(variant="gpu_cloud"))
    assert d["error_kind"] == "business_case_inputs_invalid"
    assert d["message"] == message and d["errors"] == errors


# ── BC 15: the stored lease-up survives chat edits (GK B2 C7) ────────────────


def _store_factor(factor):
    import routers.results as R

    R._state["solver_config"].business_case["inputs"]["volume_factor_by_year"] = factor


def test_bc15_a_preset_apply_and_a_set_keep_the_stored_lease_up(bc, template):
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    _store_factor({"2031": 0.5})
    # A preset applied again replaces the lines, never the case-level lease-up.
    chat_tools.apply_business_case_preset(_digest(), variant="gpu_cloud")
    assert _config()["inputs"]["volume_factor_by_year"] == {"2031": 0.5}
    tid = _say(bc, "GPU-hours sell at 2.5 USD/GPU_h.")
    chat_tools.set_business_case_lines(
        _digest(),
        set={"GPU-hours": {"price": 2.5}},
        citations=[_cite(tid, "2.5 USD/GPU_h", line="GPU-hours", unit="USD/GPU_h")],
    )
    assert _config()["inputs"]["volume_factor_by_year"] == {"2031": 0.5}
    # get_business_case round-trips it.
    assert _stored()["inputs"]["volume_factor_by_year"] == {"2031": 0.5}


def test_bc15_a_whole_object_write_shows_a_lease_up_change_on_the_card():
    from services.business_case.chat_edit import _label

    assert (
        _label(None, ("inputs", "volume_factor_by_year", "2031"))
        == "Lease-up volume factor 2031"
    )
    assert _label(None, ("inputs", "receivable_days")) == "Receivable days"
    assert _label("x", ("price_by_year", "2031")) == "x · Price 2031"


# ── #21: the plan card names a terminal value that cannot price the plant ───


def _with_terminal(method):
    import routers.results as R

    cfg = R._state["solver_config"]
    fin = dict(cfg.finance)
    if method is None:  # the finance default: the key is absent
        fin.pop("terminal_value", None)
    else:
        fin["terminal_value"] = {"method": method, "value": None}
    cfg.finance = fin


@pytest.mark.parametrize("method", ["none", None])
def test_21_a_capex_preset_with_no_terminal_value_warns_on_the_card(
    bc, template, method
):
    template["id"] = "eh_ipp_hybrid"
    _with_terminal(method)
    row = _rows(preset_apply.plan(_args(variant="ipp_hybrid")))["Terminal value"]
    assert row["warn"] is True and row["path"] == [
        "finance",
        "terminal_value",
        "method",
    ]
    assert row["reason"].startswith(
        "Plant capex has no end-of-life value"
    )  # the applied capex line
    assert "terminal-value method" in row["reason"] and row["new"] == "none"


@pytest.mark.parametrize(
    "method", ["book_value", "fixed", "multiple_of_ebitda", "remaining_life_annuity"]
)
def test_21_a_method_the_project_already_has_shows_no_terminal_row(
    bc, template, method
):
    template["id"] = "eh_ipp_hybrid"
    _with_terminal(method)
    assert "Terminal value" not in _rows(preset_apply.plan(_args(variant="ipp_hybrid")))


# ── walk 05: indexation from the finance inputs (GK B2 B2) ─────────────────


def test_b2_a_preset_contract_line_reads_the_finance_ppa_rate(bc, template):
    """The IPP's two contract revenue lines read the s2 finance inputs' `ppa` rate (the
    rate the investment case indexes contract lines by); a non-contract line takes none."""
    template["id"] = "eh_ipp_hybrid"
    new = preset_apply.plan(_args(variant="ipp_hybrid"))["new"]
    lines = new["inputs"]["lines"]
    contract = [ln for ln in lines if ln["escalation"] == "contract"]
    assert len(contract) == 2
    assert all(ln["indexation"] == 0.01 for ln in contract)
    assert all(ln.get("indexation") is None for ln in lines if ln not in contract)
    asks = preset_apply.to_ask(new)
    assert not [r for r in asks if r.get("column") == "indexation"]
    # The de-rating is the user's to type (Q2): asked for, by line, never filled.
    assert [r["line"] for r in asks if r.get("column") == "derating"] == [
        "Capacity payment (BESS, firm capacity)"
    ]


def test_bc23_a_preset_row_beyond_the_soft_band_warns_and_a_usual_one_does_not(
    bc, template, monkeypatch
):
    """The finance rate fills the preset's contract lines: a rate beyond +-10 %/yr is shown
    on the card with `warn` and the reason, so it is never silently confirmed (bc-23)."""
    template["id"] = "eh_ipp_hybrid"
    real = preset_apply._finance

    def finance_at(rate):
        def read(cfg):
            fin = real(cfg)
            return fin.model_copy(
                update={"escalation": {**fin.escalation, "ppa": rate}}
            )

        return read

    def indexation_rows():
        card = preset_apply.plan(_args(variant="ipp_hybrid"))
        return [r for r in card["rows"] if r["path"][-1:] == ["indexation"]]

    monkeypatch.setattr(preset_apply, "_finance", finance_at(0.15))
    high = indexation_rows()
    assert high and all(
        r["warn"] is True and "unusually high" in r["reason"] for r in high
    )
    monkeypatch.setattr(preset_apply, "_finance", finance_at(0.05))
    usual = indexation_rows()
    assert usual and all("warn" not in r for r in usual)


def test_b2_the_card_marks_the_rate_from_the_finance_inputs(bc, template):
    """Guided: the card says where the indexation came from, and shows the empty
    de-rating, so the user sees both before applying (walk 04, 05)."""
    template["id"] = "eh_ipp_hybrid"
    rows = _rows(preset_apply.plan(_args(variant="ipp_hybrid")))
    cap = "Capacity payment (BESS, firm capacity)"
    assert rows[f"{cap} · indexation"]["new"] == 0.01
    assert rows[f"{cap} · indexation"]["unit"] == preset_apply.FROM_FINANCE
    assert rows[f"{cap} · de-rating"]["new"] == preset_apply.EMPTY
    # Only the filled indexation reads "from the finance inputs".
    marked = {k for k, r in rows.items() if r["unit"] == preset_apply.FROM_FINANCE}
    assert marked == {
        f"{r['line']} · indexation"
        for r in rows.values()
        if r["path"][-1:] == ["indexation"]
    }
    assert f"{cap} · price" not in marked


def test_b2_a_stated_indexation_stays_and_no_rate_leaves_it_empty():
    from models.business_case import BusinessCaseInputs, LineItem
    from services.business_case import presets as P

    def line(name, **kw):
        return LineItem(
            name=name,
            kind="revenue",
            category="capacity_payment",
            unit="kW_year",
            quantity=1.0,
            escalation="contract",
            **kw,
        )

    case = BusinessCaseInputs(
        lines=[
            line("stated", indexation=0.03),
            line("zero", indexation=0.0),  # a stated 0 is stated, never "unset"
            line("empty"),
        ]
    )
    filled = P.with_finance_indexation(case, {"ppa": 0.02, "opex": 0.05})
    assert [ln.indexation for ln in filled.lines] == [0.03, 0.0, 0.02]
    assert case.lines[2].indexation is None  # the input is not changed in place
    # No PPA rate: the line stays empty (the run names it), never filled with 0.
    none = P.with_finance_indexation(case, {"opex": 0.05})
    assert [ln.indexation for ln in none.lines] == [0.03, 0.0, None]
    assert P.with_finance_indexation(case, {}) == case


def test_b2_a_preset_keeps_the_stored_receivable_days(bc, template):
    from tests.test_business_case_chat_tools import _line as _bc_line
    from tests.test_business_case_chat_tools import _store

    _store(bc, {"inputs": {"lines": [_bc_line(price=None)], "receivable_days": 30.0}})
    new = preset_apply.plan(_args(variant="gpu_cloud"))["new"]
    assert new["inputs"]["receivable_days"] == 30.0


def test_21_lines_without_capex_show_no_terminal_row(bc, template):
    template["id"] = "eh_site"  # the generic rows: revenue and opex only
    _with_terminal("none")
    card = preset_apply.plan(_args(rows=["Product sales", "Staff"]))
    assert "Terminal value" not in _rows(card)


def test_the_verdict_quotes_the_npv_without_end_value_beside_the_npv():
    """END-VALUE-1: worth building only because of the end value is visible in the verdict itself."""
    bare = {"status": "ok", "value": -5.0}
    npv = {"status": "ok", "value": 3.0}
    v = verdict({"kpis": {"project_npv": npv, "project_npv_without_end_value": bare}})
    assert v["status"] == "worth_building"
    assert v["figures"]["project_npv_without_end_value"]["value"] == -5.0
