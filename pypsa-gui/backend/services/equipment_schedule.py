"""The campus electrical equipment schedule (DC review 09).

One table of every electrical asset of the last DC Grid study, each with its
rating, quantity, the criterion that set it, where the rating comes from and
its capex:

* ``computed``: chosen by the study (transformers and reactive compensation
  by ``size_campus``; switchgear and cables by ``rate_campus``);
* ``declared``: typed into the campus file (gensets, BESS, UPS, PV, wind,
  fuel cells);
* ``assumed``: a price the study does not know (a harmonic filter's);
* ``not sized``: an asset the study did not size (a harmonic filter design
  that is not evaluated, finds no passing set or did not run, DC review 08).
  Only a chosen filter set builds: an indicative set is one ``not sized`` row
  that says what is missing.

A declared rating below the chosen one is reported as ``declared_rating``
with ``flag = "declared_below_chosen"``; the campus file is never changed.
A transformer group or cable that may be part of one connection with another
(``cs.UNSTATED``) is listed without a rating or a price, ``flag =
"not_judged"`` and the reason in ``governing``.
Capex is the library price of the chosen rating times the quantity; a
rating the library does not price has capex None, never zero.

``build(run_dir, library_path)`` returns ``{"rows", "assumptions", "missing"}``;
``to_xlsx(schedule)`` the workbook bytes.
"""

from __future__ import annotations

import io
import json
import math
import re
from pathlib import Path

import pandas as pd

# Guarded like services/campus_electrical_service.py: a build without
# gridspine still loads the router, and ``for_project`` answers 503.
try:
    from gridspine.drivers import campus_study as cs
    from gridspine.producers.campus import LAYOUT_CLASS_TAG
    from gridspine.static import campus_bays
    from gridspine.schema.refusal import load_yaml
    from gridspine.static import harmonic_filter as hf
    from gridspine.static.campus_standing import stands
    from gridspine.templates.campus_assets import (
        library_entries,
        load_asset_library,
        value,
    )
except ImportError:  # pragma: no cover - build-shape branch
    cs = hf = campus_bays = library_entries = load_yaml = load_asset_library = value = (
        stands
    ) = LAYOUT_CLASS_TAG = None

COLUMNS = [
    "kind",
    "asset",
    "location",
    "rating",
    "unit",
    "quantity",
    "governing",
    "source",
    "declared_rating",
    "declared_unit",
    "flag",
    "library_id",
    "capex_eur",
]
#: Display order of the kinds, the schedule's groups.
KINDS = (
    "transformer",
    "reactive",
    "filter",
    "switchgear",
    "cable",
    "genset",
    "bess",
    "ups",
    "fuel_cell",
    "pv",
    "wind",
)
#: The quantity of every switchgear row (``gridspine.static.campus_bays``), with the capex it multiplies.
BAYS_ASSUMPTION = {
    "applies_to": "switchgear",
    "name": "bays",
    "value": "one per connection, more where its current is above the bay's rated current",
    "unit": "",
    "source": "assumed",
}
_UNIT_KINDS = ("genset", "bess", "ups", "fuel_cell", "pv", "wind")


def _num(x):
    try:
        f = float(x)
    except (TypeError, ValueError, OverflowError):
        return None
    return None if math.isnan(f) else f


NOT_EVALUATED = "not evaluated"
#: A run rated before the bays were counted by one rule.
NO_BAYS = "bays not counted: run the DC Grid study again"
BOARD_IS_ENOUGH = "The board's stated rating is enough"

# ── the one word map: the table, the switchgear sub-table and the .xlsx read these ──

#: Each kind in plain words.
KIND_LABELS = {
    "transformer": "Transformer",
    "reactive": "Reactive compensation",
    "filter": "Harmonic filter",
    "switchgear": "Switchgear",
    "cable": "Cable",
    "genset": "Genset",
    "bess": "Battery storage",
    "ups": "UPS",
    "fuel_cell": "Fuel cell",
    "pv": "Solar PV",
    "wind": "Wind",
}
#: The engine's quantity and criterion keys in plain words, longest key first.
CRITERION_LABELS = {
    "Ith over": "Thermal short-circuit current over",
    "Ik''": "Initial short-circuit current",
    "Ith": "Thermal short-circuit current",
    "Ib": "Breaking current",
    "ip": "Peak short-circuit current",
    "ampacity": "Current-carrying capacity",
    "voltage drop": "Voltage drop",
    "short-circuit withstand": "Short-circuit withstand",
}
#: The assumptions' names in plain words.
ASSUMPTION_LABELS = {
    "mu": "Breaking-current factor",
    "n": "Thermal heat factor",
    "tk_s": "Fault duration",
    "tkr_s": "Rated short-time duration",
    "derating": "Usable cable current",
    "vd_limit_pct": "Voltage drop limit",
    "pf": "Power factor",
    "t_clear_s": "Clearing time",
    "conductor": "Conductor",
    "k": "Conductor heat constant",
    "design_cases": "Design cases",
    "margin": "Design margin",
    "bays": "Switchgear bays",
    "bay_rated_current": "Rated current per switchgear bay",
    "bay_price": "Price per switchgear bay",
    "capacitor_overcurrent": "Highest continuous current of a capacitor bank or filter",
    "filter_price": "Harmonic filter price per Mvar",
    "cable_r_basis": "Cable resistance for voltage drop",
}


#: Shares shown in percent, as the study settings take them, with their unit.
PERCENT_ASSUMPTIONS = {"derating": "% of rated", "margin": "%"}


