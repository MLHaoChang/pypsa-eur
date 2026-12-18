# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Business-case 19: report variants "top N by NPV" and "greatest IRR"."""

from __future__ import annotations

import io

import pytest

from services.reports.assemble import evidence_only_document
from services.reports.docx_writer import render_document_docx
from services.reports.evidence import collect_evidence
from services.study import option_ranking as OR
from services.study.render_html import num, pct


def _f(oid, npv, irr, reason=None):
    return {
        "option_id": oid,
        "label": oid.upper(),
        "npv": npv,
        "irr": irr,
        "irr_reason": reason,
    }


FIGS = [
    _f("a", 100.0, 0.05),
    _f("b", 300.0, 0.04),
    _f("c", 200.0, None, "no IRR: never positive"),
    _f("d", 300.0, 0.09),
    _f("e", None, None),
]


def test_top_npv_orders_descending_ties_by_other_figure_then_id():
    r = OR.rank(FIGS, "top_npv", 3)
    assert [(x.option_id, x.rank) for x in r.rows] == [("d", 1), ("b", 1), ("c", 3)]
    assert [x.option_id for x in r.unranked] == ["e"]
    assert (
        "top 3" in r.rule
        and "decision study" in r.rule
        and "last and not ranked" in r.rule
    )


def test_default_n_is_three_and_fewer_options_say_so():
    assert len(OR.rank(FIGS, "top_npv").rows) == 3
    r = OR.rank(FIGS[:2], "top_npv")
    assert "Shows all 2 options." in r.rule


def test_greatest_irr_names_unranked_with_reason():
    r = OR.rank(FIGS, "greatest_irr")
    assert [x.option_id for x in r.rows] == ["d"]
    assert {x.option_id: x.reason for x in r.unranked}["c"] == "no IRR: never positive"
    rows = OR.table_rows(r)
    assert rows[0] == ["1", "D", "300", "9.0 %"]
    assert any("— (no IRR: never positive)" in cell for row in rows for cell in row)


def test_too_few_rankable_options_names_the_excluded():
    with pytest.raises(OR.VariantError) as e:
        OR.rank(
            [_f("a", 1.0, None), _f("b", 2.0, None), _f("c", 3.0, 0.1)], "greatest_irr"
        )
    assert (
        e.value.kind == "report_variant_too_few_options" and "A, B" in e.value.message
    )


@pytest.mark.parametrize(
    "variant,n",
    [("nope", None), ("greatest_irr", 3), (None, 3), ("top_npv", 0), ("top_npv", 11)],
)
def test_invalid_requests_are_422(variant, n):
    with pytest.raises(OR.VariantError) as e:
        OR.check_request(variant, n)
    assert e.value.kind == "report_variant_invalid" and e.value.status == 422


def test_docx_table_has_options_in_npv_order_with_compare_formatting():
    from docx import Document

    r = OR.rank(FIGS, "top_npv", 3)
    ev = collect_evidence(study_report=None, eh_report=None, worksheet=None)
    doc = evidence_only_document(
        ev, title="T", report_id="0123456789abcdef", figure_pngs={}, option_ranking=r
    )
    sec = next(s for s in doc.sections if s.section_id == "option_ranking")
    assert (
        sec.category == "investment" and r.rule in doc.tables["option_ranking"].caption
    )
    d = Document(io.BytesIO(render_document_docx(doc, figure_bytes={})))
    cells = [[c.text for c in row.cells] for t in d.tables for row in t.rows]
    ranked = [
        row
        for row in cells
        if row and row[0] in {"1", "3"} and row[1] in {"B", "C", "D"}
    ]
    assert [row[1] for row in ranked] == ["D", "B", "C"]
    assert ranked[0][2:] == [num(300.0), pct(0.09)]
    # the NPV header carries the unit; figures are right-aligned, "— (reason)" cells are not
    from docx.enum.text import WD_ALIGN_PARAGRAPH as A

    table = next(t for t in d.tables if t.rows[0].cells[1].text == "Option")
    assert table.rows[0].cells[2].text == "NPV (EUR)"
    assert table.rows[1].cells[2].paragraphs[0].alignment == A.RIGHT
    assert table.rows[1].cells[1].paragraphs[0].alignment != A.RIGHT
    last = table.rows[-1]
    assert (
        last.cells[2].text.startswith("—")
        and last.cells[2].paragraphs[0].alignment != A.RIGHT
    )


