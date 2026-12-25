"""Section 7's split rule (commercial-finance.md §2.0, K1): every commercial
field carries its `lp_input` / `commercial` tag, and every input the
optimisation reads is `lp_input`, so the group switch can never hide it."""

from __future__ import annotations

import ast
import pathlib
import subprocess
import sys
from datetime import date
from types import SimpleNamespace

import pytest

from models.commercial import (
    CfdContract,
    CommercialConfig,
    ConnectionAgreement,
    DrContract,
    PpaContract,
    TariffItem,
    TariffPeriod,
)
from models.finance import FinanceInputs
from models.schemas import SolverConfigSchema
from services.commercial import field_tags as FT
from services.commercial.lp_bindings import _lp_reason, dispatch_ppas

BACKEND = pathlib.Path(__file__).resolve().parents[1]
REF = {"id": "px", "version": 1, "hash": "a" * 64, "source": "t"}
PPA = dict(tenor_years=10, seller="Wind BV", buyer="site", asset_ids=["pv"])


MODELS = [CommercialConfig, ConnectionAgreement, FinanceInputs, SolverConfigSchema]


@pytest.mark.parametrize("model", MODELS)
def test_every_field_is_tagged(model):
    assert FT.untagged(model) == [], (
        f"{model.__name__}: classify each new field as lp_input or commercial in field_tags.py"
    )


@pytest.mark.parametrize("model", MODELS)
def test_no_tag_for_a_field_that_does_not_exist(model):
    assert FT.stale(model) == []


def test_stale_names_a_removed_field():
    FT.CONNECTION_TAGS["gone"] = FT.FieldTag("commercial", "3")
    try:
        assert FT.stale(ConnectionAgreement) == ["gone"]
    finally:
        del FT.CONNECTION_TAGS["gone"]