def _in_percent(a: dict) -> dict:
    """The value and unit of an assumption the study settings hold in percent."""
    unit, share = PERCENT_ASSUMPTIONS.get(a.get("name")), _num(a.get("value"))
    return (
        {}
        if unit is None or share is None
        else {"value": round(100 * share, 1), "unit": unit}
    )


#: The label of an assumption the word map does not know: never its engine name.
OTHER_ASSUMPTION = "Other study setting"


def _plain(text: str) -> str:
    """The engine's leading quantity key in plain words ("Ith 21.36 kA" ->
    "Thermal short-circuit current 21.36 kA")."""
    for key, words in CRITERION_LABELS.items():
        if text == key or text.startswith(key + " "):
            return words + text[len(key) :]
    return text


def _case(case) -> str:
    """A load-flow case in plain words: "intact" -> "all in service",
    "N-1:TR1" -> "TR1 out of service"."""
    case = _text(case)
    if case is None:
        return NOT_EVALUATED
    head, _, rest = case.partition(",")
    if head == "intact":
        head = "all in service"
    elif head.startswith("N-1:"):
        head = f"{head[4:]} out of service"
    return head + ("," + rest if rest else "")


_BEYOND = re.compile(
    r"^(?P<q>.+?) (?P<need>[0-9.]+) kA with the (?P<margin>[0-9]+)% margin, above the largest "
    r"(?P<what>rated short-time current|rated peak) (?P<limit>[0-9.]+) kA at (?P<kv>.+)$"
)


def flags_of(flag) -> list:
    """The flags of a row: the engine joins several with "; "."""
    return [f for f in (_text(flag) or "").split("; ") if f]


def _switchgear_text(governing, flag) -> str:
    text = _text(governing)
    if text is None:
        return NOT_EVALUATED
    m = _BEYOND.match(text) if "beyond_ladder" in flags_of(flag) else None
    if m is None:
        return _plain(text)
    largest = (
        "largest rating"
        if m["what"] == "rated short-time current"
        else "largest rated peak"
    )
    return (
        f"Above the largest standard rating: {_plain(m['q'])[0].lower()}{_plain(m['q'])[1:]} {m['need']} kA "
        f"with the {m['margin']} % margin, {largest} {m['limit']} kA at {m['kv']}"
    )


#: Kept with the run by the DC Grid study: the library the ratings were chosen
#: from, so every capex in the schedule is priced on that one basis.
RATINGS_LIBRARY_FILE = "campus_ratings_library.yaml"


def _fmt(x, spec: str, suffix: str = "") -> str:
    """``x`` formatted, or "not evaluated" for a missing or NaN figure."""
    f = _num(x)
    return NOT_EVALUATED if f is None else f"{f:{spec}}{suffix}"


def _text(x):
    """A name or id read as text ("1234" and "010" stay as written); None when empty."""
    return x if isinstance(x, str) and x != "" else None


def _read(path: Path, text: tuple, columns: tuple = ()) -> pd.DataFrame:
    """A ratings or sizing table with its id and name columns as text and
    every expected column present (a missing one reads NaN): a run that
    rated nothing writes fewer columns."""
    df = pd.read_csv(path, dtype={c: str for c in text})
    return df.reindex(
        columns=list(df.columns) + [c for c in (*text, *columns) if c not in df.columns]
    )


def _row(**kw) -> dict:
    return {c: kw.get(c) for c in COLUMNS}


def _worst(measure, **kw) -> dict:
    """A row with the measure its fold picks the worst member by (the required
    unit MVA of a transformer, the utilisation of a cable); ``build`` drops it."""
    return {**_row(**kw), "_worst": measure}


def _du_pattern() -> re.Pattern:
    """A deployment unit's transformer (``DU01_CMP1_T``) or feeder
    (``DU01_FDR``), from the draft's own class tags (DC 14 S2)."""
    tags = "|".join(re.escape(t) for t in LAYOUT_CLASS_TAG.values())
    return re.compile(rf"^DU(\d\d)_(?:({tags})(\d+)_T|FDR)$")


def _span(numbers: list[str]) -> str:
    """``DU01–DU08`` for a run of units, else each one."""
    ints = sorted(int(x) for x in numbers)
    if len(ints) > 1 and ints == list(range(ints[0], ints[-1] + 1)):
        return f"DU{ints[0]:02d}–DU{ints[-1]:02d}"
    return ", ".join(f"DU{i:02d}" for i in ints)


def _folded(members: list[tuple[dict, str, str | None]], cls: str | None) -> dict:
    """One row for identical DU rows (DC 14 S3, GK A (54) 4): the governing
    criterion of the worst member, every member's flags (each once, in name
    order, joined as the engine joins them), quantity and capex summed (unknown when any member's is), the member names in
    ``members`` (outside ``COLUMNS``)."""
    members = sorted(members, key=lambda m: m[0]["asset"])
    rows = [m[0] for m in members]
    dus = sorted({m[1] for m in members})
    ks = sorted({m[2] for m in members if m[2] is not None})
    if cls is None:
        what = "feeders"
    elif len(rows) == len(dus) * len(ks):
        what = f"{cls} transformers · {len(ks)} per unit"  # UX (49): Qty has the total
    else:
        what = f"{cls} transformers · {len(rows)} in all"
    worst = max(rows, key=lambda r: -math.inf if r["_worst"] is None else r["_worst"])

    def total(key):
        vals = [r[key] for r in rows]
        return None if any(v is None for v in vals) else sum(vals)

    return {
        **rows[0],
        "asset": f"{_span(dus)} {what}",
        "location": f"Each unit: {rows[0]['location'].replace(' / ', ' · ')}"
        if rows[0]["location"]
        else None,
        "quantity": total("quantity"),
        "capex_eur": total("capex_eur"),
        "governing": worst["governing"],
        "flag": "; ".join(dict.fromkeys(f for r in rows for f in flags_of(r["flag"])))
        or None,
        "_worst": worst["_worst"],
        "members": [r["asset"] for r in rows],
    }


