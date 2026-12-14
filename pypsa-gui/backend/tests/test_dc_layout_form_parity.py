# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""DC 14 S4: the layout form's constants and suggested N equal the backend's
(GK A (54) S4 b, c), and the Expert editor's payload round-trips through the
real routes without pinning a derived count (S4 a, d; GLE-05 G5-1)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from models import dc_layout_spec as S
from services import dc_layout as L
from tests.test_dc_load_update import _make, _marker

PARITY = (
    Path(__file__).resolve().parents[2]
    / "frontend/src/pages/hubDesign/dcLayoutParity.json"
)
URL = "/api/campus-electrical/{}/dc-load"

#: Written by hand from issue 14 D1, so a value wrong in both the backend and
#: the form file cannot pass (GK A2 (4)/(5)).
EXPECTED_DEFAULTS = {
    "classes": {
        "compute": {"mva": 4.0, "lv_kv": 0.48, "z_pct": 6.0},
        "support": {"mva": 2.0, "lv_kv": 0.415, "z_pct": 6.0},
        "chillers": {"mva": 4.0, "lv_kv": 4.16, "z_pct": 6.0},
        "mechanical": {"mva": 1.5, "lv_kv": 0.415, "z_pct": 5.0},
    },
    "core_classes": {
        "support": {"mva": 2.0, "lv_kv": 0.415, "z_pct": 6.0},
        "mechanical": {"mva": 1.5, "lv_kv": 0.415, "z_pct": 5.0},
    },
    "shares": {"core_share": 0.10, "chiller_share": 0.65, "mech_share": 0.25},
    "feeder_km": 0.3,
}
EXPECTED_CONSTANTS = {
    "sizing_pf": 0.95,
    "tol": 1e-9,
    "max_count": 99,
    "du_size_compute_count": 2,
    "du_classes": ["compute", "support", "chillers", "mechanical"],
    "core_classes": ["support", "chillers", "mechanical"],
}


def _parity() -> dict:
    return json.loads(PARITY.read_text())


def _backend_defaults() -> dict:
    d = S.DcLayoutSpec().model_dump()
    rating = lambda c: {k: c[k] for k in ("mva", "lv_kv", "z_pct")}  # noqa: E731
    return {
        "classes": {k: rating(c) for k, c in d["classes"].items()},
        "core_classes": {k: rating(c) for k, c in d["core"]["classes"].items()},
        "shares": d["shares"],
        "feeder_km": d["feeder"]["length_km"],
    }


def test_the_form_constants_are_the_backends():
    backend = {
        "sizing_pf": L.SIZING_PF,
        "tol": S.TOL,
        "max_count": S.MAX_COUNT,
        "du_size_compute_count": L.DU_SIZE_COMPUTE_COUNT,
        "du_classes": list(S.DU_CLASSES),
        "core_classes": list(S.CORE_CLASSES),
    }
    assert _parity()["constants"] == backend
    assert backend == EXPECTED_CONSTANTS


def test_the_form_defaults_are_the_backends_and_the_issues():
    assert _parity()["defaults"] == _backend_defaults()
    assert _backend_defaults() == EXPECTED_DEFAULTS
    # Class rows also match CLASS_DEFAULTS, which fills a class sent without them.
    assert _parity()["defaults"]["classes"] == S.CLASS_DEFAULTS


def test_the_case_file_covers_multiples_the_boundary_and_the_cap():
    cases = {c["it_mw"]: c["du_count"] for c in _parity()["cases"]}
    group = 2 * 4.0 * 0.95
    assert cases[group] == 1 and cases[2 * group] == 2
    assert cases[group + 1e-9] == 1 and cases[group + 2e-9] == 2
    assert cases[99 * group] == 99 and cases[1000.0] is None


@pytest.mark.parametrize("case", _parity()["cases"], ids=lambda c: f"{c['it_mw']!r}")
def test_each_suggested_n_is_what_the_backend_derives(case):
    if case["du_count"] is None:
        with pytest.raises(L.DcLayoutError, match="more than 99"):
            L.du_count(S.DcLayoutSpec(), case["it_mw"])
    else:
        assert L.du_count(S.DcLayoutSpec(), case["it_mw"]) == (
            case["du_count"],
            "compute group",
        )


