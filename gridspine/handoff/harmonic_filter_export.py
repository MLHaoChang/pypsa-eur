"""
The chosen harmonic filter set as the hand-off files carry it (DC review 08, PR2b).

``chosen_branches`` reads the chosen candidate's branches from the design's
tables (``static.harmonic_filter``'s ``COLUMNS`` and ``BRANCH_COLUMNS``), each
joined to its candidate's bus and nominal voltage. Every reactance is per phase
in ohm at the filter bus's nominal voltage and the network's fundamental
frequency, as the engine computes it.

**PSS/E RAW.** ``raw_fixed_shunts``: one FIXED SHUNT record per branch, the
fundamental only. The record's fields are I, ID, STATUS, GL, BL (PowerModels.jl
``src/io/pti.jl``, ``_fixed_shunt_dtypes``); GL is "the active component of
shunt admittance to ground, entered in MW at one per unit voltage" and BL "the
reactive component ... entered in MVAR at one per-unit voltage" (powsybl,
PSS/E import documentation); a positive BL injects Mvar, so it is capacitive
(MATPOWER ``lib/psse_convert.m`` copies BL into the bus BS column, which
``lib/idx_bus.m`` defines as "MVAr injected at V = 1.0 p.u."). So BL is the
branch's fundamental Mvar at nominal U and GL its fundamental loss. The RAW
cannot represent the tuning, so each record says so in its comment.

The PowerFactory DGS mapping is in ``handoff.dgs_writer`` (``filter_rows``).
PSCAD is not written: no public source names its filter component's parameters.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from gridspine.schema.contracts import ContractError

KINDS = ("single-tuned", "c-type")
#: The comment on each RAW fixed-shunt record of a filter branch.
RAW_COMMENT = "harmonic filter branch: fundamental only, harmonic behaviour not represented in RAW"
#: Why the EMT (PSCAD) pack leaves the filter out: no public source names the component's parameters.
FILTER_NOT_IN_EMT = (
    "not exported: no public source names the PSCAD filter component's parameters"
)


@dataclass(frozen=True)
class FilterBranch:
    """
    One branch of the chosen set. ``x_c2_ohm`` is the C-type's tuned capacitor, None for a single-tuned
    branch; ``loss_mw`` the fundamental loss in R at nominal U.
    """

    name: str
    bus: str
    vn_kv: float
    kind: str
    q_mvar: float
    r_ohm: float
    x_c_ohm: float
    x_l_ohm: float
    x_c2_ohm: float | None
    loss_mw: float


def _finite(name: str, what: str, v, *, positive=False, allow_zero=False) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ContractError(
            f"harmonic filter export: {name} {what} is not a number ({v!r})"
        ) from None
    if not math.isfinite(x) or (positive and not (x > 0 or (allow_zero and x == 0))):
        raise ContractError(
            f"harmonic filter export: {name} {what} must be finite"
            f"{' and positive' if positive else ''} ({v!r})"
        )
    return x


def _field(rec, key: str, where: str):
    """``rec[key]``, or a ContractError naming ``where`` and the field when the record lacks it."""
    if not isinstance(rec, Mapping):
        raise ContractError(
            f"harmonic filter export: {where} is not a record ({rec!r})"
        )
    if key not in rec or rec[key] is None:
        raise ContractError(f"harmonic filter export: {where} has no {key}")
    return rec[key]


def _branch_no(b) -> int:
    """The branch number: a finite integer of 1 or more, else a ContractError naming the field."""
    where = f"a branch of candidate {b.get('candidate')!r}"
    v = _field(b, "branch", where)
    x = _finite(where, "branch", v)
    if x != int(x) or x < 1:
        raise ContractError(
            f"harmonic filter export: {where} branch must be an integer of 1 or more ({v!r})"
        )
    return int(x)


def chosen_branches(rows, branches) -> tuple:
    """
    The chosen candidate's branches as ``FilterBranch`` (in branch order), from the design's candidate
    ``rows`` and ``branches`` (records). Empty when no row is chosen; a ContractError when the chosen set
    does not read: more than one chosen row, no branch, an unknown kind or a value that is not finite.
    """
    for i, r in enumerate(rows):
        if not isinstance(r, Mapping):
            raise ContractError(
                f"harmonic filter export: candidate row {i} is not a record ({r!r})"
            )
    chosen = [r for r in rows if r.get("verdict") == "chosen"]
    if not chosen:
        return ()
    if len(chosen) > 1:
        raise ContractError("harmonic filter export: more than one chosen candidate")
    row = chosen[0]
    cand = _field(row, "candidate", "the chosen row")
    bus = str(_field(row, "bus", f"the chosen row (candidate {cand})"))
    vn = _finite(
        f"candidate {cand}",
        "vn_kv",
        _field(row, "vn_kv", f"the chosen row (candidate {cand})"),
        positive=True,
    )
    for i, b in enumerate(branches):
        if not isinstance(b, Mapping):
            raise ContractError(
                f"harmonic filter export: branch record {i} is not a record ({b!r})"
            )
    mine = sorted(
        (b for b in branches if b.get("candidate") == cand),
        key=_branch_no,
    )
    if not mine:
        raise ContractError(
            f"harmonic filter export: the chosen candidate {cand} has no branch"
        )
    out = []
    for b in mine:
        name = f"F{_branch_no(b)}"
        kind = b.get("kind")
        if kind not in KINDS:
            raise ContractError(
                f"harmonic filter export: {name} kind {kind!r} not in {KINDS}"
            )
        # A single-tuned branch has no tuned capacitor; a C-type must have one.
        x_c2 = (
            _finite(name, "x_c2_ohm", b.get("x_c2_ohm"), positive=True)
            if kind == "c-type"
            else None
        )
        out.append(
            FilterBranch(
                name=name,
                bus=bus,
                vn_kv=vn,
                kind=kind,
                q_mvar=_finite(
                    name, "q_mvar", _field(b, "q_mvar", name), positive=True
                ),
                r_ohm=_finite(name, "r_ohm", _field(b, "r_ohm", name), positive=True),
                x_c_ohm=_finite(
                    name, "x_c_ohm", _field(b, "x_c_ohm", name), positive=True
                ),
                x_l_ohm=_finite(
                    name, "x_l_ohm", _field(b, "x_l_ohm", name), positive=True
                ),
                x_c2_ohm=x_c2,
                loss_mw=_finite(
                    name,
                    "r_loss_fundamental_kw",
                    b.get("r_loss_fundamental_kw"),
                    positive=True,
                    allow_zero=True,
                )
                / 1000.0,
            )
        )
    return tuple(out)


def raw_fixed_shunts(branches, bus_kv: dict) -> list:
    """
    ``(bus name, ID, STATUS, GL MW, BL Mvar, comment)`` per branch for ``raw_writer.write_raw``. GL and
    BL are at 1.0 pu of the RAW bus base ``bus_kv[bus]``: the design's loss and Mvar, stated at its own U,
    scaled by (U_bus / U)^2 (a constant admittance). A bus missing from ``bus_kv`` is refused.
    """
    out = []
    for b in branches:
        if b.bus not in bus_kv:
            raise ContractError(
                f"harmonic filter export: {b.name} at bus {b.bus!r}, which the network does not have"
            )
        k = (float(bus_kv[b.bus]) / b.vn_kv) ** 2
        out.append((b.bus, b.name, 1, b.loss_mw * k, b.q_mvar * k, RAW_COMMENT))
    return out


def with_filter_shunts(net, branches):
    """
    ``net`` itself without ``branches``; else a copy with each branch a pandapower shunt at its fundamental
    (``q_mvar`` = -Q and ``p_mw`` the loss at the design's U as ``vn_kv``; pandapower's load sign, so a
    negative q is capacitive), for a load flow beside an export that carries the filter.
    """
    if not branches:
        return net
    import copy

    import pandapower as pp

    out = copy.deepcopy(net)
    bus_of = {str(n): i for i, n in out.bus["name"].items()}
    for b in branches:
        if b.bus not in bus_of:
            raise ContractError(
                f"harmonic filter export: {b.name} at bus {b.bus!r}, which the network does not have"
            )
        pp.create_shunt(
            out,
            bus_of[b.bus],
            q_mvar=-b.q_mvar,
            p_mw=b.loss_mw,
            vn_kv=b.vn_kv,
            name=f"harmonic_filter_{b.name}",
        )
    return out