def _fold(rows: list) -> list:
    """The deployment units' identical transformer and feeder rows as one row
    each: same kind, class, rating, unit, per-unit quantity, source, declared
    rating, library entry and whether it was measured. A member that differs stays its own row, never averaged;
    every other row is untouched, in place."""
    cls_of = {t: c for c, t in LAYOUT_CLASS_TAG.items()}
    pattern = _du_pattern()
    out: list = []
    groups: dict[tuple, list] = {}
    for r in rows:
        m = (
            pattern.match(r["asset"] or "")
            if r["kind"] in ("transformer", "cable")
            else None
        )
        if m is None:
            out.append(r)
            continue
        du, tag, k = m.groups()
        key = (
            r["kind"],
            tag,
            r["rating"],
            r["unit"],
            r["quantity"],
            r["source"],
            r["declared_rating"],
            r["declared_unit"],
            r["library_id"],
            # A member with no measure is not evaluated: it never folds into
            # measured members, whose governing criterion would speak for it.
            r["_worst"] is None,
        )
        if key not in groups:
            groups[key] = []
            out.append(key)
        groups[key].append((r, du, k))
    return [
        item
        if isinstance(item, dict)
        else groups[item][0][0]
        if len(groups[item]) == 1
        else _folded(groups[item], cls_of.get(item[1]))
        for item in out
    ]


def _tagged(field):
    return _num(value(field)) if isinstance(field, dict) else _num(field)


def _transformers(run: Path, spec: dict, lib: dict) -> list:
    sizing = _read(
        run / cs.SIZING_TRAFO_CSV,
        ("group",),
        (
            "n_minus_1",
            "max_s_n1_mva",
            "max_s_intact_mva",
            "margin",
            "required_unit_mva",
            "worst_period",
            "worst_hour",
            "recommended_unit_mva",
            "unconverged_hours",
            "units",
            "unit_rating_mva",
        ),
    )
    trafos = spec.get("transformers") or {}
    rows = []
    for r in sizing.itertuples(index=False):
        # a group is its transformers' names joined by "+" (campus_flow.trafo_groups)
        members = [trafos[n] for n in str(r.group).split("+") if n in trafos]
        t = members[0] if members else {}
        hv, lv = _tagged(t.get("vn_hv_kv")), _tagged(t.get("vn_lv_kv"))
        n1 = (
            _num(r.n_minus_1) is not None
            and bool(r.n_minus_1)
            and _num(r.max_s_n1_mva) is not None
            and r.max_s_n1_mva >= r.max_s_intact_mva
        )
        flow = (
            f"Loading with one transformer out {_fmt(r.max_s_n1_mva, '.1f', ' MVA')}"
            if n1
            else f"Loading, all in service {_fmt(r.max_s_intact_mva, '.1f', ' MVA')}"
        )
        governing = (
            f"{flow} + {_fmt(r.margin, '.0%')} margin = {_fmt(r.required_unit_mva, '.1f', ' MVA')} per unit, "
            f"period {_fmt(r.worst_period, '.0f')} hour {_fmt(r.worst_hour, '.0f')}"
        )
        unsolved = _num(r.unconverged_hours)
        if unsolved:
            left_out = (
                "1 hour without a load-flow solution is"
                if unsolved == 1
                else (f"{unsolved:.0f} hours without a load-flow solution are")
            )
            governing += f". Not confirmed: {left_out} left out."
        rated, units = _num(r.recommended_unit_mva), _num(r.units)
        units = int(units) if units is not None else None
        hit = [
            e
            for e in lib.get("transformers", [])
            if hv is not None
            and lv is not None
            and rated is not None
            and math.isclose(value(e["hv_kv"]), hv)
            and math.isclose(value(e["lv_kv"]), lv)
            and math.isclose(value(e["s_mva"]), rated)
        ]
        declared = _num(r.unit_rating_mva)
        rows.append(
            _worst(
                _num(r.required_unit_mva),
                kind="transformer",
                asset=_text(r.group),
                location=f"{t.get('hv_bus', '?')} / {t.get('lv_bus', '?')}"
                if t
                else None,
                rating=rated,
                unit="MVA",
                quantity=units,
                governing=governing,
                source="computed",
                declared_rating=declared,
                declared_unit="MVA" if declared is not None else None,
                flag="declared_below_chosen"
                if declared is not None
                and rated is not None
                and declared < rated - 1e-9
                else None,
                library_id=str(hit[0]["id"]) if hit else None,
                capex_eur=units * float(value(hit[0]["capex_eur"]))
                if hit and units is not None
                else None,
            )
        )
    return rows


