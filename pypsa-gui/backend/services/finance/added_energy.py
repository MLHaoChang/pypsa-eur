"""What an investment adds, for its cost per MWh (E5-02, owner decision BC-LCOE-1): the electricity
the owner makes over the comparison site's, and the running cost it adds over that site's.

With a comparison site the LCOE divides by the ADDED electricity, never by all of the owner's: the
cost above it is the added cost, so both cover the same units. Without one the site has nothing of
the owner's, and all of its output counts, as before.

Not established, with one reason code (`NOT_ESTABLISHED`), when the output of a unit is not known,
when the investment adds almost none (`LIMIT`), or when it lowers the cost it is divided by."""

from __future__ import annotations

import numpy as np

from services.finance.case import FinanceCase, TemplateLine
from services.finance.cashflow import STREAM_CLASS, Operating
from services.finance.metrics import powers

#: At or below this share the figure says nothing: of the output of the new capacity, or, where no
#: new capacity runs, of all the owner's output (discounted).
LIMIT = 0.05

GENERATION_UNKNOWN = "generation_unknown"  # followed by ":<unit>, <unit>"
ALMOST_NO_ENERGY = "investment_adds_almost_no_energy"
COST_NOT_ADDED = "investment_lowers_the_cost"
MAKES_PRODUCT = "investment_makes_another_product"  # followed by ":<unit>, <unit>"
#: BC-LCOE-2, open with the owner: no LCOE for an investment in product equipment. The one switch.
PRODUCT_RULE = True
NOT_ESTABLISHED = "lcoe_not_established:"

#: Each reason in words, the one sentence the screen, the workbook, the report and the chat show.
WORDS = {
    GENERATION_UNKNOWN: "the app cannot tell how much electricity {units} adds: either the fuel is partly bought "
    "and partly made on the site, or the app does not know what kind of energy comes out",
    ALMOST_NO_ENERGY: "the investment adds almost no electricity, so a cost per MWh of it says nothing. "
    "Read NPV and IRR; “Cost per MWh served (study)” prices the site's supply",
    MAKES_PRODUCT: "the investment makes another product ({units}), and its cost is no cost of electricity. "
    "Read that product\u2019s own cost, NPV and IRR",
    COST_NOT_ADDED: "the investment saves the owner's units more running cost than it adds. Read NPV and IRR",
}


def not_established_words(flags) -> str | None:
    """Why the case has no LCOE, from its flags; None when it has one or gives no such reason."""
    code = next(
        (f[len(NOT_ESTABLISHED) :] for f in flags if f.startswith(NOT_ESTABLISHED)), ""
    )
    code, _, units = code.partition(":")
    return WORDS[code].format(units=units) if code in WORDS else None


#: One purchase under several names: a bill item, the energy bought behind it, its network charge.
_BILL = frozenset(s for s, c in STREAM_CLASS.items() if c == "tariff") | {
    "energy_wholesale",
    "ppa_settlement",
    "cfd_settlement",
}
_OWN = frozenset({"fom", "vom", "fuel"})


def _group(ln: TemplateLine) -> str:
    if ln.key.startswith("co2:"):
        return "co2"
    if ln.product:
        return "product"
    if ln.source == "asset" and ln.stream in _OWN:
        return "other output" if ln.other_output else "own"
    return "bill" if ln.stream in _BILL else ln.stream


def added_costs(op: Operating, cf_op: Operating | None) -> np.ndarray:
    """The running cost the investment adds, per year. The owner's own units (O&M and fuel) count
    with their sign: when a new unit takes over an old one's output, that energy and its fuel both
    drop out. Every other group of lines (the bill with bought energy and network, bought products,
    CO2, the owner's units that make no electricity, each other stream) is netted first, however many lines it is written in, and counts only
    where it costs more than on the comparison site: a saving is value, not a negative cost."""
    n = op.tl.n
    net: dict[str, list[np.ndarray]] = {}
    for side, o in enumerate((op, cf_op)):
        for key, arr in (o.lines if o is not None else {}).items():
            meta = o.line_meta[key]
            if arr is not None and not meta.value_not_cost:
                net.setdefault(_group(meta), [np.zeros(n), np.zeros(n)])[side] += arr
    out = np.zeros(n)
    for group, (own, site) in net.items():
        if group == "own":
            out += site - own
        elif group in ("bill", "product", "co2", "other output"):
            out += np.clip(site - own, 0.0, None)
        else:  # a revenue stream too: only a year it costs money is a cost
            out += np.clip(
                np.clip(-own, 0.0, None) - np.clip(-site, 0.0, None), 0.0, None
            )
    return out


def _units(op: Operating | None) -> dict[str, np.ndarray | None]:
    return {} if op is None else op.electricity()


def added_energy(
    case: FinanceCase, op: Operating, cf_op: Operating | None, rate: float
) -> tuple[np.ndarray | None, str | None]:
    """(the electricity the investment adds per year, why a cost per MWh of it is not established).
    `rate` discounts both sides of the limit."""
    n = op.tl.n
    unknown = sorted(
        {u for o in (op, cf_op) for u, e in _units(o).items() if e is None}
    )
    if unknown:
        return None, f"{GENERATION_UNKNOWN}:{', '.join(unknown)}"
    own, site = (
        np.sum([np.zeros(n), *_units(o).values()], axis=0) for o in (op, cf_op)
    )
    added = own - site
    if not case.counterfactual:
        return added, None
    if PRODUCT_RULE and case.product_equipment:
        return added, f"{MAKES_PRODUCT}:{', '.join(case.product_equipment)}"
    share = case.new_capacity_share
    new = np.sum(
        [np.zeros(n), *(e * share.get(u, 1.0) for u, e in op.electricity().items())],
        axis=0,
    )

    def pv(e):
        return float(np.sum(e / powers(1.0 + rate, np.arange(n))))

    base = pv(new) if pv(new) > 0 else pv(own)
    return added, (ALMOST_NO_ENERGY if pv(added) <= LIMIT * base else None)
