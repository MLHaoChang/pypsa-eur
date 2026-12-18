"""
The data-centre campus as repeated deployment units (DC 14 S1): the layout
spec, the load split and the transformer-rating check.

A campus is N identical deployment units (DU) plus one core unit, each on its
own MV radial feeder. Inside a unit, one transformer group per load class
(compute, support, chillers, mechanical) feeds its own bus. The LP stays
lumped (owner C1): the layout is read only by the campus electrical net, so
nothing here touches the PyPSA network.

The split conserves what the LP sees, per hour (IT = ``it_load``, NONIT =
``cooling``, OFFICE = ``offices``):

* each DU's compute class takes IT / N;
* the core takes ``core_share`` × NONIT and each DU (1 − ``core_share``) × NONIT / N;
* within a unit, chillers take ``chiller_share`` and mechanical ``mech_share``
  of the unit's non-IT, when the unit has that class; support carries the
  remainder (owner C3). A unit without a chillers class (the core by default)
  therefore carries its chiller share on support (GK A (47), option a);
* offices go to the core's support class as their own load.

One split load per (unit, class, source series), so a class's rated demand is
the sum of its loads' peaks (the conservative figure the check uses).

A class count the user did not enter is derived: the smallest count whose
group (count × mva × ``SIZING_PF``) covers the class's rated demand. An
entered count is checked and refused when the demand is above it (owner C6),
never raised (GK A (47) S1-1). Every default here is assumed: no vendor or
measured figure. Nominal voltages after IEC 60038 / ANSI C84.1, transformer
data after IEC 60076.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass

import numpy as np

from models.dc_layout_spec import (  # noqa: F401  (the spec is part of this module's API)
    CLASS_DEFAULTS,
    CORE_CLASSES,
    DU_CLASSES,
    MAX_COUNT,
    TOL,
    DcClassSpec,
    DcCoreSpec,
    DcFeederSpec,
    DcLayoutSpec,
    DcSharesSpec,
)

#: The campus sizing power factor (``gridspine.producers.campus.SIZING_PF``): a
#: transformer group carries count × mva × SIZING_PF MW.
SIZING_PF = 0.95
#: The DU size when neither ``du_count`` nor ``du_it_mw`` is entered: this many
#: compute transformers (unless the compute count is entered), so
#: N = ceil(IT MW / (2 × 4.0 MVA × 0.95)). Assumed.
DU_SIZE_COMPUTE_COUNT = 2


class DcLayoutError(ValueError):
    """A layout that cannot be built; ``field`` names the input."""

    def __init__(self, message: str, field: str | None = None):
        super().__init__(message)
        self.field = field


# ── the split ────────────────────────────────────────────────────────────────


def unit_names(n_du: int) -> list[str]:
    """``du01`` … ``duNN``."""
    return [f"du{i:02d}" for i in range(1, n_du + 1)]


def class_shares(classes, shares: DcSharesSpec) -> dict[str, float]:
    """Each non-IT class's share of its unit's non-IT: chillers and mechanical
    as given when present, support the remainder (so a missing class's share
    lands on support). Compute takes no non-IT."""
    own = {"chillers": shares.chiller_share, "mechanical": shares.mech_share}
    out = {k: own[k] for k in ("chillers", "mechanical") if k in classes}
    # Clamped: at the share tolerance (sum up to 1 + 1e-9) the remainder would
    # be a hair below 0, and no split load is negative (GK A (47) R2).
    out["support"] = max(0.0, 1.0 - sum(out.values()))
    return out


def split(
    layout: DcLayoutSpec, n_du: int, it, nonit, office
) -> dict[tuple[str, str, str], np.ndarray]:
    """The split loads, keyed ``(unit, class, source)`` with source the lumped
    load it is a share of (``it_load``, ``cooling``, ``offices``). Zero-share
    loads are kept, so every class group has its load row."""
    it, nonit, office = (np.asarray(x, dtype=float) for x in (it, nonit, office))
    if n_du < 1:
        raise DcLayoutError(
            "du_count: at least one deployment unit", "dc_load.layout.du_count"
        )
    core_share = layout.shares.core_share
    du_nonit = (1.0 - core_share) * nonit / n_du
    core_nonit = core_share * nonit
    out: dict[tuple[str, str, str], np.ndarray] = {}
    du_shares = class_shares(layout.classes, layout.shares)
    for unit in unit_names(n_du):
        out[(unit, "compute", "it_load")] = it / n_du
        for cls, share in du_shares.items():
            out[(unit, cls, "cooling")] = share * du_nonit
    for cls, share in class_shares(layout.core.classes, layout.shares).items():
        out[("core", cls, "cooling")] = share * core_nonit
    out[("core", "support", "offices")] = office.copy()
    return out


def demands(
    parts: dict[tuple[str, str, str], np.ndarray],
) -> dict[tuple[str, str], float]:
    """Each (unit, class)'s rated demand: the sum of its loads' peaks (MW)."""
    out: dict[tuple[str, str], float] = {}
    for (unit, cls, _src), p in parts.items():
        out[(unit, cls)] = out.get((unit, cls), 0.0) + float(np.max(p))
    return out


# ── counts and the rating check ──────────────────────────────────────────────


def fit_count(demand_mw: float, group_mw: float) -> int:
    """The smallest count ≥ 1 with count × group_mw ≥ demand_mw − TOL. An
    exact multiple gives that multiple, never one more from float error.
    A demand beyond ``MAX_COUNT`` groups (or not finite) gives ``MAX_COUNT + 1``
    at once, which every caller refuses: the loops below stay bounded."""
    ratio = demand_mw / group_mw
    if not math.isfinite(ratio) or ratio > MAX_COUNT + 1:
        return MAX_COUNT + 1
    k = max(1, math.ceil(ratio))
    while k > 1 and demand_mw <= (k - 1) * group_mw + TOL:
        k -= 1
    while demand_mw > k * group_mw + TOL:
        k += 1
    return k


def du_count(layout: DcLayoutSpec, it_mw: float) -> tuple[int, str]:
    """N and its basis (``entered``, ``du_it_mw`` or ``compute group``) for the
    build-out IT MW (owner C5: one campus on the build-out layout)."""
    if layout.du_count is not None:
        return layout.du_count, "entered"
    if layout.du_it_mw is not None:
        n, basis = fit_count(it_mw, layout.du_it_mw), "du_it_mw"
    else:
        c = layout.classes["compute"]
        count = c.count if c.count is not None else DU_SIZE_COMPUTE_COUNT
        n, basis = fit_count(it_mw, count * c.mva * SIZING_PF), "compute group"
    if n > MAX_COUNT:
        raise DcLayoutError(
            f"dc_load.layout.du_count: {it_mw:g} MW of IT needs more than {MAX_COUNT} "
            "deployment units of this size; enter larger units",
            "dc_load.layout.du_count",
        )
    return n, basis


#: The campus study's layout pin (GK A (54) Q1, condition 1): the digest of
#: the layout the campus file was drafted from, beside it, and the one a run
#: read, in the run. Neither is written without a layout.
LAYOUT_DRAFTED_FILE = "dc_layout_drafted.json"
LAYOUT_USED_FILE = "dc_layout_used.json"


def in_service(n_du: int, phase_it_mw: list[float]) -> list[int]:
    """The deployment units in service in each phase (owner C5, GK A (54) Q3):
    every drawn DU carries the build-out IT / N, so a phase needs
    ``fit_count(phase IT, build-out / N)`` of them and the build-out phase
    exactly N (``fit_count``'s tolerance absorbs the float in ``N × (b / N)``)."""
    per_du = max(phase_it_mw) / n_du
    return [fit_count(it, per_du) for it in phase_it_mw]


def digest(drafted: dict | None) -> str | None:
    """The sha256 of a ``draft_layout`` dict as canonical JSON (sorted keys, no
    NaN), or None without a layout: the campus study's layout pin."""
    if drafted is None:
        return None
    text = json.dumps(drafted, sort_keys=True, allow_nan=False)
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass(frozen=True)
class ClassRow:
    """One class group as resolved: its count and whether it was derived."""

    count: int
    derived: bool
    demand_mw: float


@dataclass(frozen=True)
class Resolved:
    """A layout resolved against the template's series."""

    du_count: int
    du_basis: str
    du: dict[str, ClassRow]
    core: dict[str, ClassRow]

    def block(self) -> dict:
        """What the ``dc_load`` marker carries under ``layout``."""

        def rows(d):
            return {
                k: {
                    "count": r.count,
                    "count_source": "derived" if r.derived else "entered",
                    "demand_mw": round(r.demand_mw, 6),
                }
                for k, r in d.items()
            }

        return {
            "du_count": self.du_count,
            "du_count_source": self.du_basis,
            "units": unit_names(self.du_count),
            "du": rows(self.du),
            "core": rows(self.core),
        }


def _group_words(cls: str, where: str, demand: float, count: int, mva: float) -> str:
    cap = count * mva * SIZING_PF
    return (
        f"{cls} in {where}: peak {demand:.3f} MW is above {count} × {mva:g} MVA × "
        f"{SIZING_PF:g} = {cap:.3f} MW"
    )


def resolve(layout: DcLayoutSpec, it_mw: float, it, nonit, office) -> Resolved:
    """N, every class count (entered or derived) and the check: an entered
    count whose group is below its class's rated demand, or a derived count
    above ``MAX_COUNT``, is refused naming the unit and the class; every
    failing class is named, joined."""
    n, basis = du_count(layout, it_mw)
    d = demands(split(layout, n, it, nonit, office))
    names = unit_names(n)
    span = names[0] if n == 1 else f"{names[0]}–{names[-1]}"
    problems: list[tuple[str, str]] = []
    out: dict[str, dict[str, ClassRow]] = {"du": {}, "core": {}}
    for kind, classes, where, prefix in (
        (
            "du",
            layout.classes,
            (
                f"each of the {n} deployment units ({span})"
                if n > 1
                else f"the deployment unit ({span})"
            ),
            "classes",
        ),
        ("core", layout.core.classes, "the core unit", "core.classes"),
    ):
        unit = names[0] if kind == "du" else "core"
        for cls, spec in classes.items():
            # DUs are identical: the demand of one is every DU's.
            demand = d[(unit, cls)]
            field = f"dc_load.layout.{prefix}.{cls}.count"
            if not math.isfinite(demand):
                # A NaN peak would pass every comparison below (GK A (47) review).
                # No row: a problem always refuses the whole layout below.
                problems.append((field, f"{cls} in {where}: the peak is not a number"))
            elif spec.count is None:
                k = fit_count(demand, spec.mva * SIZING_PF)
                if k > MAX_COUNT:
                    problems.append(
                        (
                            field,
                            f"{cls} in {where}: peak {demand:.3f} MW needs more than "
                            f"{MAX_COUNT} transformers of {spec.mva:g} MVA; enter a "
                            "larger rating",
                        )
                    )
                out[kind][cls] = ClassRow(k, True, demand)
            else:
                if demand > spec.count * spec.mva * SIZING_PF + TOL:
                    problems.append(
                        (
                            field,
                            _group_words(cls, where, demand, spec.count, spec.mva)
                            + "; raise the count or the rating",
                        )
                    )
                out[kind][cls] = ClassRow(spec.count, False, demand)
    if problems:
        raise DcLayoutError(
            "dc_load.layout: " + "; ".join(p for _, p in problems), problems[0][0]
        )
    return Resolved(n, basis, out["du"], out["core"])


# ── ledger ───────────────────────────────────────────────────────────────────

_BASIS_WORDS = {
    "entered": "as entered",
    "du_it_mw": "derived from the IT MW per DU",
    "compute group": (
        f"derived: one DU per {DU_SIZE_COMPUTE_COUNT} compute transformers' "
        "rating unless the compute count is entered"
    ),
}


def ledger_rows(
    layout: DcLayoutSpec, r: Resolved, it_mw: float
) -> list[tuple[str, str, str]]:
    """(item, value, SOURCES key) rows for the layout's assumed inputs."""
    sh = layout.shares

    def group(spec: DcClassSpec, row: ClassRow) -> str:
        how = "derived" if row.derived else "as entered"
        return (
            f"{row.count} × {spec.mva:g} MVA ({how}; class peak {row.demand_mw:.3f} MW), "
            f"LV {spec.lv_kv:g} kV, {spec.z_pct:g} % impedance"
        )

    rows = [
        (
            "deployment units",
            f"{r.du_count} units of {it_mw / r.du_count:.3f} MW IT at build-out "
            f"({_BASIS_WORDS[r.du_basis]})",
            "layout_units",
        ),
        *(
            (f"DU {cls} transformers", group(spec, r.du[cls]), "layout_class")
            for cls, spec in layout.classes.items()
        ),
        *(
            (f"core {cls} transformers", group(spec, r.core[cls]), "layout_class")
            for cls, spec in layout.core.classes.items()
        ),
        (
            "layout shares",
            f"core unit {sh.core_share:g} of non-IT; in each unit chillers "
            f"{sh.chiller_share:g}, mechanical {sh.mech_share:g}, support the "
            "remainder; offices on core support",
            "layout_shares",
        ),
        *_carried_rows(layout),
        (
            "unit feeders",
            f"one MV radial cable per unit, {layout.feeder.length_km:g} km",
            "layout_feeder",
        ),
    ]
    return rows


def _carried_rows(layout: DcLayoutSpec) -> list[tuple[str, str, str]]:
    """Where a unit without a chillers or mechanical class carries that share."""
    sh = layout.shares
    out = []
    for unit, classes in (("DU", layout.classes), ("core", layout.core.classes)):
        for cls, share in (
            ("chillers", sh.chiller_share),
            ("mechanical", sh.mech_share),
        ):
            if cls not in classes and share > 0:
                out.append(
                    (
                        f"{unit} has no {cls} class",
                        f"its {cls} share {share:g} is carried on {unit} support",
                        "layout_carried",
                    )
                )
    return out


#: The ledger notes of the layout rows (``dc_load_profile.SOURCES``).
SOURCES: dict[str, str] = {
    "layout_units": (
        "assumed or as entered; the campus as identical deployment units on MV "
        "radial feeders, sized on the build-out IT load; read by the campus "
        "electrical net only, never by the LP"
    ),
    "layout_class": (
        "assumed or as entered; one transformer group per load class (IEC 60076 "
        "data, IEC 60038 / ANSI C84.1 voltages); an unset count is the smallest "
        "whose rating × 0.95 covers the class peak"
    ),
    "layout_shares": "assumed; the non-IT split over units and load classes, no metered data",
    "layout_carried": "assumed; support carries the non-IT the unit's other classes do not",
    "layout_feeder": "assumed; generic MV cable length, no site data",
}


# ── the campus draft's input (DC 14 S2) ──────────────────────────────────────


def _whole(v, what: str) -> int:
    """A stored count: a whole number in [1, ``MAX_COUNT``], never a bool or a
    fraction truncated by ``int``."""
    if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= MAX_COUNT:
        raise ValueError(f"{what} must be a whole number in [1, {MAX_COUNT}], got {v}")
    return v


def draft_layout(block) -> dict | None:
    """The ``layout`` ``gridspine.producers.campus.draft_campus`` takes, from a
    project's ``dc_load`` marker block: the spec's ratings, feeder and shares,
    the counts resolved at create (``Resolved.block``), and each class's
    fraction of every lumped source from ``split`` itself, so the draft splits
    exactly as the ledger does. None when the block carries no layout."""
    if not isinstance(block, dict):
        return None
    raw = (block.get("spec") or {}).get("layout")
    resolved = block.get("layout")
    if raw is None:
        return None
    if not isinstance(resolved, dict):
        raise DcLayoutError(
            "dc_load.layout: the marker carries a layout spec but no resolved counts",
            "dc_load.layout",
        )
    try:
        layout = DcLayoutSpec.model_validate(raw)
        n_du = _whole(resolved["du_count"], "du_count")
        counts = {
            k: {c: _whole(resolved[k][c]["count"], f"{k}.{c}.count") for c in classes}
            for k, classes in (("du", layout.classes), ("core", layout.core.classes))
        }
    except (ValueError, KeyError, TypeError) as exc:
        raise DcLayoutError(
            f"dc_load.layout: the marker's layout cannot be read ({exc})",
            "dc_load.layout",
        ) from exc
    one = np.ones(1)
    fractions = split(layout, n_du, one, one, one)
    units: dict[str, dict] = {}
    for (unit, cls, src), frac in fractions.items():
        kind, classes = (
            ("core", layout.core.classes) if unit == "core" else ("du", layout.classes)
        )
        spec = classes[cls]
        row = units.setdefault(unit, {}).setdefault(
            cls,
            {
                "count": counts[kind][cls],
                "mva": spec.mva,
                "lv_kv": spec.lv_kv,
                "z_pct": spec.z_pct,
                "loads": {},
            },
        )
        row["loads"][src] = float(frac[0])
    return {"feeder_km": layout.feeder.length_km, "units": units}


# ── the report's layout table (DC 14 S3) ─────────────────────────────────────


def report(block) -> dict | None:
    """What the grid-readiness scorecard reports of a ``dc_load`` marker
    block's layout (its ``dc_layout`` key, GK A (54) 7), or None without one:
    every class group of a DU and of the core with its count, rating, LV kV,
    peak and loading (peak over ``count × mva × SIZING_PF``); the DUs in
    service per phase when there is more than one; the one-transformer-out
    sentence. A layout the marker cannot be read back for gives ``error``."""
    if not isinstance(block, dict) or (block.get("spec") or {}).get("layout") is None:
        return None
    try:
        layout = DcLayoutSpec.model_validate(block["spec"]["layout"])
        resolved = block["layout"]
        n = _whole(resolved["du_count"], "du_count")
        rows = []
        for kind, classes in (("du", layout.classes), ("core", layout.core.classes)):
            for cls, spec in classes.items():
                got = resolved[kind][cls]
                count = _whole(
                    got["count"], f"{kind}.{cls}.count"
                )  # ≥ 1: no zero division
                peak = float(got["demand_mw"])
                rows.append(
                    {
                        "unit": kind,
                        "class": cls,
                        "count": count,
                        "mva": spec.mva,
                        "lv_kv": spec.lv_kv,
                        "peak_mw": round(peak, 3),
                        "loading_pct": round(
                            100 * peak / (count * spec.mva * SIZING_PF), 1
                        ),
                        "count_source": got.get("count_source"),
                    }
                )
        phases = [
            (int(str(p["cod"])[:4]), float(p["it_mw"])) for p in block["spec"]["phases"]
        ]
    except (ValueError, KeyError, TypeError) as exc:
        return {"error": f"the marker's layout cannot be read ({exc})"}
    out = {
        "du_count": n,
        "du_count_source": resolved.get("du_count_source"),
        "rows": rows,
        "n1_words": (
            f"One DU transformer out of service loses at most 1/{n} of the IT load."
            if n > 1
            else "One DU transformer out of service can lose the whole IT load: "
            "the campus has one DU."
        ),
    }
    if len(phases) > 1:
        counts = in_service(n, [it for _, it in phases])
        out["in_service"] = [
            {"period": year, "it_mw": it, "du_count": k}
            for (year, it), k in zip(phases, counts)
        ]
    return out