def _reactive(run: Path) -> list:
    comp = _read(
        run / cs.SIZING_COMP_CSV,
        ("direction",),
        ("recommended_mvar", "required_mvar", "margin", "worst_period", "worst_hour"),
    )
    rows = []
    for r in comp.itertuples(index=False):
        q = _num(r.recommended_mvar)
        when = (
            f", period {int(r.worst_period)} hour {_fmt(r.worst_hour, '.0f')}"
            if _num(r.worst_period) is not None
            else ""
        )
        lost = _text(
            getattr(r, "no_solution", None)
        )  # "the load flow found no solution in 1 of 4 hours"
        rows.append(
            _row(
                kind="reactive",
                asset=f"{r.direction} compensation",
                location="PCC",
                rating=q,
                unit="Mvar",
                quantity=None if q is None else 1 if q > 0 else 0,
                governing=(
                    f"PCC reactive band: {NOT_EVALUATED}{f'; {lost}' if lost else ''}"
                    if q is None
                    else f"PCC reactive band: {_fmt(r.required_mvar, '.1f', ' Mvar')} + {_fmt(r.margin, '.0%')} margin"
                    f"{when}{f'; {lost}, so the size is not checked there' if lost else ''}"
                    if q > 0
                    else f"none needed in the hours with a solution; {lost}"
                    if lost
                    else "none needed: the PCC stays in its band"
                ),
                source="computed",
            )
        )
    return rows


def _out_of_service(run: Path) -> set:
    """The units of the campus file with ``status`` 0 in every hour of the
    run's hourly table: not built by the solve, switched off, or outside
    their years. The table does not say which."""
    path = run / cs.HOURLY_CSV
    if not path.is_file():
        return set()
    status = pd.read_csv(path, usecols=["unit_id", "status"], dtype={"unit_id": str})
    in_service = status.groupby("unit_id")["status"].max()
    return set(in_service.index[in_service == 0])


def _bus_kv(spec: dict) -> dict:
    """Each bus's voltage from the campus file, keyed by ``str(bus)``.

    A YAML integer bus key reads as the same bus as its string; the PCC's
    voltage is in ``pcc.vn_kv``, not in ``buses``. A bus listed twice with
    two voltages (the campus ingest refuses that file) gets none: neither
    is shown as the bus's voltage.
    """
    kv = {
        str(b): (bs or {}).get("vn_kv") for b, bs in (spec.get("buses") or {}).items()
    }
    pcc = spec.get("pcc") or {}
    if pcc.get("bus") is not None:
        b, v = str(pcc["bus"]), pcc.get("vn_kv")
        kv[b] = v if b not in kv or _num(kv[b]) == _num(v) else None
    return kv


def _no_fault_level(periods: str) -> str:
    """A sentence naming the periods with no fault level ("2040" or "2040, 2050")."""
    word = "Periods" if "," in periods else "Period"
    return f"{word} {periods} had no fault level."


def _operator_pays(run: Path) -> bool:
    """The study leaves the grid-side bay at the PCC to the grid operator."""
    path = run / cs.INVEST_SCOPE_JSON
    return (
        path.is_file()
        and json.loads(path.read_text()).get("pcc_switchgear") == "grid_operator"
    )


def _compensation_bus(spec: dict) -> str:
    """Where the study puts compensation, as ``gridspine.static.campus_reactive.compensation_bus`` does on the net:
    the low-voltage side of the first transformer at the PCC, else the PCC."""
    pcc = str(spec["pcc"]["bus"])
    trafos = (spec.get("transformers") or {}).values()
    return next((str(t["lv_bus"]) for t in trafos if str(t["hv_bus"]) == pcc), pcc)


def _bay_ratings(rows: list, lib: dict) -> list:
    """The rated current of the bays the schedule counts, one per voltage, and their prices, one per entry, each
    with its source."""
    boards = [r for r in rows if r["kind"] == "switchgear"]
    used = {r.get(k) for r in boards for k in ("library_id", "_added_id")}
    rated = {
        value(e["vn_kv"]): e["i_rated_ka"]
        for e in lib["switchgear"]
        if e["id"] in used and "i_rated_ka" in e
    }
    return [
        {
            "applies_to": "switchgear",
            "name": "bay_rated_current",
            "value": f"{value(i_ka) * 1e3:g}",
            "unit": f"A at {kv:g} kV",
            "source": i_ka["source"],
        }
        for kv, i_ka in sorted(rated.items(), reverse=True)
    ] + [
        {
            "applies_to": "switchgear",
            "name": "bay_price",
            "value": f"{value(e['capex_eur']):.10g}",
            "unit": f"{lib['currency']} at {value(e['vn_kv']):g} kV, {value(e['ik_rated_ka']):g} kA",
            "source": e["capex_eur"]["source"],
        }
        for e in sorted(
            (e for e in lib["switchgear"] if e["id"] in used),
            key=lambda e: (-value(e["vn_kv"]), value(e["ik_rated_ka"])),
        )
    ]


def _bank_bays(row: dict, kv: float | None, entry: dict) -> int:
    """The bays of one filter or compensation row of the schedule, by the current it can carry for good."""
    if kv is None:
        return 1
    if row["kind"] == "filter" or row["asset"] == "capacitive compensation":
        i_ka = campus_bays.bank_current(row["rating"], kv, row.get("_i_ka") or 0.0)
    else:  # a reactor or a converter takes no more than its rating
        i_ka = row["rating"] / (math.sqrt(3) * kv)
    return campus_bays.bays_for(i_ka, entry)


def _capacitor_assumption(spec: dict, rows: list) -> list:
    banks = any(
        x.get("kind") == "capacitor_bank" for x in spec.get("compensation") or []
    )
    if not banks and not any(
        r["kind"] in ("filter", "reactive") and r["quantity"] for r in rows
    ):
        return []
    return [
        {
            "applies_to": "switchgear",
            "name": "capacitor_overcurrent",
            "value": campus_bays.CAPACITOR_OVERCURRENT,
            "unit": "times its rated current (1.3 for overload, 1.1 for capacitance)",
            "source": "assumed",
        }
    ]