def test_generate_refuses_a_bad_variant_before_anything_starts(client, api_project):
    name = api_project("variant-bad")
    for body, kind in (
        ({"variant": "nope"}, "report_variant_invalid"),
        ({"variant": "greatest_irr", "n": 2}, "report_variant_invalid"),
        ({"n": 2}, "report_variant_invalid"),
        ({"variant": "top_npv"}, "report_variant_too_few_options"),
    ):
        r = client.post(f"/api/projects/{name}/reports/generate", json=body)
        assert r.status_code == 422, (body, r.text[:200])
        assert r.json()["detail"]["error_kind"] == kind
    assert client.get(f"/api/projects/{name}/reports").json() == []


def test_report_variants_with_no_study_offers_nothing(client, api_project):
    name = api_project("variant-none")
    r = client.get(f"/api/projects/{name}/report-variants")
    assert r.status_code == 200, r.text[:200]
    assert r.json()["study_id"] is None and r.json()["rankable_npv"] == 0


def _stub_record(monkeypatch, stale):
    from types import SimpleNamespace as NS

    import routers.studies as studies

    def case(irr, reason=None):
        return NS(kpis=NS(irr=irr, unavailable={"irr": reason} if reason else {}))

    opts = [
        {"option_id": o, "label": o.upper(), "option_npv": n}
        for o, n in (("a", 10.0), ("b", 30.0), ("c", 20.0))
    ]
    report = NS(
        sections={"question": NS(payload={"options": opts})},
        facts={},
        currency_year=2020,
    )
    cases = {"a": case(0.1), "b": case(0.2), "c": case(None, "no IRR: never positive")}
    monkeypatch.setattr(
        studies, "_report_record", lambda p, sid: (NS(), report, cases, None, {})
    )
    monkeypatch.setattr(
        studies, "_report_stale", lambda *a: ["ledger changed"] if stale else []
    )
    return studies


def test_ranking_for_study_matches_the_report_rows(monkeypatch):
    studies = _stub_record(monkeypatch, stale=False)
    r = studies.ranking_for_study(None, "s1", None, "top_npv", None)
    assert [x.option_id for x in r.rows] == ["b", "c", "a"] and r.study_id == "s1"
    r = studies.ranking_for_study(None, "s1", None, "greatest_irr", None)
    assert [x.option_id for x in r.rows] == ["b"] and r.unranked[
        0
    ].reason == "no IRR: never positive"


def test_ranking_for_a_stale_compare_is_409(monkeypatch):
    from fastapi import HTTPException

    studies = _stub_record(monkeypatch, stale=True)
    with pytest.raises(HTTPException) as e:
        studies.ranking_for_study(None, "s1", None, "top_npv", None)
    assert (
        e.value.status_code == 409
        and e.value.detail["error_kind"] == "option_compare_stale"
    )


def test_the_ranking_carries_the_compare_views_money_unit(monkeypatch):
    studies = _stub_record(monkeypatch, stale=False)
    assert (
        studies.ranking_for_study(None, "s1", None, "top_npv", None).money == "EUR 2020"
    )


def test_a_reason_code_falls_back_to_the_plain_sentence():
    assert OR._plain("irr_undefined") is None
    r = OR.rank(
        [
            _f("a", 1.0, 0.1),
            _f("b", 2.0, 0.2),
            _f("c", 3.0, None, OR._plain("irr_undefined")),
        ],
        "greatest_irr",
    )
    assert r.unranked[0].reason == OR.NO_IRR_REASON


def test_ids_show_only_where_labels_clash():
    figs = [
        {**_f("a", 1.0, 0.1), "label": "Same"},
        {**_f("b", 2.0, 0.2), "label": "Same"},
        _f("c", 3.0, 0.3),
    ]
    cells = [row[1] for row in OR.table_rows(OR.rank(figs, "top_npv"))]
    assert cells == ["C", "Same (b)", "Same (a)"]


def test_report_variants_are_served_by_a_chat_tool_not_declared_unbuilt():
    from services import not_via_chat as N
    from harness.catalogue import TOOL_ROUTES

    assert "report_variants" not in {e["id"] for e in N.NOT_VIA_CHAT}
    assert TOOL_ROUTES["list_report_variants"] == [
        ("GET", "/api/projects/{name}/report-variants")
    ]


def test_a_tie_over_the_cut_off_is_said_and_unranked_columns_carry_their_own_reason():
    figs = [_f("a", 5.0, 0.1), _f("b", 5.0, 0.1), _f("c", 9.0, 0.2), _f("d", None, 0.3)]
    r = OR.rank(figs, "top_npv", 2)
    assert [x.rank for x in r.rows] == [
        1,
        2,
        2,
    ] and "tie on a rank are all shown" in r.rule
    last = OR.table_rows(r)[-1]
    assert last[2] == f"— ({OR.NO_NPV_REASON})" and last[3] == "30.0 %"
    cut = OR.rank(
        [_f("a", 1.0, 0.1), _f("b", 2.0, 0.2), _f("c", None, None)], "top_npv", 1
    )
    assert f"— ({OR.NO_IRR_REASON})" == OR.table_rows(cut)[-1][3]