@pytest.mark.parametrize(
    "case", _parity()["basis_cases"], ids=lambda c: json.dumps(c["basis"])
)
def test_each_suggested_n_on_an_edited_layout_is_what_the_backend_derives(case):
    b = case["basis"]
    if "duItMw" in b:
        spec = S.DcLayoutSpec(du_it_mw=b["duItMw"])
    else:
        compute = {"mva": b.get("computeMva", 4.0), "lv_kv": 0.48, "z_pct": 6.0}
        if "computeCount" in b:
            compute["count"] = b["computeCount"]
        spec = S.DcLayoutSpec(classes={"compute": compute, "support": {}})
    if case["du_count"] is None:
        with pytest.raises(L.DcLayoutError, match="more than 99"):
            L.du_count(spec, case["it_mw"])
    else:
        assert L.du_count(spec, case["it_mw"])[0] == case["du_count"]


def _editor_payload(stored: dict) -> dict:
    """What `layoutBody(layoutDraft(stored))` sends for an unedited layout
    (dcLayout.ts; dcLayout.test.ts pins the same shape): spec fields, with a
    null count, N or IT per DU left out."""

    def cls(c):
        return {k: v for k, v in c.items() if not (k == "count" and v is None)}

    out = {
        "feeder": stored["feeder"],
        "classes": {k: cls(c) for k, c in stored["classes"].items()},
        "core": {"classes": {k: cls(c) for k, c in stored["core"]["classes"].items()}},
        "shares": stored["shares"],
    }
    for k in ("du_count", "du_it_mw"):
        if stored[k] is not None:
            out[k] = stored[k]
    return out


@pytest.fixture
def made(client, tmp_path, monkeypatch, tmp_projects_dir, project_row, session_ctx):
    name = _make(
        client, tmp_path, monkeypatch, "eh_datacenter", "dc_s4", {"layout": {}}
    )
    session_ctx(client)
    return name


def test_the_editors_payload_round_trips_without_pinning_a_derived_count(client, made):
    before = _marker(client, made)
    assert before["layout"]["du"]["compute"]["count_source"] == "derived"
    r = client.put(
        URL.format(made), json={"layout": _editor_payload(before["spec"]["layout"])}
    )
    assert r.status_code == 200, r.text
    after = _marker(client, made)
    assert after["spec"]["layout"] == before["spec"]["layout"]
    assert after["layout"] == before["layout"]
    for where in ("du", "core"):
        assert {r["count_source"] for r in after["layout"][where].values()} == {
            "derived"
        }
    assert after["layout"]["du_count_source"] == "compute group"


@pytest.mark.parametrize(
    "resolved",
    [
        {"units": ["du01"]},
        {"du_count_source": "entered"},
        {"classes": {"compute": {"count_source": "derived"}}},
        {"classes": {"compute": {"demand_mw": 6.9}}},
    ],
    ids=["units", "du_count_source", "count_source", "demand_mw"],
)
def test_a_resolved_key_is_refused_never_stored(client, made, resolved):
    before = _marker(client, made)
    body = _editor_payload(before["spec"]["layout"])
    for k, v in resolved.items():
        if k == "classes":
            body["classes"]["compute"] = {**body["classes"]["compute"], **v["compute"]}
        else:
            body[k] = v
    r = client.put(URL.format(made), json={"layout": body})
    assert r.status_code == 422, r.text
    assert _marker(client, made) == before


def test_remove_from_the_editor_drops_the_spec_and_the_resolved_block(client, made):
    r = client.put(URL.format(made), json={"layout": None})
    assert r.status_code == 200, r.text
    block = _marker(client, made)
    assert "layout" not in block["spec"]
    assert "layout" not in block


@pytest.mark.parametrize(
    ("body", "n", "source"),
    [({}, 5, "compute group"), ({"du_count": 7}, 7, "entered")],
    ids=["derived", "entered"],
)
@pytest.mark.parametrize("tid", ["eh_datacenter", "eh_datacenter_staged"])
def test_create_posts_the_forms_layout_body(
    client, tmp_path, monkeypatch, tmp_projects_dir, project_row, body, n, source, tid
):
    # Both templates size on the build-out IT load, 36 MW (owner C5).
    name = _make(client, tmp_path, monkeypatch, tid, "dc_s4c", {"layout": body})
    block = _marker(client, name)
    assert (block["layout"]["du_count"], block["layout"]["du_count_source"]) == (
        n,
        source,
    )
    assert block["spec"]["layout"]["du_count"] == body.get("du_count")
    assert {r["count_source"] for r in block["layout"]["du"].values()} == {"derived"}
