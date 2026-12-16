"""The PPA dispatch rule, one case table for the LP and the 7b form (SCU04 K7a,
GK B plan condition 1).

`frontend/src/pages/results/investment/ppaDispatchCases.json` holds every case;
`ppaDispatch.test.ts` runs the same file through the form's `dispatchRefusal`.
Here each case runs through `lp_bindings._ppa_dispatch_spec` on the edge
fixture, and the table's asset list (what the form sees) is pinned against the
designer context the form reads it from. The two network-level refusals
(snapshots that are not dates, periods that are not years) are not in the
table: the form cannot judge them and says so.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from models.commercial import CommercialConfig
from services.commercial import lp_bindings as L
from services.commercial import participants as P
from tests.fixtures.investment_case.edge_15min import build_edge_15min

TABLE = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "src"
        / "pages"
        / "results"
        / "investment"
        / "ppaDispatchCases.json"
    ).read_text()
)

# The model's own refusal (PpaContract), before the binding is reached.
MODEL_REASON = {"financial_settlement": "a financial PPA settles after the solve"}
# The LP's reason, by the table's code (the words the binding raises today).
REASON = {
    "site_not_buyer": "is not the buyer",
    "not_pay_as_produced": "only pay_as_produced changes dispatch",
    "not_fixed_price": "only a fixed price changes dispatch",
    "volume_cap": "a volume cap is an annual limit",
    "asset_twice": "an asset is listed twice",
    "not_generator": "is not a Generator",
    "not_on_site": "is not on-site",
    "asset_in_two": "is in two changes_dispatch PPAs",
}


def _network():
    n = build_edge_15min()
    n.add("Carrier", "wind")
    n.add("Carrier", "heat")
    n.add("Generator", "wind", bus="site", carrier="wind", p_nom=10.0)
    # A heat bus behind the meter: its collector is on site but makes no electricity.
    n.add("Bus", "site_heat", carrier="heat")
    n.add("Link", "boiler", bus0="site", bus1="site_heat", p_nom=5.0, carrier="heat")
    n.add("Generator", "solar_heat", bus="site_heat", carrier="heat", p_nom=3.0)
    return n


def _cfg(contracts, site_party: str | None = None) -> CommercialConfig:
    return CommercialConfig.model_validate(
        {
            "poc_link": "import",
            "site_party": site_party or TABLE["site_party"],
            "contracts": contracts,
        }
    )


def _case_cfg(case) -> CommercialConfig:
    earlier = [
        {**TABLE["base"], "id": f"earlier_{i}", "asset_ids": ids}
        for i, ids in enumerate(case.get("earlier", []))
    ]
    cfg = _cfg([*earlier, {**TABLE["base"], **case["ppa"]}], case.get("site_party"))
    if "force_asset_ids" in case:
        # The model refuses a repeated id itself; the LP's own branch is reached
        # only by a config built around it, as a stored P0-era payload could be.
        cfg.contracts[-1].asset_ids = list(case["force_asset_ids"])
    return cfg


def test_the_table_has_a_case_for_every_refusal():
    assert {c["expected"] for c in TABLE["cases"]} - {None} == set(REASON) | set(
        MODEL_REASON
    )


def test_the_form_sees_the_designer_context_the_backend_serves():
    """`site_generator` is `lp_bindings.site_generators`, served by the designer route."""
    n = _network()
    ctx = P.designer_context(n, _cfg([]))
    served = {
        a["name"]: a
        for a in ctx["assets"]
        if a["component"] in ("Generator", "StorageUnit")
    }
    for a in TABLE["assets"]:
        assert served[a["name"]]["component"] == a["component"], a["name"]
        assert served[a["name"]]["site_generator"] is a["site_generator"], a["name"]
    assert ctx["site_party"] == TABLE["site_party"]


def test_only_a_generator_is_a_site_generator_even_by_a_shared_name():
    """Names are unique per class only: a Store called like an on-site generator is not one."""
    n = _network()
    n.add("Store", "pv", bus="site", carrier="solar", e_nom=1.0)
    ctx = P.designer_context(n, _cfg([]))
    flags = {(a["component"], a["name"]): a["site_generator"] for a in ctx["assets"]}
    assert flags[("Generator", "pv")] is True
    assert flags[("Store", "pv")] is False


@pytest.mark.parametrize("case", TABLE["cases"], ids=lambda c: c["name"])
def test_each_case_through_the_lp_binding(case):
    if case["expected"] in MODEL_REASON:
        with pytest.raises(ValidationError, match=MODEL_REASON[case["expected"]]):
            _case_cfg(case)
        return
    n = _network()
    for a in case.get("extra_assets", []):
        assert a["component"] == "Store", "only a Store is built here"
        n.add("Store", a["name"], bus="site", carrier="solar", e_nom=1.0)
    cfg = _case_cfg(case)
    if case["expected"] is None:
        spec = L._ppa_dispatch_spec(n, cfg)
        assert spec is not None and set(cfg.contracts[-1].asset_ids) <= set(spec)
    else:
        with pytest.raises(L.CommercialBindingError) as e:
            L._ppa_dispatch_spec(n, cfg)
        msg = str(e.value)
        assert "'ppa_x'" in msg  # this PPA, not an earlier one
        assert REASON[case["expected"]] in msg


# ── GK B plan condition 5: the 7b asset pickers' classes are the backend's ──

_MODEL_TS = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "pages"
    / "results"
    / "investment"
    / "contractModel.ts"
)


def frontend_asset_classes(src: str) -> dict[str, list[str]] | None:
    """CONTRACT_ASSET_CLASSES as written in contractModel.ts (read tolerantly)."""
    import re

    m = re.search(r"CONTRACT_ASSET_CLASSES[^=]*=\s*\{(.*?)\n\}", src, re.S)
    if not m:
        return None
    return {
        k: re.findall(r"'([A-Za-z]+)'", v)
        for k, v in re.findall(r"(\w+):\s*\[([^\]]*)\]", m.group(1))
    }


def test_the_pickers_asset_classes_are_the_bindings():
    frames = {frame: comp for comp, frame in P._DESIGNER_FRAMES}
    backend = {
        t: [frames[f] for f in fs] for t, fs in L._CONTRACT_ASSET_CLASSES.items()
    }
    assert frontend_asset_classes(_MODEL_TS.read_text()) == backend


def test_the_reader_sees_a_changed_class():
    src = "export const CONTRACT_ASSET_CLASSES: X = {\n  ppa: ['Generator'],\n  lease: ['Store', 'Link'],\n}\n"
    assert frontend_asset_classes(src) == {
        "ppa": ["Generator"],
        "lease": ["Store", "Link"],
    }
    assert frontend_asset_classes("const OTHER = {}\n") is None


# ── the model's bounds on each contract number, as the 7b form words them (UX rule bq) ──

_BOUND_TOKENS = {
    "GE0": {"ge": 0},
    "GT0": {"gt": 0},
    "SHARE": {"gt": 0, "le": 1},
    "{ minimum: 1 }": {"ge": 1},
}


def frontend_bounds(src: str) -> dict[tuple[str, str], dict]:
    """(type, key) -> bounds for every spec in CONTRACT_FIELDS that has one."""
    import re

    body = src[
        src.index("export const CONTRACT_FIELDS") : src.index(
            "export const CONTRACT_TYPES"
        )
    ]
    out = {}
    for typ, block in re.findall(r"\n  (\w+): common\(\[(.*?)\n  \]\)", body, re.S):
        for key, rest in re.findall(r"\{ key: '(\w+)'([^\n]*)", block):
            m = re.search(r"bounds: (GE0|GT0|SHARE|\{ minimum: 1 \})", rest)
            if m:
                out[(typ, key)] = _BOUND_TOKENS[m.group(1)]
    return out


def test_every_bounded_contract_number_has_its_hint():
    from models import commercial as M

    models = {
        "ppa": M.PpaContract,
        "cfd": M.CfdContract,
        "dr": M.DrContract,
        "lease": M.LeaseContract,
        "eaas": M.EaasContract,
        "retail": M.RetailContract,
    }
    shown = frontend_bounds(_MODEL_TS.read_text())
    for typ, model in models.items():
        for key, field in model.model_fields.items():
            want = {}
            for meta in field.metadata:
                for attr in ("ge", "gt", "le", "lt"):
                    if getattr(meta, attr, None) is not None:
                        want[attr] = getattr(meta, attr)
            if want and key in {k for t, k in shown if t == typ} | _form_keys(typ):
                assert shown.get((typ, key)) == want, (typ, key)


def _form_keys(typ: str) -> set[str]:
    import re

    body = _MODEL_TS.read_text()
    m = re.search(rf"\n  {typ}: common\(\[(.*?)\n  \]\)", body, re.S)
    return set(re.findall(r"\{ key: '(\w+)'", m.group(1))) if m else set()


# ── every choice the model allows has its words on the 7b form (UX 52 ask 4) ──

_WORDS_TS = _MODEL_TS.with_name("contractWords.ts")


def frontend_option_words(src: str) -> dict[str, set[str]]:
    """OPTION_WORDS in contractWords.ts: field key -> the stored values it words."""
    import re

    body = src[src.index("export const OPTION_WORDS") :]
    body = body[: body.index("\n}\n")]
    return {
        k: set(re.findall(r"(\w+): '", v))
        for k, v in re.findall(r"\n  (\w+): \{(.*?)\}", body, re.S)
    }


def test_every_model_choice_has_its_words():
    import typing

    from models import commercial as M

    words = frontend_option_words(_WORDS_TS.read_text())
    for model, key in (
        (M.PpaContract, "kind"),
        (M.PpaContract, "pricing"),
        (M.PpaContract, "settlement"),
        (M.CfdContract, "reference"),
    ):
        ann = model.model_fields[key].annotation
        allowed = {a for a in typing.get_args(ann) if isinstance(a, str)} or set(
            typing.get_args(typing.get_args(ann)[0]) if typing.get_args(ann) else ()
        )
        assert allowed, (model.__name__, key)
        assert allowed <= words.get(key, set()), (
            model.__name__,
            key,
            allowed - words.get(key, set()),
        )