def test_a_ranked_row_without_an_irr_says_why():
    figs = [
        _f("a", 9.0, None, OR._plain("irr_undefined")),
        _f("b", 5.0, 0.1),
        _f("c", 1.0, None),
    ]
    rows = OR.table_rows(OR.rank(figs, "top_npv", 3))
    assert [r[1] for r in rows] == ["A", "B", "C"]
    assert (
        rows[0][3] == f"— ({OR.NO_IRR_REASON})"
        and rows[2][3] == f"— ({OR.NO_IRR_REASON})"
    )
    assert rows[1][3] == "10.0 %"


# ── 19b: one report per participant (K9 / C4) ───────────────────────────────


def _ic(
    party_npv,
    *,
    structure="multi_party",
    cash=None,
    not_established=(),
    declared=None,
    years=(2030, 2031),
    owner="Site",
):
    """The stored investment-case report as `model_dump` gives it, as far as the view reads it."""
    declared = (
        declared
        if declared is not None
        else [
            {
                "id": "dso",
                "name": "Grid Co",
                "role": "network_operator",
                "currency": "EUR",
            },
            {"id": "ten", "name": "", "role": "tenant", "currency": "EUR"},
            {"id": "site", "name": "Site", "role": "owner", "currency": "EUR"},
        ]
    )
    return {
        "sections": {
            "participants": {
                "payload": {
                    "structure": structure,
                    "owner": owner,
                    "party_npv": party_npv,
                    "declared_participants": declared,
                    "operating_cash_by_counterparty": cash or {},
                    "counterparties_not_established": list(not_established),
                }
            },
            "project": {"payload": {"years": list(years), "currency": "EUR"}},
        }
    }


_ROW = {
    "participant": "dso",
    "npv": 120.0,
    "incremental": False,
    "reason": None,
    "basis": "pre-tax operating cash with the owner",
}
_NONE_ROW = {
    "participant": "ten",
    "npv": None,
    "incremental": False,
    "reason": "party_has_no_lines",
    "basis": "b",
}


def test_per_participant_is_a_variant_and_carries_participant_in_its_meta():
    assert OR.PER_PARTICIPANT == "per_participant" and OR.PER_PARTICIPANT in OR.VARIANTS
    v = OR.participant_view(_ic([_ROW], cash={"dso": [-50.0, -70.0]}), "dso")
    assert v.meta() == {
        "variant": "per_participant",
        "n": None,
        "study_id": None,
        "participant": "dso",
    }
    assert OR.rank(FIGS, "top_npv", 3).meta() == {
        "variant": "top_npv",
        "n": 3,
        "study_id": None,
    }


@pytest.mark.parametrize(
    "variant,n,participant,words",
    [
        ("per_participant", 3, "dso", "n goes with"),
        ("top_npv", None, "dso", "participant goes with"),
        ("greatest_irr", None, "dso", "participant goes with"),
        (None, None, "dso", "participant goes with"),
        ("per_participant", None, None, "Choose which participant"),
        ("per_participant", None, "  ", "Choose which participant"),
    ],
)
def test_check_request_refuses_a_stray_or_missing_participant(
    variant, n, participant, words
):
    with pytest.raises(OR.VariantError) as e:
        OR.check_request(variant, n, participant)
    assert e.value.kind == "report_variant_invalid" and words in e.value.message


def test_check_request_accepts_a_participant_with_its_variant_only():
    OR.check_request("per_participant", None, "dso")
    OR.check_request("top_npv", 3)


def test_rank_does_not_rank_per_participant():
    with pytest.raises(OR.VariantError):
        OR.rank(FIGS, "per_participant")


def test_the_party_view_reads_npv_and_the_negated_owner_cash_per_year():
    v = OR.participant_view(_ic([_ROW], cash={"DSO": [-50.0, -70.0]}), "dso")
    assert v.npv == 120.0 and v.reason is None and v.cash == [50.0, 70.0]
    assert (
        v.years == [2030, 2031] and v.name == "Grid Co" and v.role == "network operator"
    )
    rows = OR.participant_table_rows(v)
    assert [r[0] for r in rows] == ["2030", "2031"] and rows[0][1] == num(50.0)


def test_a_party_with_no_cash_row_is_not_established_never_zero():
    v = OR.participant_view(_ic([_ROW], cash={}), "dso")
    assert v.cash is None and "not established" in v.cash_note
    assert OR.participant_table_rows(v) == []


