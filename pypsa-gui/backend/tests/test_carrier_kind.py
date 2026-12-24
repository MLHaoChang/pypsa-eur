"""One list of carrier names for the whole app (E1-35): a bus named "h2" is the same bus as "H2"."""

from __future__ import annotations

import ast
from pathlib import Path

import pandas as pd
import pypsa
import pytest

from services.adequacy.site_peak import _fixed_load, electric_bus
from services.carrier_kind import PATTERNS, carrier_kind, quoted, unknown_bus_carriers
from services.solver_service import SolverConfig
from services.validation_service import validate_for_run

BACKEND = Path(__file__).parents[1]


@pytest.mark.parametrize(
    "kind, names",
    [
        ("electricity", "|AC|dc| LV |MV|hv|low voltage|Low_Voltage|medium voltage|electricity|el|power|battery|nan|"
                        "electricity distribution grid|industry electricity|EV battery"),
        ("hydrogen", "H2|h2|hydrogen|Hydrogen|H₂|H2 pipeline|h2storage|H2 for industry|hydrogen gas"),
        ("ammonia", "NH3|nh3|ammonia"),
        ("heat", "heat|Heat|urban central heat|steam|hot water|water tanks|cooling heat"),
        ("cooling", "cooling|chilled water|cold"),
        ("co2", "co2|CO2|co2 stored"),
        ("water", "water|H2O|sea water"),
        ("fuel", "gas|Gas|natural gas|methane|LNG|methanol|biomass|oil|diesel|fuel|coal|lignite"),
        ("material", "ore|slurry|concentrate"),
        (None, "site|bus1|H2S|store|core|data centre"),
    ],
)
def test_a_name_reads_the_same_in_any_spelling(kind, names):
    assert {name: carrier_kind(name) for name in names.split("|")} == dict.fromkeys(names.split("|"), kind)
    assert carrier_kind(None) == carrier_kind(float("nan")) == "electricity"


def _hub(product: str) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(2))
    n.add("Bus", ["grid", "site", "product"], carrier=["AC", "AC", product])
    n.add("Generator", "grid", bus="grid", p_nom=50.0, marginal_cost=30.0)
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=50.0)
    n.add("Link", "stack", bus0="site", bus1="product", carrier="electrolysis", p_nom=20.0, efficiency=0.7,
          capital_cost=100.0)
    n.add("Load", ["hall", "delivery"], bus=["site", "product"], p_set=[5.0, 7.0])
    return n


def _readings(n) -> dict:
    from services.adequacy import eh_setup
    from services.business_case.linked_outputs import _electrolysers, catalogue
    from services.profile_shapes import _link_category, _load_section
    from services.results.lcoh import compute_lcoh

    n.optimize(solver_name="highs")
    frame = lambda n, comp, attr: getattr(getattr(n, comp), attr)  # noqa: E731
    return {
        "peak": _fixed_load(n).max(),
        "setup": eh_setup.suggest_eh_setup(n),
        "lcoh": compute_lcoh(n, SolverConfig(), result_df=frame)["total"]["lcoh_eur_per_mwh_h2"],
        "fleet": _electrolysers(n),
        "outputs": catalogue(n),
        "profiles": (_load_section(n, "delivery"), _link_category(n, "stack")),
    }


@pytest.mark.parametrize("name", ["h2", "hydrogen", " Hydrogen "])
def test_a_hub_reads_the_same_whatever_its_hydrogen_is_called(name):
    expected = _readings(_hub("H2"))
    assert expected["peak"] == 5.0 and expected["profiles"] == ("hydrogen", "electrolyzer")
    assert _readings(_hub(name)) == expected


@pytest.mark.parametrize("name", ["Gas", "natural gas", "nh3", "ammonia", "steam", "cooling", "water", "fuel"])
def test_other_energy_is_no_electric_load(name):
    n = _hub(name)
    assert not electric_bus(n, "product") and _fixed_load(n).max() == 5.0


def test_an_unknown_carrier_counts_and_is_named():
    n = _hub("pinot")
    assert _fixed_load(n).max() == 12.0
    assert unknown_bus_carriers(n) == {"pinot": ["product"]}
    said = [i for i in validate_for_run(n, SolverConfig()) if i.code == "bus_carrier_unknown"]
    assert [(i.severity, i.name) for i in said] == [("warning", "product")]
    assert said[0].message == (
        "The app doesn't know the carrier “pinot” of bus “product”, so it counts the loads there in the site's "
        "electric peak. If it carries electricity, set the carrier to AC; if not, for example to H2, heat or gas.")
    n.add("Bus", "second", carrier="pinot")
    assert "of buses “product” and “second”" in next(
        i.message for i in validate_for_run(n, SolverConfig()) if i.code == "bus_carrier_unknown")
    n.buses["unit"] = "t"    # a product bus is known by its unit
    assert unknown_bus_carriers(n) == {} == unknown_bus_carriers(_hub("H2"))


def test_names_are_quoted_up_to_five():
    assert [quoted(list(x)) for x in ("a", "ab", "abc", "abcde", "abcdefg")] == [
        "“a”", "“a” and “b”", "“a”, “b” and “c”", "“a”, “b”, “c”, “d” and “e”",
        "“a”, “b”, “c”, “d”, “e” and 2 more"]


def test_the_page_holds_the_same_patterns():
    page = (BACKEND.parent / "frontend/src/utils/busCarriers.ts").read_text(encoding="utf-8")
    listed = page.split("const KINDS: [string, RegExp][] = [\n")[1].split("]\n")[0]
    assert listed == "".join(f"  ['{kind}', /{pattern}/],\n" for kind, pattern in PATTERNS)


#: Lists that decide what the solve or the reliability figures count: they move with a solve rule (E1-46).
AWAITING_E1_46 = {
    "services/commercial/participants.py", "services/study/supply_architectures.py", "services/study_chain/mix.py",
    "services/solver/assumptions.py", "services/profile_shapes.py"}


def _own_list(tree: ast.AST) -> bool:
    """A literal that names two electric carriers, or a carrier compared with "H2" or "NH3"."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Set | ast.Tuple | ast.List):
            names = {e.value.strip().lower() for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
            if len(names & {"ac", "dc", "lv", "mv", "hv", "low voltage", "electricity"}) > 1:
                return True
        if isinstance(node, ast.Compare) and "carrier" in (text := ast.unparse(node)) and "_kind(" not in text:
            for side in (node.left, *node.comparators):
                if isinstance(side, ast.Constant) and side.value in ("AC", "H2", "NH3", "hydrogen", "ammonia"):
                    return True
    return False


def test_no_reader_keeps_its_own_list_of_names():
    found = {
        str(path.relative_to(BACKEND)) for folder in ("services", "routers", "harness")
        for path in (BACKEND / folder).rglob("*.py") if _own_list(ast.parse(path.read_text(encoding="utf-8")))}
    assert found == AWAITING_E1_46
