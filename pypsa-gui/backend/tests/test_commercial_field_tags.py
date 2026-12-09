"""Section 7's split rule (commercial-finance.md §2.0, K1): every commercial
field carries its `lp_input` / `commercial` tag, and every input the
optimisation reads is `lp_input`, so the group switch can never hide it."""
from __future__ import annotations

import ast
import pathlib
from datetime import date
from types import SimpleNamespace

import pytest

from models.commercial import (CfdContract, CommercialConfig, ConnectionAgreement, DrContract,
                               PpaContract, TariffItem, TariffPeriod)
from models.finance import FinanceInputs
from services.commercial import field_tags as FT
from services.commercial.lp_bindings import _lp_reason, dispatch_ppas

BACKEND = pathlib.Path(__file__).resolve().parents[1]
REF = {"id": "px", "version": 1, "hash": "a" * 64, "source": "t"}
PPA = dict(tenor_years=10, seller="Wind BV", buyer="site", asset_ids=["pv"])


@pytest.mark.parametrize("model", [CommercialConfig, ConnectionAgreement, FinanceInputs])
def test_every_field_is_tagged(model):
    assert FT.untagged(model) == [], (
        f"{model.__name__}: classify each new field as lp_input or commercial in field_tags.py")


@pytest.mark.parametrize("model", [CommercialConfig, ConnectionAgreement, FinanceInputs])
def test_no_tag_for_a_field_that_does_not_exist(model):
    assert set(FT.MODEL_TAGS[model]) <= set(model.model_fields)


def test_untagged_names_a_new_field():
    class Grown(ConnectionAgreement):
        new_money_field: float | None = None
    FT.MODEL_TAGS[Grown] = FT.CONNECTION_TAGS
    try:
        assert FT.untagged(Grown) == ["new_money_field"]
    finally:
        del FT.MODEL_TAGS[Grown]


@pytest.mark.parametrize("tags", [FT.COMMERCIAL_CONFIG_TAGS, FT.CONNECTION_TAGS,
                                  FT.FINANCE_TAGS, FT.SOLVER_TAGS])
def test_tags_use_the_declared_classes_and_homes(tags):
    for name, tag in tags.items():
        assert tag.cls in ("lp_input", "commercial", "by_item"), name
        assert tag.home in ("1", "3", "7a", "7b", "7c", "7d", "7e"), name


@pytest.mark.parametrize(("tags", "field"), [
    (FT.COMMERCIAL_CONFIG_TAGS, "export_price_ref"),
    (FT.COMMERCIAL_CONFIG_TAGS, "import_price_ref"),
    (FT.COMMERCIAL_CONFIG_TAGS, "group_cap_mw"),
    (FT.COMMERCIAL_CONFIG_TAGS, "co2_price"),
    (FT.COMMERCIAL_CONFIG_TAGS, "reserve_products"),
    (FT.CONNECTION_TAGS, "capacity_fee"),        # connection.add_fee_term
    (FT.SOLVER_TAGS, "discount_rate"),           # solver_config.discount_rate
])
def test_named_lp_inputs(tags, field):
    assert tags[field].cls == "lp_input"


def test_lp_discount_rate_sits_beside_wacc():
    assert FT.SOLVER_TAGS["discount_rate"].home == FT.FINANCE_TAGS["wacc_nominal"].home == "7d"
    assert FT.FINANCE_TAGS["wacc_nominal"].cls == "commercial"


def test_parties_live_in_7e():
    assert FT.COMMERCIAL_CONFIG_TAGS["value_flows"] == FT.FieldTag("commercial", "7e")
    assert FT.FINANCE_TAGS["participants"].home == "7e"


def _item(kind, unit, **kw) -> TariffItem:
    return TariffItem(id=f"{kind}_{unit}", kind=kind, unit=unit,
                      periods=[TariffPeriod(name="all", rate=1.0)], **kw)


@pytest.mark.parametrize(("kind", "unit", "cls"), [
    ("energy", "per_kwh", "lp_input"),
    ("demand", "per_kw_month", "lp_input"),
    ("capacity", "per_kw_year", "lp_input"),
    ("capacity", "per_kva_year", "commercial"),
    ("fixed", "per_month", "commercial"),
    ("fixed", "per_day", "commercial"),
])
def test_tariff_item_class_follows_the_binding(kind, unit, cls):
    item = _item(kind, unit)
    assert FT.tariff_item_class(item) == cls
    assert (FT.tariff_item_class(item) == "lp_input") == (_lp_reason(item) is None)


def test_contract_class_follows_dispatch_ppas():
    moves = PpaContract(id="p1", kind="pay_as_produced", price=55.0, changes_dispatch=True, **PPA)
    settles = PpaContract(id="p2", kind="pay_as_produced", price=55.0, **PPA)
    cfd = CfdContract(id="c", strike=70.0, tenor_years=15, asset_ids=["pv"], reference_price=REF)
    dr = DrContract(id="d", availability_eur_per_mw_year=1.0, activation_eur_per_mwh=1.0,
                    load_ids=["load"])
    every = [moves, settles, cfd, dr]
    kept = dispatch_ppas(SimpleNamespace(contracts=every))
    assert [c.id for c in every if FT.contract_class(c) == "lp_input"] == [c.id for c in kept] == ["p1"]


# The optimisation's readers of `CommercialConfig`: the LP wrapper, the
# connection fee term and the solve's derived CO2 price.
LP_READERS = ["services/commercial/lp_bindings.py", "services/commercial/connection.py",
              "services/solver/assumptions.py"]


def _attrs_read(path: str) -> set[str]:
    tree = ast.parse((BACKEND / path).read_text(encoding="utf-8"))
    return {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}


@pytest.mark.parametrize("path", LP_READERS)
def test_every_commercial_field_the_lp_reads_is_not_collapsible(path):
    read = _attrs_read(path) & set(CommercialConfig.model_fields)
    assert read, f"{path} reads no CommercialConfig field: the scan is broken"
    collapsible = sorted(f for f in read if FT.COMMERCIAL_CONFIG_TAGS[f].cls == "commercial")
    assert collapsible == [], f"{path} reads {collapsible}, tagged commercial"



def test_connection_fee_is_what_add_fee_term_reads():
    # `apply` copies `connection.capacity_fee` into the spec `add_fee_term` reads.
    src = (BACKEND / "services/commercial/connection.py").read_text(encoding="utf-8")
    assert "capacity_fee" in src and "FEE_SPEC_ATTR" in src
    assert FT.CONNECTION_TAGS["capacity_fee"].cls == "lp_input"
    assert ConnectionAgreement(kind="firm", import_cap_mw=1.0, available_from=date(2030, 1, 1),
                               capacity_fee=_item("capacity", "per_kw_year")).capacity_fee