def test_a_counterparty_not_established_is_not_established():
    v = OR.participant_view(
        _ic([_ROW], cash={"dso": [1.0, 2.0]}, not_established=["dso"]), "dso"
    )
    assert v.cash is None and "not established" in v.cash_note
    v = OR.participant_view(_ic([_ROW], cash={"dso": None}), "dso")
    assert v.cash is None


def test_a_missing_npv_reads_the_existing_reason_words_and_a_name_falls_back_to_the_role():
    v = OR.participant_view(_ic([_ROW, _NONE_ROW]), "ten")
    assert v.npv is None and v.reason == "no money flows to or from it"
    assert v.name == "tenant" and "ten" not in v.rule.split()


def test_the_owner_is_refused_with_the_project_npv_pointer():
    with pytest.raises(OR.VariantError) as e:
        OR.participant_view(_ic([_ROW]), "site")
    assert e.value.kind == "report_variant_invalid"
    assert "owner" in e.value.message and "project NPV" in e.value.message


def test_a_single_owner_case_refuses_with_its_own_reason():
    with pytest.raises(OR.VariantError) as e:
        OR.participant_view(_ic([], structure="single_owner"), "dso")
    assert "single owner" in e.value.message and "project NPV" in e.value.message


def test_a_party_declared_now_but_absent_from_the_stored_case_says_the_case_predates_it():
    with pytest.raises(OR.VariantError) as e:
        OR.participant_view(_ic([_ROW]), "newco", declared_now=["dso", "newco"])
    assert (
        "before" in e.value.message
        and "Run the investment case again" in e.value.message
    )
    with pytest.raises(OR.VariantError) as e:
        OR.participant_view(_ic([_ROW]), "ghost", declared_now=["dso"])
    assert "No participant" in e.value.message and "before" not in e.value.message


def test_participants_offered_lists_the_parties_with_a_stored_party_npv_row():
    assert OR.participants_offered(_ic([_ROW, _NONE_ROW])) == [
        {"id": "dso", "name": "Grid Co", "role": "network_operator"},
        {"id": "ten", "name": "tenant", "role": "tenant"},
    ]
    assert OR.participants_offered(_ic([], structure="single_owner")) == []
    assert OR.participants_offered(None) == []


def test_the_participant_section_is_written_with_its_table():
    from services.reports.assemble import evidence_only_document

    v = OR.participant_view(_ic([_ROW], cash={"dso": [-50.0, -70.0]}), "dso")
    doc = evidence_only_document(
        collect_evidence(study_report=None, eh_report=None, worksheet=None),
        title="t",
        report_id="r1",
        figure_pngs={},
        option_ranking=v,
    )
    assert [s.section_id for s in doc.sections].count("participant_view") == 1
    assert doc.tables["participant_view"].rows[0][0] == "2030"


def test_a_single_owner_structure_offers_no_party_even_with_rows():
    assert OR.participants_offered(_ic([_ROW], structure="single_owner")) == []


def test_the_rule_names_the_party_role_and_basis_and_a_currency_that_differs():
    v = OR.participant_view(_ic([_ROW]), "dso")
    assert (
        v.rule
        == "One participant: Grid Co (network operator). pre-tax operating cash with the owner"
    )
    assert v.currency == v.money == "EUR"
    ic = _ic(
        [_ROW],
        declared=[{"id": "dso", "name": "Grid Co", "role": "x", "currency": "NOK"}],
    )
    v = OR.participant_view(ic, "dso")
    assert "Declared currency NOK; the figures are in EUR and not converted." in v.rule
    ic = _ic(
        [_ROW], declared=[{"id": "dso", "name": "dso", "role": "dso", "currency": ""}]
    )
    assert OR.participant_view(ic, "dso").rule.startswith("One participant: dso. ")


def test_a_year_count_that_does_not_match_is_not_established():
    v = OR.participant_view(_ic([_ROW], cash={"dso": [1.0]}), "dso")
    assert v.cash is None and v.cash_note == OR.NO_CASH_REASON
    v = OR.participant_view(_ic([_ROW], cash={"dso": [1.0, None]}), "dso")
    assert v.cash is None


def test_defaults_when_the_stored_case_is_thin():
    ic = _ic([{**_ROW, "npv": None, "reason": "something_new"}], declared=[])
    ic["sections"]["project"]["payload"] = {"years": [2030, 2031]}
    v = OR.participant_view(ic, "dso")
    assert v.money == "EUR" and v.reason == "the case does not say why"
    assert v.name == "dso" and v.currency == "EUR"
    assert OR.participants_offered(ic) == [{"id": "dso", "name": "dso", "role": ""}]
    ic["sections"]["participants"]["payload"]["declared_participants"] = [
        "junk",
        {"name": "no id"},
    ]
    assert OR.participant_view(ic, "dso").name == "dso"