def test_the_frontend_fixture_is_current():
    # The shell reads the tags from this file, never a hand-kept copy.
    r = subprocess.run(
        [sys.executable, str(BACKEND / "smoke" / "field_tags_fixture.py")],
        cwd=BACKEND,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr[-500:]


def test_untagged_names_a_new_field():
    class Grown(ConnectionAgreement):
        new_money_field: float | None = None

    FT.MODEL_TAGS[Grown] = FT.CONNECTION_TAGS
    try:
        assert FT.untagged(Grown) == ["new_money_field"]
    finally:
        del FT.MODEL_TAGS[Grown]


@pytest.mark.parametrize(
    "tags",
    [FT.COMMERCIAL_CONFIG_TAGS, FT.CONNECTION_TAGS, FT.FINANCE_TAGS, FT.SOLVER_TAGS],
)
def test_tags_use_the_declared_classes_and_homes(tags):
    for name, tag in tags.items():
        assert tag.cls in ("lp_input", "commercial", "by_item"), name
        assert tag.home in ("1", "3", "7a", "7b", "7c", "7d", "7e"), name


@pytest.mark.parametrize(
    ("tags", "field"),
    [
        (FT.COMMERCIAL_CONFIG_TAGS, "export_price_ref"),
        (FT.COMMERCIAL_CONFIG_TAGS, "import_price_ref"),
        (FT.COMMERCIAL_CONFIG_TAGS, "group_cap_mw"),
        (FT.COMMERCIAL_CONFIG_TAGS, "reserve_products"),
        (FT.CONNECTION_TAGS, "capacity_fee"),  # connection.add_fee_term
        (FT.SOLVER_TAGS, "discount_rate"),  # solver_config.discount_rate
        (FT.FINANCE_TAGS, "currency"),  # binding refuses another currency
    ],
)
def test_named_lp_inputs(tags, field):
    assert tags[field].cls == "lp_input"


def test_lp_discount_rate_sits_beside_wacc():
    assert (
        FT.SOLVER_TAGS["discount_rate"].home
        == FT.FINANCE_TAGS["wacc_nominal"].home
        == "7d"
    )
    assert FT.FINANCE_TAGS["wacc_nominal"].cls == "commercial"


def test_parties_live_in_7e():
    assert FT.COMMERCIAL_CONFIG_TAGS["value_flows"] == FT.FieldTag("commercial", "7e")
    assert FT.FINANCE_TAGS["participants"].home == "7e"


def _item(kind, unit, **kw) -> TariffItem:
    return TariffItem(
        id=f"{kind}_{unit}",
        kind=kind,
        unit=unit,
        periods=[TariffPeriod(name="all", rate=1.0)],
        **kw,
    )


@pytest.mark.parametrize(
    ("kind", "unit", "cls"),
    [
        ("energy", "per_kwh", "lp_input"),
        ("demand", "per_kw_month", "lp_input"),
        ("capacity", "per_kw_year", "lp_input"),
        ("capacity", "per_kva_year", "commercial"),
        ("fixed", "per_month", "commercial"),
        ("fixed", "per_day", "commercial"),
    ],
)
def test_tariff_item_class_follows_the_binding(kind, unit, cls):
    item = _item(kind, unit)
    assert FT.tariff_item_class(item) == cls
    assert (FT.tariff_item_class(item) == "lp_input") == (_lp_reason(item) is None)


def test_contract_class_follows_dispatch_ppas():
    moves = PpaContract(
        id="p1", kind="pay_as_produced", price=55.0, changes_dispatch=True, **PPA
    )
    settles = PpaContract(id="p2", kind="pay_as_produced", price=55.0, **PPA)
    cfd = CfdContract(
        id="c", strike=70.0, tenor_years=15, asset_ids=["pv"], reference_price=REF
    )
    dr = DrContract(
        id="d",
        availability_eur_per_mw_year=1.0,
        activation_eur_per_mwh=1.0,
        load_ids=["load"],
    )
    every = [moves, settles, cfd, dr]
    kept = dispatch_ppas(SimpleNamespace(contracts=every))
    assert (
        [c.id for c in every if FT.contract_class(c) == "lp_input"]
        == [c.id for c in kept]
        == ["p1"]
    )


# Every module on the LP build path that reads the tagged models, with the
# models it reads and why it is on the path. The scan matches attribute names
# against those models' fields only, so `plan.analysis_years` in a module that
# reads no `FinanceInputs` is not taken for one.
CC, CA, FI = CommercialConfig, ConnectionAgreement, FinanceInputs
LP_READERS: dict[str, tuple[tuple[type, ...], str]] = {
    "services/commercial/lp_bindings.py": (
        (CC, CA),
        "the LP wrapper: tariff, PPA and group terms",
    ),
    "services/commercial/connection.py": (
        (CC, CA),
        "the connection caps and `add_fee_term`",
    ),
    "services/commercial/binding.py": (
        (CC, CA, FI),
        "binds the price series onto the network "
        "before the solve; refuses another currency",
    ),
    "services/solver/reserve_products.py": (
        (CC,),
        "the reserve products the LP commits",
    ),
    "services/solver/cfe_constraint.py": (
        (CC,),
        "the hourly CFE constraint on the PoC",
    ),
}

# Read on the LP path but never by the LP, each with its reason.
NOT_READ_BY_THE_LP: dict[tuple[str, str], str] = {
    (
        "services/commercial/binding.py",
        "grid_cfe_share_ref",
    ): "bound for the post-solve CFE score (`settlement_inputs`)",
}

# Receivers of a dynamic `getattr` that are the PyPSA network (or its parts),
# never one of the tagged models.
NETWORK_RECEIVERS = {"n", "network", "n.links_t", "accessor"}


def _reads(path: str, models: tuple[type, ...]) -> set[str]:
    """Field names of `models` that `path` reads: `x.name`, `getattr(x, "name")`
    and `x.get("name")` (the stored mappings)."""
    fields = set().union(*(m.model_fields for m in models))
    tree = ast.parse((BACKEND / path).read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.Call):
            fn = node.func
            if getattr(fn, "id", None) in ("getattr", "hasattr") and len(node.args) > 1:
                key = node.args[1]
                if isinstance(key, ast.Constant):
                    found.add(key.value)
                else:
                    receiver = ast.unparse(node.args[0])
                    assert receiver in NETWORK_RECEIVERS, (
                        f"{path}:{node.lineno}: `{ast.unparse(node)}` cannot be resolved; "
                        "name the field it reads, or add its receiver to NETWORK_RECEIVERS with why"
                    )
            elif (
                isinstance(fn, ast.Attribute)
                and fn.attr == "get"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                found.add(node.args[0].value)
    return found & fields


def _tag(name: str, models: tuple[type, ...]) -> FT.FieldTag:
    for m in models:
        if name in FT.MODEL_TAGS[m]:
            return FT.MODEL_TAGS[m][name]
    raise AssertionError(f"{name} is read but tagged in none of {models}")


@pytest.mark.parametrize("path", sorted(LP_READERS))
def test_every_field_the_lp_reads_is_not_collapsible(path):
    models, _why = LP_READERS[path]
    read = _reads(path, models)
    assert read, f"{path} reads no tagged field: the scan is broken"
    collapsible = sorted(
        f
        for f in read
        if (path, f) not in NOT_READ_BY_THE_LP
        and all(
            FT.MODEL_TAGS[m].get(f, FT.FieldTag("lp_input", "7a")).cls == "commercial"
            for m in models
            if f in m.model_fields
        )
    )
    assert collapsible == [], f"{path} reads {collapsible}, tagged commercial"
    for f in read:
        _tag(f, models)


def test_not_read_by_the_lp_entries_are_live():
    for (path, f), _why in NOT_READ_BY_THE_LP.items():
        assert f in _reads(path, LP_READERS[path][0]), f"stale entry {path}:{f}"


def test_scan_sees_getattr_and_get_reads(tmp_path, monkeypatch):
    src = 'def f(cfg, fin):\n    return getattr(cfg, "co2_price"), fin.get("currency"), cfg.poc_link\n'
    (tmp_path / "probe.py").write_text(src)
    monkeypatch.setattr(sys.modules[__name__], "BACKEND", tmp_path)
    assert _reads("probe.py", (CC, FI)) == {"co2_price", "currency", "poc_link"}


def test_scan_refuses_an_unresolvable_getattr(tmp_path, monkeypatch):
    (tmp_path / "probe.py").write_text("def f(cfg, k):\n    return getattr(cfg, k)\n")
    monkeypatch.setattr(sys.modules[__name__], "BACKEND", tmp_path)
    with pytest.raises(AssertionError, match="cannot be resolved"):
        _reads("probe.py", (CC,))


def test_connection_fee_is_what_add_fee_term_reads():
    # `apply` copies `connection.capacity_fee` into the spec `add_fee_term` reads.
    src = (BACKEND / "services/commercial/connection.py").read_text(encoding="utf-8")
    assert "capacity_fee" in src and "FEE_SPEC_ATTR" in src
    assert FT.CONNECTION_TAGS["capacity_fee"].cls == "lp_input"
    assert ConnectionAgreement(
        kind="firm",
        import_cap_mw=1.0,
        available_from=date(2030, 1, 1),
        capacity_fee=_item("capacity", "per_kw_year"),
    ).capacity_fee


def test_only_a_ppa_changes_dispatch():
    # The predicate checks the type, not the flag alone: a non-PPA carrying
    # `changes_dispatch` (a hand-edited payload) still settles after the solve.
    odd = SimpleNamespace(type="cfd", id="c", changes_dispatch=True)
    assert FT.contract_class(odd) == "commercial"
    assert dispatch_ppas(SimpleNamespace(contracts=[odd])) == []


# Modules on the solve and sizing path that read `config.commercial` but bind
# nothing themselves, each with why. A new reader on that path must join
# LP_READERS or this list.
NOT_LP_READERS: dict[str, str] = {
    "services/solver_service.py": "hands the config to `lp_bindings.apply_commercial_for_solve`",
    "services/adequacy/sizing_loop_runner.py": "refuses the loop on commercial keys it does not "
    "reproduce (pinned below)",
    "services/adequacy/eh_study.py": "checks the PoC Link a study closes; binds nothing",
    "services/solver/solve_rules.py": "whether a capacity fee reaches the sized connection, to tell which plans a "
    "corrected rule touches; binds nothing",
}
SOLVE_PATH_DIRS = ("services/solver", "services/adequacy")
SOLVE_PATH_FILES = ("services/solver_service.py",)


def _reads_commercial(path: pathlib.Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "commercial"
            and not ast.unparse(node).startswith("services.")
        ):
            return True
        if (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", None) == "getattr"
            and len(node.args) > 1
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value == "commercial"
        ):
            return True
    return False


def test_every_solve_path_reader_of_the_commercial_config_is_listed():
    files = [p for d in SOLVE_PATH_DIRS for p in (BACKEND / d).rglob("*.py")]
    files += [BACKEND / f for f in SOLVE_PATH_FILES]
    readers = {p.relative_to(BACKEND).as_posix() for p in files if _reads_commercial(p)}
    unlisted = sorted(readers - set(LP_READERS) - set(NOT_LP_READERS))
    assert unlisted == [], f"classify {unlisted} in LP_READERS or NOT_LP_READERS"
    assert set(NOT_LP_READERS) <= readers, "stale NOT_LP_READERS entry"


# The sizing loop refuses any truthy `commercial` key outside its allowlists
# (GK A, #1711). These commercial-tagged fields bind nothing in the LP, but
# the loop refuses them: widening its allowlist is GK A's, not this slice's.
LOOP_REFUSES_THOUGH_NOT_LP: dict[str, str] = {
    "grid_cfe_share_ref": "post-solve CFE score input",
    "power_factor": "per-kVA-year bill items only",
    "provenance": "document-value metadata",
    "reference_purchases": "the investment case's counterfactual",
    "co2_price": "the valuation path (K0 derives the dispatch price from it)",
}


def test_sizing_loop_allowlist_agrees_with_the_tags():
    from services.adequacy.sizing_loop_runner import (
        COMMERCIAL_APPLIED_KEYS,
        COMMERCIAL_NO_LP_KEYS,
    )

    allow = COMMERCIAL_NO_LP_KEYS | COMMERCIAL_APPLIED_KEYS
    # Every allowlisted key is a tagged CommercialConfig field.
    assert allow <= set(FT.COMMERCIAL_CONFIG_TAGS)
    # Every commercial-tagged field is either allowed by the loop or a reasoned exception.
    commercial = {
        f for f, t in FT.COMMERCIAL_CONFIG_TAGS.items() if t.cls == "commercial"
    }
    assert (
        sorted(commercial - COMMERCIAL_NO_LP_KEYS - set(LOOP_REFUSES_THOUGH_NOT_LP))
        == []
    )
    assert set(LOOP_REFUSES_THOUGH_NOT_LP) <= commercial - allow, "stale exception"