def _switchgear(run: Path, spec: dict, lib: dict, filters=(), reactive=()) -> list:
    """One row per bus. ``filters`` and ``reactive`` are the schedule's own filter and compensation rows: each
    branch and bank it lists is one more feeder at its bus."""
    sg = _read(
        run / cs.SWITCHGEAR_RATING_CSV,
        (
            "bus",
            "chosen_id",
            "governing",
            "flag",
            "skipped_periods",
            "on_assumed",
            "bays_note",
            "added_id",
        ),
        (
            "vn_kv",
            "chosen_ka",
            "chosen_ip_ka",
            "capex_eur",
            "tk_s",
            "tkr_s",
            "declared_ka",
            "bays",
            "grid_side_bays",
            "added_bays",
        ),
    )
    operator = _operator_pays(run)
    bus_kv = _bus_kv(spec)
    bank_bus = _compensation_bus(spec) if reactive else None
    by_id = {e["id"]: e for e in lib["switchgear"]}
    rows = []
    for r in sg.itertuples(index=False):
        n, grid_side = _num(r.bays), _num(r.grid_side_bays) or 0
        to_buy = _num(
            r.added_bays
        )  # None: the whole board, or a run from before the count
        rated = _num(r.chosen_ka)
        # the pass rests on an assumed highest fault level (E6-24)
        assumed = _text(r.on_assumed)
        flags = flags_of(r.flag) + (["fault_level_assumed"] if assumed else [])
        said = [_text(r.bays_note)]
        if n is None:  # rated before the one bay rule
            said = [NO_BAYS]
        elif operator and grid_side:
            n -= grid_side
            said.append("The grid operator pays the bay of the grid connection")
        kv = _num(r.vn_kv)
        if kv is None:  # a bus voltage is an input: take it from the campus file
            kv = _num(bus_kv.get(str(r.bus)))
        entry = by_id.get(_text(r.chosen_id), {})
        checked = "i_rated_ka" in entry and kv is not None
        branches = sum(
            _bank_bays(f, kv, entry)
            for f in filters
            if f["rating"] is not None and f["location"] == r.bus
        )
        banks = sum(
            _bank_bays(x, kv, entry)
            for x in reactive
            if r.bus == bank_bus and x["quantity"]
        )
        for more, what in ((branches, "harmonic filter"), (banks, "compensation")):
            if n is not None and more:
                n += more
                to_buy = None if to_buy is None else to_buy + more
                said.append(
                    f"{more} of the bays {'is' if more == 1 else 'are'} for the {what} in this schedule"
                    + (
                        ", bay current not checked"
                        if rated is not None and not checked
                        else ""
                    )
                )
        n = None if n is None else int(n)
        buy = n if n is None or to_buy is None else int(to_buy)
        if None not in (n, to_buy):
            marked = stands(spec, str(r.bus))
            said.append(
                f"{'The board exists already' if marked else BOARD_IS_ENOUGH}, "
                f"so only the bays the design adds are priced: {buy} of {n}"
            )
            if not marked:
                said.append("The campus file does not say whether the board exists")
        capex = _num(r.capex_eur) if rated is not None else None
        added = by_id.get(_text(r.added_id)) if buy and to_buy is not None else None
        if added is not None:
            capex = value(added["capex_eur"])
            if added["id"] != _text(r.chosen_id):
                said.append(
                    f"The added bays are of the {value(added['ik_rated_ka']):g} kA type, at least as strong as the board"
                )
        elif buy and to_buy is not None and _num(r.declared_ka) is not None:
            capex = None
            said.append(
                "The added bays have no price: the library has no bay as strong as the board"
            )
        skipped = _text(r.skipped_periods) and _text(r.flag) != "not_evaluated"
        if kv is not None and not library_entries(lib, "switchgear", vn_kv=kv):
            said.append(
                f"Bays not priced at {kv:g} kV: the library has no switchgear there"
            )
        row = _row(
            kind="switchgear",
            asset=f"{r.bus} switchgear",
            location=f"{r.bus} ({kv:g} kV)" if kv is not None else str(r.bus),
            rating=rated,
            unit="kA",
            quantity=n,
            governing=" ".join(
                s
                for s in (
                    (
                        f"{_plain(r.governing)}."
                        if rated is not None
                        else _switchgear_text(r.governing, _text(r.flag))
                        + ("." if skipped or any(said) else "")
                    ),
                    _no_fault_level(_text(r.skipped_periods)) if skipped else "",
                    (
                        f"Fault duration {_fmt(r.tk_s, 'g', ' s')} · "
                        f"rated duration {_fmt(r.tkr_s, 'g', ' s')}."
                    )
                    if rated is not None
                    else "",
                    assumed or "",
                    *(f"{s[0].upper()}{s[1:]}." for s in said if s),
                )
                if s
            ),
            source="computed",
            declared_rating=_num(r.declared_ka),
            declared_unit="kA" if _num(r.declared_ka) is not None else None,
            flag="; ".join(flags) or None,
            library_id=_text(r.chosen_id) if rated is not None else None,
            capex_eur=buy * capex if None not in (buy, capex) else None,
        )
        row["rated_peak_ka"] = (
            _num(r.chosen_ip_ka) if rated is not None else None
        )  # JSON only
        row["_added_id"] = added["id"] if added is not None else None
        rows.append(row)
    return rows


def _assumptions(run: Path) -> list:
    path = run / cs.RATING_ASSUMPTIONS_JSON
    return json.loads(path.read_text()) if path.is_file() else []