def test_refusals_name_the_participant_in_curly_quotes():
    with pytest.raises(OR.VariantError) as e:
        OR.participant_view(_ic([_ROW]), "ghost")
    assert "“ghost”" in e.value.message
    with pytest.raises(OR.VariantError) as e:
        OR.participant_view(_ic([_ROW]), "site")
    assert "“Site”" in e.value.message


def _participant_blocks(ic, who):
    v = OR.participant_view(ic, who)
    doc = evidence_only_document(
        collect_evidence(study_report=None, eh_report=None, worksheet=None),
        title="t",
        report_id="r1",
        figure_pngs={},
        option_ranking=v,
    )
    sec = next(s for s in doc.sections if s.section_id == "participant_view")
    return sec, [b for b in sec.blocks if getattr(b, "md", None)], doc


def test_the_participant_section_says_the_npv_or_why_there_is_none_and_the_cash_gap():
    sec, paras, _doc = _participant_blocks(_ic([_ROW], cash={}), "dso")
    assert sec.heading == "Participant view: Grid Co"
    assert paras[1].md == f"NPV (EUR): {num(120.0)}"
    callout = sec.blocks[-1]
    assert callout.kind == "not_established" and callout.text == OR.NO_CASH_REASON
    sec, paras, doc = _participant_blocks(_ic([_ROW, _NONE_ROW]), "ten")
    assert paras[1].md == "No NPV: no money flows to or from it."
    assert "participant_view" not in doc.tables


def test_refusals_quote_the_declared_name_and_word_the_project_npv_pointer():
    with pytest.raises(OR.VariantError) as e:
        OR.participant_view(_ic([_ROW]), "site")
    assert e.value.message == (
        "“Site” is the owner of the case. The owner's view is the project NPV: "
        "use the standard report or the Top N by NPV report."
    )
    assert "top_npv" not in e.value.message
    with pytest.raises(OR.VariantError) as e:
        OR.participant_view(_ic([_ROW]), "newco", declared_now={"newco": "Newco Ltd"})
    assert e.value.message.startswith(
        "The stored investment case was run before “Newco Ltd” was declared. "
    )


def test_an_incremental_row_is_labelled_in_the_rule_and_the_caption():
    row = {**_ROW, "incremental": True}
    v = OR.participant_view(_ic([row], cash={"dso": [-5.0, -6.0]}), "dso")
    assert v.incremental and "NPV is of the change against the counterfactual" in v.rule
    assert "not the change" in v.rule
    _sec, _paras, doc = _participant_blocks(
        _ic([row], cash={"dso": [-5.0, -6.0]}), "dso"
    )
    assert (
        "not the change against the counterfactual"
        in doc.tables["participant_view"].caption
    )
    plain = OR.participant_view(_ic([_ROW], cash={"dso": [-5.0, -6.0]}), "dso")
    assert not plain.incremental and "counterfactual" not in plain.rule


def test_a_name_with_markdown_characters_never_renders_as_markup():
    from services.reports.docx_writer import tokenize_inline

    ic = _ic(
        [_ROW],
        declared=[
            {
                "id": "dso",
                "name": "**Grid** `Co` [x](http://e.com) *y*",
                "role": "r",
                "currency": "EUR",
            }
        ],
        cash={"dso": [1.0, 2.0]},
    )
    sec, paras, doc = _participant_blocks(ic, "dso")
    assert {k for k, _t, _u in tokenize_inline(paras[0].md)} == {"text"}
    assert "Grid" in paras[0].md
    assert sec.heading == "Participant view: **Grid** `Co` [x](http://e.com) *y*"


def test_an_old_stored_report_without_participants_says_it_predates_the_views():
    with pytest.raises(OR.VariantError) as e:
        OR.participant_view({"sections": {}}, "dso")
    assert "before participant views existed" in e.value.message
    assert "single owner" not in e.value.message
    with pytest.raises(OR.VariantError) as e:
        OR.participant_view(None, "dso")
    assert "before participant views existed" in e.value.message


def test_junk_party_npv_rows_are_skipped_like_participants_offered_does():
    ic = _ic(["junk", None, _ROW])
    assert [p["id"] for p in OR.participants_offered(ic)] == ["dso"]
    assert OR.participant_view(ic, "dso").npv == 120.0
    with pytest.raises(OR.VariantError):
        OR.participant_view(_ic(["junk"]), "dso")