def _cables(run: Path) -> list:
    cb = _read(
        run / cs.CABLE_RATING_CSV,
        (
            "cable",
            "from_bus",
            "to_bus",
            "chosen_id",
            "governing",
            "design_case",
            "conductor",
            "flag",
        ),
        (
            "length_km",
            "declared_runs",
            "declared_i_ka",
            "design_i_ka",
            "ith_ka",
            "runs",
            "section_mm2",
            "capex_eur",
            "utilisation",
            "vd_pct",
            "s_min_mm2",
        ),
    )
    vd_limit = next(
        (a.get("value") for a in _assumptions(run) if a.get("name") == "vd_limit_pct"),
        None,
    )
    rows = []
    for r in cb.itertuples(index=False):
        chosen = _text(r.chosen_id) is not None and _num(r.section_mm2) is not None
        if chosen:
            design = _num(r.design_i_ka)
            then = f"Design {_fmt(design * 1e3 if design is not None else None, '.0f', ' A')} with {_case(r.design_case)}"
            if r.governing == "voltage drop":
                limit = (
                    f"of the {_fmt(vd_limit, 'g', ' %')} limit"
                    if _num(vd_limit) is not None
                    else f"{_fmt(r.utilisation, '.0%')} of the limit"
                )
                gov = f"Voltage drop {_fmt(r.vd_pct, '.2f', ' %')} {limit}. {then}."
            elif r.governing == "short-circuit withstand":
                gov = (
                    f"Short-circuit withstand: thermal current {_fmt(r.ith_ka, '.1f', ' kA')} needs "
                    f"{_fmt(r.s_min_mm2, '.0f', ' mm²')}. {then}."
                )
            else:
                gov = f"{_plain(str(r.governing))}, {_fmt(r.utilisation, '.0%')} used. {then}."
        else:
            gov = _text(r.governing) or NOT_EVALUATED
        runs = _num(r.runs) if chosen else _num(r.declared_runs)
        declared = _num(r.declared_i_ka)
        rows.append(
            _worst(
                _num(r.utilisation) if chosen else None,
                kind="cable",
                asset=_text(r.cable),
                location=f"{r.from_bus} - {r.to_bus}, {_fmt(r.length_km, 'g', ' km')}",
                rating=_num(r.section_mm2) if chosen else None,
                unit=f"mm² {r.conductor}" if _text(r.conductor) else "mm²",
                quantity=int(runs) if runs is not None else None,
                governing=gov,
                source="computed",
                declared_rating=declared * 1e3 if declared is not None else None,
                declared_unit="A" if declared is not None else None,
                flag=_text(r.flag),
                library_id=_text(r.chosen_id) if chosen else None,
                capex_eur=_num(r.capex_eur) if chosen else None,
            )
        )
    return rows


def _units(spec: dict, out_of_service=frozenset()) -> list:
    rows = []
    for name, u in (spec.get("units") or {}).items():
        kind = u.get("kind")
        if kind not in _UNIT_KINDS:
            continue
        s, p = _tagged(u.get("s_mva")), _tagged(u.get("p_mw"))
        e = _tagged(u.get("e_mwh"))
        rating, unit = (s, "MVA") if s is not None else (p, "MW")
        gov = "declared in the campus file" + (f" · {e:g} MWh" if e is not None else "")
        if str(name) in out_of_service:
            gov += " · not in service in this study"
        rows.append(
            _row(
                kind=kind,
                asset=str(name),
                location=str(u.get("bus")),
                rating=rating,
                unit=unit,
                quantity=0 if str(name) in out_of_service else 1,
                governing=gov,
                source="declared",
            )
        )
    return rows


#: The pinned defaults-pack version and row a chosen filter is priced from (DC review 08, W2).
FILTER_PACK_VERSION = "2026-12-18"
FILTER_PRICE_KEY = "harmonic_filter.investment.overnight"
#: A run from before the filter design was a stage, or whose design could not run.
FILTER_NOT_RUN = (
    "not sized: this study has no filter design; run the DC Grid study again"
)


def _filter_price() -> tuple[float, int | None]:
    """The pinned pack's filter price per Mvar and its money year."""
    from services.library.defaults_pack.loader import load_defaults_pack

    row = load_defaults_pack(FILTER_PACK_VERSION).value(FILTER_PRICE_KEY)
    return float(row.value), row.money_year


def _filter_governing(row: dict, b: dict) -> str:
    """A chosen branch's criterion: the screen's trigger and its tuning; a C-type's C2 with ``C2_SPEC``."""
    text = f"{row['trigger']}: tuned to h {_fmt(b['h_n'], '.2f')}, Q {_fmt(b['quality'], 'g')}"
    if _num(b.get("c2_q_rated_mvar")) is not None:
        text += (
            f"; C2 {_fmt(b['c2_v_rated_kv'], '.2f', ' kV')}, "
            f"{_fmt(b['c2_q_rated_mvar'], '.3f', ' Mvar')}: {hf.C2_SPEC}"
        )
    if row.get("spectrum") == hf.DEMO_SPECTRUM:
        text += f"; {hf.DEMO_SPECTRUM}"
    if hf.NO_BACKGROUND in str(row.get("note") or ""):
        text += f". {hf.NO_BACKGROUND}"
    return text


def _no_filter(source: str, governing: str) -> list:
    return [
        _row(
            kind="filter",
            asset="harmonic filters",
            quantity=0,
            source=source,
            governing=governing,
        )
    ]


def _branch_current(b: dict) -> float | None:
    """A filter branch's total current with its harmonics, kA: the design's ratio on the rated current."""
    ratio, q, kv = (
        _num(b.get(k)) for k in ("i_rms_ratio", "q_rated_mvar", "v_rated_kv")
    )
    return None if None in (ratio, q, kv) else ratio * q / (math.sqrt(3) * kv)


def _filters(run: Path) -> tuple[list, list]:
    """The harmonic filter rows and their assumptions (DC review 08), from the design as the results read
    it (``_harmonic_filter_results``). Only a chosen set builds (W1): one row per branch, priced per
    fundamental Mvar from the pinned pack row (assumed). "No filter needed" reads as none needed; a design
    that is not evaluated, finds no passing set, could not run or does not read is one row with no rating
    or capex; an indicative best (IEEE 519 unknown) emits no row, its notes are in the results, but one with
    harmonic sources without inputs (E6-03) or a limit not judged (E6-02) is a row that names them."""
    from services import campus_electrical_service as ce

    design = ce._harmonic_filter_results(run)
    if design is None:
        return _no_filter("not sized", FILTER_NOT_RUN), []
    state = design["state"]
    if state == "error":
        if (
            design["error"] == ce.FILTER_UNREADABLE
        ):  # a design that does not read is refused by name (H4)
            return _no_filter("not sized", f"not sized: {ce.FILTER_UNREADABLE}"), []
        return _no_filter(
            "not sized",
            f"not sized: the filter design could not run ({design['error']})",
        ), []
    if state == "indicative":
        open_reason = ce.filter_open_reason(design)
        return (
            _no_filter(
                "not sized",
                f"not sized{'. ' if open_reason[0].isupper() else ': '}{open_reason}",
            )
            if open_reason
            else []
        ), []
    if state != "chosen":
        note = design["rows"][0]["note"] if design["rows"] else ""
        if state == "no filter needed":
            return _no_filter("computed", f"none needed: {note}"), []
        governing = (
            note
            if state == "not evaluated"
            else "not sized: no candidate passes at every fault level"
        )
        return _no_filter("not sized", governing), []
    row = next(r for r in design["rows"] if r["verdict"] == "chosen")
    price, money_year = _filter_price()
    out = []
    for b in design["branches"]:
        if b["candidate"] != row["candidate"]:
            continue
        q = _num(b["q_mvar"])
        out.append(
            _row(
                kind="filter",
                asset=f"{b['kind']} filter, h {_fmt(b['target_order'], 'g')}",
                location=str(row["bus"]),
                rating=q,
                unit="Mvar",
                quantity=1,
                governing=_filter_governing(row, b),
                source="computed",
                library_id=f"{FILTER_PRICE_KEY}@{FILTER_PACK_VERSION}",
                capex_eur=None if q is None else q * price,
            )
        )
        out[-1]["_i_ka"] = _branch_current(b)
    assumption = {
        "applies_to": "filter",
        "name": "filter_price",
        "value": price,
        "unit": "EUR/Mvar",
        "source": "assumed",
        "money_year": money_year,
        "pack": FILTER_PACK_VERSION,
    }
    return out, [assumption]


def _say_links(r: dict, before: str, note: str, unstated: dict) -> None:
    """``governing`` with ``note`` and the reason, and ``links_note`` without it."""
    r["governing"] = f"{before}{note}{cs.unstated_reason(unstated)}"
    r["links_note"] = before + (
        "Not judged: two links may be one connection."
        if note == cs.UNJUDGED_NOTE
        else f"{note.rstrip(': ')}."
    )


def _not_judged(run: Path, spec: dict, rows: list) -> list:
    """``rows`` with no rating or price on a transformer group or cable that
    may be part of one connection, as the run recorded it (``cs.UNSTATED``;
    a run from before it was recorded reads out of date). Compensation of
    0 Mvar is not judged either: "none needed" rests on the flow over the
    two; a size above 0 stays, with the reason. So does the switchgear at the
    ends of the pair, whose bays count both links (``bays_as_drawn``). Each
    such row has ``links_note``, its ``governing`` without the reason, which
    the app shows once below the table; the Excel file keeps ``governing``."""
    path = run / cs.CAMPUS_MANIFEST
    unstated = json.loads(path.read_text()).get(cs.UNSTATED) if path.is_file() else None
    ends = {f"{b} switchgear" for b in cs.split_buses(spec, unstated or {})}
    for r in rows if unstated else ():
        if r["asset"] in ends and r["kind"] == "switchgear" and r["rating"] is not None:
            r["bays_as_drawn"] = True  # JSON only
            _say_links(
                r,
                f"{r['governing']} ",
                cs.SPLIT_BAYS_NOTE,
                unstated,
            )
        # a group is its transformers' names joined by "+"
        pair = {x: unstated[x] for x in str(r["asset"]).split("+") if x in unstated}
        if r["kind"] == "reactive" and r["rating"] is not None:
            if r["rating"] > 0:
                _say_links(r, f"{r['governing']}. ", cs.SPLIT_SIZE_NOTE, unstated)
            else:
                r.update(
                    rating=None,
                    quantity=None,
                    source="not sized",
                    flag="not_judged",
                )
                _say_links(r, "", cs.UNJUDGED_NOTE, unstated)
        if r["kind"] in ("transformer", "cable") and pair:
            r.update(
                rating=None,
                quantity=None,
                library_id=None,
                capex_eur=None,
                source="not sized",
                flag="not_judged",
            )
            _say_links(r, "", cs.UNJUDGED_NOTE, pair)
        if r["kind"] == "filter" and str(r["governing"]).startswith(cs.UNJUDGED_NOTE):
            r.update(quantity=None, flag="not_judged")
            _say_links(r, "", cs.UNJUDGED_NOTE, unstated)
        if "links_note" in r:
            r["links_reason"] = cs.unstated_reason(unstated)
    return rows


def build(run_dir, library_path=None, *, expand: bool = False) -> dict:
    """The schedule of the study in ``run_dir`` (module docstring). A run
    from before ratings existed has no switchgear or cable rows; its
    ``missing`` names what to re-run. A run drafted from a DC 14 layout (its
    ``dc_layout.LAYOUT_USED_FILE``) folds the deployment units' identical
    rows (``_fold``) unless ``expand``; any other run is never folded."""
    from services.dc_layout import LAYOUT_USED_FILE

    run = Path(run_dir)
    spec = load_yaml((run / cs.CAMPUS_YAML).read_bytes())
    cs.refuse_switches(spec, __name__)
    spec = spec["campus"]
    kept = run / RATINGS_LIBRARY_FILE
    lib = load_asset_library(kept if kept.is_file() else library_path)
    filters, filter_assumptions = _filters(run)
    reactive = _reactive(run)
    rows = _transformers(run, spec, lib) + reactive + filters
    missing = []
    out_of_service = _out_of_service(run)
    if (run / cs.SWITCHGEAR_RATING_CSV).is_file() and (
        run / cs.CABLE_RATING_CSV
    ).is_file():
        rows += _switchgear(run, spec, lib, filters, reactive) + _cables(run)
    else:
        missing.append("switchgear and cable ratings: run the DC Grid study again")
    rows = _not_judged(run, spec, rows) + _units(spec, out_of_service)
    if not expand and (run / LAYOUT_USED_FILE).is_file():
        rows = _fold(rows)
    for r in rows:
        r.pop("_worst", None)
        r.pop("_i_ka", None)
    rows.sort(key=lambda r: KINDS.index(r["kind"]))
    assumptions = _assumptions(run)
    if assumptions:
        assumptions += [
            BAYS_ASSUMPTION,
            *_bay_ratings(rows, lib),
            *_capacitor_assumption(spec, rows),
        ]
    assumptions += filter_assumptions
    assumptions = [
        {
            **a,
            "label": ASSUMPTION_LABELS.get(a.get("name"), OTHER_ASSUMPTION),
            **(
                {"unit": a["unit"].replace("mm2", "mm²")}
                if isinstance(a.get("unit"), str)
                else {}
            ),
            **_in_percent(a),
        }
        for a in assumptions
    ]
    for r in rows:
        r.pop("_added_id", None)
        r["kind_label"] = KIND_LABELS[r["kind"]]
    return {
        "rows": rows,
        "assumptions": assumptions,
        "missing": missing,
        "stale": False,
    }


_HEAD = {
    "kind": "Kind",
    "asset": "Asset",
    "location": "Location",
    "rating": "Rating",
    "unit": "Unit",
    "quantity": "Qty",
    "governing": "Governing criterion",
    "source": "Source",
    "declared_rating": "Declared rating",
    "declared_unit": "Declared unit",
    "flag": "Flag",
    "library_id": "Library id",
    "capex_eur": "Capex (EUR)",
}


def to_xlsx(schedule: dict) -> bytes:
    """Two sheets: ``Schedule`` (the rows, in order) and ``Assumptions``. The
    rows are the schedule's own, so a DC 14 layout run's are folded; each
    folded asset names its unit span. A schedule of a run that is out of date
    says so on a first sheet."""
    from services import out_of_date

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        if schedule.get("stale"):
            words = out_of_date.words(out_of_date.DC_GRID_STUDY)
            pd.DataFrame([words]).to_excel(
                xw, sheet_name="Out of date", index=False, header=False
            )
        pd.DataFrame(schedule["rows"], columns=COLUMNS).assign(
            kind=[KIND_LABELS.get(r["kind"], r["kind"]) for r in schedule["rows"]]
        ).rename(columns=_HEAD).to_excel(xw, sheet_name="Schedule", index=False)
        pd.DataFrame(
            schedule["assumptions"],
            columns=["applies_to", "label", "value", "unit", "source"],
        ).to_excel(xw, sheet_name="Assumptions", index=False)
    return buf.getvalue()


def for_project(project) -> dict:
    """The schedule of the project's published DC Grid study; empty rows and
    ``missing`` saying so when no study has run."""
    from services import campus_electrical_service as ce

    ce.require_engine()
    ce.refuse_closed(project)
    d = ce.campus_dir(project)
    run = d / "run"
    if not (run / cs.SIZING_TRAFO_CSV).is_file():
        return {
            "rows": [],
            "assumptions": [],
            "missing": ["no DC Grid study has run: run it in Campus electrical"],
            "stale": False,
        }
    # The filter record the rows are read with (GK A (60) H3): a run published between the rows and the
    # freshness below then reads unknown, so stale, never fresh.
    filter_record = ce.harmonic_filter_record_sha256(run)
    out = build(run, ce.effective_library(d))
    kept = run / RATINGS_LIBRARY_FILE
    library_changed = (
        kept.is_file() and kept.read_bytes() != ce.effective_library(d).read_bytes()
    )
    # The study's inputs (campus file, network) or the library a run now would
    # use differ from the ones this schedule was made from: run it again.
    # A priced filter whose design does not read fresh now (DC review 08): run it again.
    filter_priced = any(
        r["kind"] == "filter" and r["capex_eur"] is not None for r in out["rows"]
    )
    filter_stale = (
        filter_priced
        and ce.harmonic_filter_freshness(project, run, filter_record)["freshness"]
        != "fresh"
    )
    out["stale"] = bool(ce._stale(project, d) or library_changed or filter_stale)
    return out
