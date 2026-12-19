"""
PowerFactory DGS writer — the network, the plant and its harmonic sources
for the power-quality (TRGC 13/14) and small-signal (TRGC 18) studies that
run in PowerFactory.

Format: ASCII ``.dgs`` (DGS 5.x): one ``$$Class;ID(a:40);attr(type);...``
header per element class, then ``;``-separated rows. Every object carries a
numeric ``ID`` unique in the file; ``(p)`` attributes point at another ID.
Connections are cubicles (``StaCubic``: ``fold_id`` the terminal,
``obj_id`` the element, ``obj_bus`` its side, 0 or 1), as PowerFactory
stores them.

What is written, from the pandapower net:

- ``ElmTerm`` per bus (``uknom`` kV); ``ElmXnet`` per external grid with
  BOTH short-circuit cases (``snss``/``snssmin`` MVA, ``rntxn``/``rntxnmin``
  R/X), so the harmonic and strength studies can run at S_k min and max;
- ``TypLne`` + ``ElmLne`` per line or cable (Ohm/km, uS/km for both B and G, km, parallel
  count; ``inAir`` 0 for a cable when the net marks it ``type == "cs"``);
- ``TypTr2`` + ``ElmTr2`` per 2-winding transformer (rating, voltages,
  ``uktr``/``pcutr``, no-load losses, tap step, neutral, limits, side and
  the position in service);
- ``ElmLod`` per load, ``ElmGenstat`` per static generator (converters,
  STATCOMs), ``TypSym`` + ``ElmSym`` per synchronous machine, ``ElmShnt``
  per shunt (capacitor bank, reactor or filter by the sign of Q);
- ``TypHmccur`` per harmonic spectrum, pointed at by its element's ``phmc``:
  orders, magnitude in % of the unit's rated current — the base the harmonic
  screen uses, I_h = % / 100 * rated_mva at nominal voltage — and the IEC 61000-3-6
  summation exponent per order (``harmonics.alpha``), as vectors. One block over the
  union of every source's orders: an order a source does not name is amplitude 0 there,
  with that order's normal alpha (GC-15).

- ``ElmScap`` per series capacitor (GC-01f; a marked ``net.impedance`` row,
  ``static/series_caps``) between its two terminals, side 0 its ``from_bus``:
  ``xcap`` Xc and ``rcap`` R in Ohm (the RAW's R + jX on SBASE,
  ``raw_writer.cap_pu``, at the bus voltage ``ucn``), ``outserv`` from
  ``in_service``; and its bypass, an ``ElmCoup`` ``<name>~bypass`` on the
  same two terminals, closed (``on_off`` 1) only when a closed bus-bus switch
  joins them (any one, as the RAW's bypass branch). A capacitor the RAW
  refuses (``cap_pu``) is refused by name. The class and attribute names
  follow the public "PowerFactory Technical Reference: Series Capacitor
  (ElmScap)" as far as it could be read; ``SCAP_PENDING_VERIFICATION`` lists
  every one not confirmed there, and the notes repeat it.

A value no verified attribute can carry is listed in ``DgsExport.not_written``, never
guessed: a shunt's active power ``p_mw`` (GC-16).

``DgsExport.notes``: what a reader of the file must know that it cannot say.
The ``SCAP_PENDING_VERIFICATION`` names when a capacitor is written, with
what a misnamed one does (PowerFactory keeps its default reactance) and the
check, and each capacitor's Xc in Ohm as written, to check against; each
capacitor our fault levels short (``raw_writer.fault_shorted``: IEC 60909-0
neglects a series capacitor with a voltage-limiting device in parallel), whose
coupler a PowerFactory short-circuit run should close; and each closed bus-bus
switch the file does not write (follow-up GC-01q), which a closed one across a
capacitor is not: that is its coupler.

Names: every DGS ``loc_name`` is the pandapower name, with ``;`` (the field
separator) and control characters replaced, cut to 40 characters and made
unique within its class by a ``~n`` suffix. The ``names`` frame the writer
returns maps each element both ways; written as ``dgs_names.csv`` next to
the ``.dgs``, it is what ``readback.results.read_back`` uses to key a
PowerFactory export of this network back onto the pandapower load flow.

LEDGER (pending verification on the first PowerFactory import): the
attribute names are the documented DGS ones as far as public material
gives them; ``ATTRIBUTES`` lists every one in one place so a correction is
one edit. Values are SI/engineering units as PowerFactory's input dialogs
show them, not per unit.
"""

from __future__ import annotations

import dataclasses
import math
import re

import pandas as pd

from gridspine.handoff.raw_writer import SBASE_MVA, cap_pu, fault_shorted, sgen_mbase
from gridspine.schema.contracts import ContractError
from gridspine.static import series_caps as SC
from gridspine.static.cable_r import DGS_WRITTEN, export_note, line_r20
from gridspine.static.harmonics import alpha, parse_spectrum

DGS_VERSION = "5.0"
NAME_LEN = 40
NAME_COLUMNS = (
    "pp_table",
    "pp_index",
    "pp_name",
    "dgs_class",
    "dgs_name",
    "from_bus",
    "to_bus",
    "ckt",
)
HARMONIC_COLUMNS = (
    "pp_table",
    "pp_name",
    "dgs_name",
    "status",
    "spectrum_source",
    "orders",
)
#: GC-16: a value the file cannot carry under a verified attribute name, listed instead of guessed.
NOT_WRITTEN_COLUMNS = (
    "pp_table",
    "pp_name",
    "dgs_name",
    "attribute",
    "value",
    "reason",
)
SHUNT_P_NOT_WRITTEN = "active power not written: no verified attribute"
NO_SPECTRUM = "no spectrum"
WITH_SPECTRUM = "spectrum"
PENDING_VERIFICATION = (
    "attribute names pending verification on first PowerFactory import"
)
#: GC-01f: the series-capacitor names the public technical reference could not
#: confirm (it was not reached), listed in the notes whenever a capacitor is written.
SCAP_PENDING_VERIFICATION = ("ElmScap", "ucn", "xcap", "rcap")
WHAT = "PowerFactory DGS writer"

#: Every class written and its attributes in column order, with the DGS
#: type letter: a (text), i (integer), r (real), p (pointer to an ID).
ATTRIBUTES = {
    "General": [("Descr", "a:40"), ("Val", "a:40")],
    "ElmNet": [("loc_name", "a:40"), ("frnom", "r")],
    "ElmTerm": [
        ("loc_name", "a:40"),
        ("fold_id", "p"),
        ("uknom", "r"),
        ("outserv", "i"),
    ],
    "TypLne": [
        ("loc_name", "a:40"),
        ("uline", "r"),
        ("sline", "r"),
        ("rline", "r"),
        ("xline", "r"),
        ("bline", "r"),
        ("gline", "r"),
        ("inAir", "i"),
        ("frnom", "r"),
    ],
    "ElmLne": [
        ("loc_name", "a:40"),
        ("fold_id", "p"),
        ("typ_id", "p"),
        ("dline", "r"),
        ("nlnum", "i"),
        ("outserv", "i"),
    ],
    "TypTr2": [
        ("loc_name", "a:40"),
        ("strn", "r"),
        ("utrn_h", "r"),
        ("utrn_l", "r"),
        ("uktr", "r"),
        ("pcutr", "r"),
        ("pfe", "r"),
        ("curmg", "r"),
        ("nt2ag", "r"),
        ("dutap", "r"),
        ("nntap0", "i"),
        ("ntpmn", "i"),
        ("ntpmx", "i"),
        ("tap_side", "i"),
        ("frnom", "r"),
    ],
    "ElmTr2": [
        ("loc_name", "a:40"),
        ("fold_id", "p"),
        ("typ_id", "p"),
        ("nntap", "i"),
        ("ntnum", "i"),
        ("outserv", "i"),
    ],
    "ElmLod": [
        ("loc_name", "a:40"),
        ("fold_id", "p"),
        ("plini", "r"),
        ("qlini", "r"),
        ("scale0", "r"),
        ("phmc", "p"),
        ("outserv", "i"),
    ],
    "ElmGenstat": [
        ("loc_name", "a:40"),
        ("fold_id", "p"),
        ("sgn", "r"),
        ("pgini", "r"),
        ("qgini", "r"),
        ("scale0", "r"),
        ("phmc", "p"),
        ("outserv", "i"),
    ],
    "TypSym": [("loc_name", "a:40"), ("sgn", "r"), ("ugn", "r")],
    "ElmSym": [
        ("loc_name", "a:40"),
        ("fold_id", "p"),
        ("typ_id", "p"),
        ("pgini", "r"),
        ("usetp", "r"),
        ("scale0", "r"),
        ("outserv", "i"),
    ],
    "ElmShnt": [
        ("loc_name", "a:40"),
        ("fold_id", "p"),
        ("shtype", "i"),
        ("ushnm", "r"),
        ("qtotn", "r"),
        ("ncapx", "i"),
        ("ncapa", "i"),
        ("outserv", "i"),
    ],
    "ElmXnet": [
        ("loc_name", "a:40"),
        ("fold_id", "p"),
        ("usetp", "r"),
        ("snss", "r"),
        ("snssmin", "r"),
        ("rntxn", "r"),
        ("rntxnmin", "r"),
        ("bustp", "a:2"),
        ("outserv", "i"),
    ],
    "ElmScap": [
        ("loc_name", "a:40"),
        ("fold_id", "p"),
        ("ucn", "r"),
        ("xcap", "r"),
        ("rcap", "r"),
        ("outserv", "i"),
    ],
    "ElmCoup": [("loc_name", "a:40"), ("fold_id", "p"), ("on_off", "i")],
    "StaCubic": [
        ("loc_name", "a:40"),
        ("fold_id", "p"),
        ("obj_id", "p"),
        ("obj_bus", "i"),
    ],
}
#: A harmonic filter branch (DC review 08) is an ``ElmShnt`` too: shtype 0 is R-L-C in a row (a single-tuned
#: branch), 4 is ([R-L-C1] || Rp)-C2 (a C-type: PowerFactory's C1 is the tuned capacitor, C2 the main one).
SHTYPE_RLC, SHTYPE_RLC1C2RP = 0, 4
#: The filter attributes ``ElmShnt`` carries when the file has a filter, after ``ATTRIBUTES["ElmShnt"]``:
#: rrea, xrea (ohm), bcap (uS), c1, c2 (uF), rpara (ohm), each of a single block. A plain shunt leaves them
#: empty, as a filter row leaves qtotn, so no value stands in for a parameter its type does not use.
FILTER_ATTRIBUTES = [
    ("rrea", "r"),
    ("xrea", "r"),
    ("bcap", "r"),
    ("c1", "r"),
    ("c2", "r"),
    ("rpara", "r"),
]
#: Where the filter's names, codes and units come from. No PowerFactory technical reference was readable.
FILTER_SOURCES = (
    "shtype codes and attribute names: ieeh-powerfactory-tools 3.4.1, powerfactory_tools/versions/pf2024/"
    "types.py (ElmShnt: R_L_C = 0, R_L_C1_C2_RP = 4; rrea, xrea, bcap, c1, c2, rpara); units: the pandapower "
    "PowerFactory converter's arithmetic (converter/powerfactory/pp_import_functions.py: bcap * 1e-6 S, "
    "c1 and c2 * 1e-6 F, rrea, xrea and rpara added as ohm)"
)
#: The note a file with a filter carries (GK A (61) E7).
FILTER_PENDING = (
    "harmonic filter branches as ElmShnt (shtype 0 single-tuned, 4 C-type): attribute names and units "
    "pending verification on first import into PowerFactory"
)
#: Where each class's attribute names come from (``ATTRIBUTES`` plus
#: ``TypHmccur``): the public description of the DGS 5.x ASCII exchange format
#: in the simulation tool's own documentation, by section. GC-TEXT-1: no
#: company is named. Every name is pending verification on first import.
_DGS_DOC = "DGS 5.x ASCII exchange format, tool documentation"
ATTRIBUTE_SOURCES = {
    "General": f"{_DGS_DOC}: file header (General table, Version)",
    "ElmNet": f"{_DGS_DOC}: grid object",
    "ElmTerm": f"{_DGS_DOC}: terminal (busbar) object",
    "TypLne": f"{_DGS_DOC}: line type (per-km data)",
    "ElmLne": f"{_DGS_DOC}: line element",
    "TypTr2": f"{_DGS_DOC}: 2-winding transformer type",
    "ElmTr2": f"{_DGS_DOC}: 2-winding transformer element",
    "ElmLod": f"{_DGS_DOC}: general load",
    "ElmGenstat": f"{_DGS_DOC}: static generator",
    "TypSym": f"{_DGS_DOC}: synchronous machine type",
    "ElmSym": f"{_DGS_DOC}: synchronous machine element",
    "ElmShnt": f"{_DGS_DOC}: shunt / filter; a harmonic filter's FILTER_ATTRIBUTES: {FILTER_SOURCES}",
    "ElmXnet": f"{_DGS_DOC}: external grid (short-circuit max and min)",
    "ElmScap": f"{_DGS_DOC}: series capacitor (names pending, SCAP_PENDING_VERIFICATION)",
    "ElmCoup": f"{_DGS_DOC}: coupler (as ingest/dgs_import reads it)",
    "StaCubic": f"{_DGS_DOC}: cubicle (connection of an element to a terminal)",
    "TypHmccur": f"{_DGS_DOC}: harmonic current source type (vector attributes)",
}
#: ``TypHmccur`` is written separately: one block over the union of every source's orders (GC-15).
HARMONIC_CLASS = "TypHmccur"
#: ``ElmShnt.shtype``: 2 = C (capacitive), 1 = R-L (inductive).
SHTYPE_C, SHTYPE_L = 2, 1


@dataclasses.dataclass(frozen=True)
class DgsExport:
    """
    ``names``: one row per written element (``NAME_COLUMNS``; branches
    carry the load flow's ``(from_bus, to_bus, ckt)`` key). ``harmonic_sources``:
    one row per element that should carry a spectrum (``HARMONIC_COLUMNS``),
    ``status`` ``spectrum`` or ``no spectrum`` — a converter without one is
    written as a plain element and listed here, never skipped silently.
    """

    names: pd.DataFrame
    harmonic_sources: pd.DataFrame
    not_written: pd.DataFrame = dataclasses.field(
        default_factory=lambda: pd.DataFrame(columns=list(NOT_WRITTEN_COLUMNS))
    )
    #: GC-01f: what the file cannot say (module docstring), one line each
    notes: tuple = ()


_UNSAFE = re.compile(r"[;\x00-\x1f\x7f]")


class _Names:
    """Unique, DGS-safe ``loc_name`` per class."""

    def __init__(self):
        self._used: dict = {}

    def __call__(self, cls: str, name) -> str:
        base = _UNSAFE.sub("_", str(name)).strip() or cls
        used = self._used.setdefault(cls, set())
        out, n = base[:NAME_LEN], 1
        while out in used:
            n += 1
            suffix = f"~{n}"
            out = base[: NAME_LEN - len(suffix)] + suffix
        used.add(out)
        return out


def _fmt(v, kind: str) -> str:
    if kind == "p":
        return "" if v is None else str(int(v))
    if kind == "i":
        return str(int(v))
    if kind == "r":
        if v is None:  # an attribute this row's type does not use (FILTER_ATTRIBUTES)
            return ""
        v = float(v)
        if not math.isfinite(v):
            raise ContractError(f"DGS: a real attribute is not finite ({v})")
        return repr(v)
    return str(v)


def _val(row, col, default):
    v = row.get(col, default) if hasattr(row, "get") else default
    try:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return default
    except TypeError:
        return default
    return v


def _out(row) -> int:
    return 0 if bool(_val(row, "in_service", True)) else 1


def filter_rows(filters, f_hz: float) -> list:
    """
    ``(branch, ElmShnt values after fold_id)`` per filter branch, in ``ATTRIBUTES["ElmShnt"]`` then
    ``FILTER_ATTRIBUTES`` order. Reactances are the design's, per phase in ohm at the fundamental ``f_hz``.
    Single-tuned (R, L, C in series): shtype 0, rrea R, xrea X_L, bcap 1e6 / X_C uS. C-type (main C1 in
    series with L-C2 tuned at f0, R across L-C2): shtype 4, PowerFactory's ([R-L-C1] || Rp)-C2 with its C1
    our tuned C2 and its C2 our main C1 (uF at ``f_hz``), rrea 0 (the design's L is lossless), xrea X_L,
    rpara R.
    """
    out = []
    for b in filters:

        def uf(x_ohm):
            return 1e6 / (2 * math.pi * f_hz * x_ohm)

        if b.kind == "single-tuned":
            extra = (b.r_ohm, b.x_l_ohm, 1e6 / b.x_c_ohm, None, None, None)
            shtype = SHTYPE_RLC
        elif b.kind == "c-type":
            extra = (0.0, b.x_l_ohm, None, uf(b.x_c2_ohm), uf(b.x_c_ohm), b.r_ohm)
            shtype = SHTYPE_RLC1C2RP
        else:
            raise ContractError(
                f"DGS: harmonic filter {b.name} kind {b.kind!r} has no ElmShnt type"
            )
        # ushnm the design's U; qtotn empty (no public meaning for a filter); one block, in service.
        out.append((b, (shtype, b.vn_kv, None, 1, 1, 0, *extra)))
    return out


def write_dgs(
    net,
    path,
    *,
    title: str = "gridspine export",
    f_hz: float | None = None,
    harmonics: dict | None = None,
    converters=(),
    filters=(),
) -> DgsExport:
    """
    Write ``net`` to ``path`` as an ASCII DGS file.

    ``harmonics``: ``{pp element name: {"spectrum": {order: % of rated current}
    or "5: 20, 7: 14", "source": text}}`` for loads and static generators;
    ``converters``: the further element names that should carry a spectrum —
    one that has none is written without and listed with status ``no
    spectrum``. A name in ``harmonics`` that matches no load or static
    generator is refused, as is a spectrum with an invalid order.
    ``filters``: the chosen harmonic filter set
    (``harmonic_filter_export.FilterBranch``), one ``ElmShnt`` per branch
    (``filter_rows``); the file's notes then carry ``FILTER_PENDING``.
    """
    f_hz = float(net.f_hz if f_hz is None else f_hz)
    harmonics = {str(k): v for k, v in (harmonics or {}).items()}
    converters = {str(c) for c in converters}
    holders = {str(n) for n in net.load["name"]} | (
        {str(n) for n in net.sgen["name"]} if "sgen" in net else set()
    )
    unknown = sorted(set(harmonics) - holders)
    if unknown:
        raise ContractError(
            f"DGS: harmonic spectrum for {unknown}, which is no load or static generator"
        )

    rows: dict = {cls: [] for cls in [*ATTRIBUTES, HARMONIC_CLASS]}
    names, hsources, not_written = [], [], []
    ids = iter(range(1, 10**9))
    nm = _Names()

    rows["General"].append((next(ids), "Version", DGS_VERSION))
    rows["General"].append((next(ids), "Title", nm("General", title)))
    grid = next(ids)
    rows["ElmNet"].append((grid, nm("ElmNet", net.name or "Grid"), f_hz))

    term = {}
    for i, b in net.bus.iterrows():
        tid = next(ids)
        term[i] = tid
        dname = nm("ElmTerm", b["name"] if _val(b, "name", None) else f"bus_{i}")
        rows["ElmTerm"].append((tid, dname, grid, float(b["vn_kv"]), _out(b)))
        names.append(("bus", i, str(b["name"]), "ElmTerm", dname, None, None, None))

    def cubic(elm_id, bus_idx, side, label):
        rows["StaCubic"].append(
            (next(ids), nm("StaCubic", f"{label}_{side}"), term[bus_idx], elm_id, side)
        )

    keys = _branch_keys(net)

    for i, ln in net.line.iterrows():
        typ, eid = next(ids), next(ids)
        dname = nm("ElmLne", ln["name"] if _val(ln, "name", None) else f"line_{i}")
        vn = float(net.bus.at[ln["from_bus"], "vn_kv"])
        b_us = 2 * math.pi * f_hz * float(ln["c_nf_per_km"]) * 1e-3  # nF/km -> uS/km
        # GC-16: written even when 0, so every row has it. A line without the column has no
        # conductance; a NaN or inf is refused by name, never read as 0.
        g_us = float(ln["g_us_per_km"]) if "g_us_per_km" in ln.index else 0.0
        if not math.isfinite(g_us):
            raise ContractError(
                f"DGS: line {dname!r} conductance g_us_per_km is not finite ({g_us})"
            )
        cable = str(_val(ln, "type", "ol")) == "cs"
        rows["TypLne"].append(
            (
                typ,
                nm("TypLne", f"{dname}_type"),
                vn,
                float(ln["max_i_ka"]),
                line_r20(
                    ln
                ),  # LG-05: PowerFactory's rline is at 20 degC; it corrects temperature itself
                float(ln["x_ohm_per_km"]),
                b_us,
                g_us,
                0 if cable else 1,
                f_hz,
            )
        )
        rows["ElmLne"].append(
            (
                eid,
                dname,
                grid,
                typ,
                float(ln["length_km"]),
                int(_val(ln, "parallel", 1)),
                _out(ln),
            )
        )
        cubic(eid, ln["from_bus"], 0, dname)
        cubic(eid, ln["to_bus"], 1, dname)
        k = keys.get(("line", i), (None, None, None))
        names.append(("line", i, str(_val(ln, "name", "")), "ElmLne", dname, *k))

    for i, tr in net.trafo.iterrows():
        typ, eid = next(ids), next(ids)
        dname = nm("ElmTr2", tr["name"] if _val(tr, "name", None) else f"trafo_{i}")
        sn = float(tr["sn_mva"])
        ratio = str(_val(tr, "tap_changer_type", "Ratio")) == "Ratio"
        step = float(_val(tr, "tap_step_percent", 0.0)) if ratio else 0.0
        neutral = int(_val(tr, "tap_neutral", 0))
        pos = int(_val(tr, "tap_pos", neutral)) if ratio else neutral
        rows["TypTr2"].append(
            (
                typ,
                nm("TypTr2", f"{dname}_type"),
                sn,
                float(tr["vn_hv_kv"]),
                float(tr["vn_lv_kv"]),
                float(tr["vk_percent"]),
                float(tr["vkr_percent"]) / 100.0 * sn * 1000.0,  # kW
                float(_val(tr, "pfe_kw", 0.0)),
                float(_val(tr, "i0_percent", 0.0)),
                float(_val(tr, "shift_degree", 0.0)) / 30.0,
                step,
                neutral,
                int(_val(tr, "tap_min", neutral)),
                int(_val(tr, "tap_max", neutral)),
                1 if str(_val(tr, "tap_side", "hv")) == "lv" else 0,
                f_hz,
            )
        )
        rows["ElmTr2"].append(
            (eid, dname, grid, typ, pos, int(_val(tr, "parallel", 1)), _out(tr))
        )
        cubic(eid, tr["hv_bus"], 0, dname)
        cubic(eid, tr["lv_bus"], 1, dname)
        k = keys.get(("trafo", i), (None, None, None))
        names.append(("trafo", i, str(_val(tr, "name", "")), "ElmTr2", dname, *k))

    def harmonic(table, pp_name, dname):
        """The TypHmccur ID for an element, or None; records the row."""
        spec = harmonics.get(pp_name)
        if spec is None:
            if pp_name in converters:
                hsources.append((table, pp_name, dname, NO_SPECTRUM, "", ""))
            return None
        spectrum = parse_spectrum(spec.get("spectrum"))
        if not spectrum:
            hsources.append(
                (table, pp_name, dname, NO_SPECTRUM, str(spec.get("source", "")), "")
            )
            return None
        hid = next(ids)
        orders = sorted(spectrum)
        rows[HARMONIC_CLASS].append(
            (
                hid,
                nm(HARMONIC_CLASS, f"{dname}_spectrum"),
                orders,
                [spectrum[h] for h in orders],
                [alpha(h) for h in orders],
            )
        )
        hsources.append(
            (
                table,
                pp_name,
                dname,
                WITH_SPECTRUM,
                str(spec.get("source", "")),
                ", ".join(f"{h}: {spectrum[h]:g}" for h in orders),
            )
        )
        return hid

    for i, ld in net.load.iterrows():
        eid = next(ids)
        dname = nm("ElmLod", ld["name"] if _val(ld, "name", None) else f"load_{i}")
        hid = harmonic("load", str(ld["name"]), dname)
        rows["ElmLod"].append(
            (
                eid,
                dname,
                grid,
                float(ld["p_mw"]),
                float(ld["q_mvar"]),
                float(_val(ld, "scaling", 1.0)),
                hid,
                _out(ld),
            )
        )
        cubic(eid, ld["bus"], 0, dname)
        names.append(("load", i, str(ld["name"]), "ElmLod", dname, None, None, None))

    if "sgen" in net:
        for i, s in net.sgen.iterrows():
            eid = next(ids)
            dname = nm(
                "ElmGenstat", s["name"] if _val(s, "name", None) else f"sgen_{i}"
            )
            hid = harmonic("sgen", str(s["name"]), dname)
            sn = sgen_mbase(s)  # the same rating the RAW's MBASE states
            rows["ElmGenstat"].append(
                (
                    eid,
                    dname,
                    grid,
                    sn,
                    float(s["p_mw"]),
                    float(_val(s, "q_mvar", 0.0)),
                    float(_val(s, "scaling", 1.0)),
                    hid,
                    _out(s),
                )
            )
            cubic(eid, s["bus"], 0, dname)
            names.append(
                ("sgen", i, str(s["name"]), "ElmGenstat", dname, None, None, None)
            )

    for i, g in net.gen.iterrows():
        typ, eid = next(ids), next(ids)
        dname = nm("ElmSym", g["name"] if _val(g, "name", None) else f"gen_{i}")
        sn = float(_val(g, "sn_mva", 0.0)) or abs(float(g["p_mw"]))
        rows["TypSym"].append(
            (
                typ,
                nm("TypSym", f"{dname}_type"),
                sn,
                float(net.bus.at[g["bus"], "vn_kv"]),
            )
        )
        rows["ElmSym"].append(
            (
                eid,
                dname,
                grid,
                typ,
                float(g["p_mw"]),
                float(_val(g, "vm_pu", 1.0)),
                float(_val(g, "scaling", 1.0)),
                _out(g),
            )
        )
        cubic(eid, g["bus"], 0, dname)
        names.append(
            ("gen", i, str(_val(g, "name", "")), "ElmSym", dname, None, None, None)
        )

    for i, sh in net.shunt.iterrows():
        eid = next(ids)
        dname = nm("ElmShnt", sh["name"] if _val(sh, "name", None) else f"shunt_{i}")
        q = float(sh["q_mvar"])  # pandapower load convention: negative is capacitive
        # A NaN is refused below, never read as 0.
        p = float(sh["p_mw"]) if "p_mw" in sh.index else 0.0
        if not math.isfinite(p):
            raise ContractError(
                f"DGS: shunt {dname!r} active power p_mw is not finite ({p})"
            )
        # GK A2 option 1: no public source names the shunt's loss attribute, so it is listed.
        if p != 0.0:
            not_written.append(
                (
                    "shunt",
                    str(_val(sh, "name", "")),
                    dname,
                    "p_mw",
                    p,
                    SHUNT_P_NOT_WRITTEN,
                )
            )
        max_step = int(_val(sh, "max_step", 1))
        rows["ElmShnt"].append(
            (
                eid,
                dname,
                grid,
                SHTYPE_C if q < 0 else SHTYPE_L,
                float(_val(sh, "vn_kv", net.bus.at[sh["bus"], "vn_kv"])),
                abs(q) * max_step,
                max_step,
                int(_val(sh, "step", 1)),
                _out(sh),
            )
        )
        cubic(eid, sh["bus"], 0, dname)
        names.append(
            ("shunt", i, str(_val(sh, "name", "")), "ElmShnt", dname, None, None, None)
        )

    for i, e in net.ext_grid.iterrows():
        eid = next(ids)
        dname = nm("ElmXnet", e["name"] if _val(e, "name", None) else f"ext_grid_{i}")
        case = {
            c: _val(e, c, None)
            for c in ("s_sc_max_mva", "s_sc_min_mva", "rx_max", "rx_min")
        }
        missing = [c for c, v in case.items() if v is None]
        if missing:
            raise ContractError(
                f"DGS: external grid {dname!r} needs {', '.join(missing)} "
                "(the harmonic and strength studies run at S_k min and max)"
            )
        rows["ElmXnet"].append(
            (
                eid,
                dname,
                grid,
                float(_val(e, "vm_pu", 1.0)),
                float(case["s_sc_max_mva"]),
                float(case["s_sc_min_mva"]),
                float(case["rx_max"]),
                float(case["rx_min"]),
                "SL",
                _out(e),
            )
        )
        cubic(eid, e["bus"], 0, dname)
        names.append(
            (
                "ext_grid",
                i,
                str(_val(e, "name", "")),
                "ElmXnet",
                dname,
                None,
                None,
                None,
            )
        )

    attributes = dict(ATTRIBUTES)
    if filters:  # the filter columns only in a file with a filter: other files stay byte-identical
        attributes["ElmShnt"] = [*ATTRIBUTES["ElmShnt"], *FILTER_ATTRIBUTES]
        rows["ElmShnt"] = [
            (*r, *(None,) * len(FILTER_ATTRIBUTES)) for r in rows["ElmShnt"]
        ]
        bus_of = {str(n): i for i, n in net.bus["name"].items()}
        for k, (b, attrs) in enumerate(filter_rows(filters, f_hz)):
            if b.bus not in bus_of:
                raise ContractError(
                    f"DGS: harmonic filter {b.name} at bus {b.bus!r}, which the network does not have"
                )
            eid = next(ids)
            dname = nm("ElmShnt", f"harmonic_filter_{b.name}")
            rows["ElmShnt"].append((eid, dname, grid, *attrs))
            cubic(eid, bus_of[b.bus], 0, dname)
            names.append(
                ("harmonic_filter", k, b.name, "ElmShnt", dname, None, None, None)
            )

    notes = _series_caps(net, rows, names, ids, nm, grid, cubic, keys)
    r_note = export_note(
        net,
        f"TypLne rline is {DGS_WRITTEN}",
    )
    if r_note:  # only then, so a net without a library cable keeps its bytes
        notes = (*notes, r_note)
    if filters:
        notes = (*notes, FILTER_PENDING)

    lines = []
    for cls, attrs in attributes.items():
        if not rows[cls]:
            continue
        lines.append(
            ";".join([f"$${cls}", "ID(a:40)", *(f"{a}({t})" for a, t in attrs)])
        )
        for r in rows[cls]:
            lines.append(
                ";".join(
                    [str(r[0]), *(_fmt(v, t[0]) for v, (_, t) in zip(r[1:], attrs))]
                )
            )
    # GC-15 (GK A2): one TypHmccur block over the union of every source's orders. A source with no value at an
    # order gets amplitude 0 there, with that order's normal alpha (never 0: a reader summing I^alpha would
    # meet 0^0 and a 1/0 exponent), as gridspine.static.harmonics does, so every row has the same
    # SIZEROW: no repeated header and no empty fields, neither of which a reader is known to accept.
    union = sorted({h for r in rows[HARMONIC_CLASS] for h in r[2]})
    if rows[HARMONIC_CLASS]:
        n = len(union)
        lines.append(
            ";".join(
                [
                    "$$" + HARMONIC_CLASS,
                    "ID(a:40)",
                    "loc_name(a:40)",
                    "norder:SIZEROW(i)",
                    *(f"norder:{k}(i)" for k in range(n)),
                    "ampl:SIZEROW(i)",
                    *(f"ampl:{k}(r)" for k in range(n)),
                    "alpha:SIZEROW(i)",
                    *(f"alpha:{k}(r)" for k in range(n)),
                ]
            )
        )
    for r in rows[HARMONIC_CLASS]:
        hid, hname, orders, mags, alphas = r
        own = {h: (float(m), float(a)) for h, m, a in zip(orders, mags, alphas)}
        mags = [own.get(h, (0.0, alpha(h)))[0] for h in union]
        alphas = [own.get(h, (0.0, alpha(h)))[1] for h in union]
        lines.append(
            ";".join(
                [
                    str(hid),
                    hname,
                    str(n),
                    *map(str, union),
                    str(n),
                    *(repr(m) for m in mags),
                    str(n),
                    *(repr(a) for a in alphas),
                ]
            )
        )
    listed = {r[1] for r in hsources}
    for name in sorted(converters - listed - holders):
        # a converter the net models as no load or static generator (or not at all)
        hsources.append(
            ("", name, "", NO_SPECTRUM, "not a load or static generator in the net", "")
        )
    with open(path, "w", newline="\n", encoding="utf-8") as f:
        f.write("".join(f"{ln}\n" for ln in lines))

    return DgsExport(
        names=pd.DataFrame(names, columns=list(NAME_COLUMNS)),
        harmonic_sources=pd.DataFrame(hsources, columns=list(HARMONIC_COLUMNS)),
        not_written=pd.DataFrame(not_written, columns=list(NOT_WRITTEN_COLUMNS)),
        notes=notes,
    )


def _series_caps(net, rows, names, ids, nm, grid, cubic, keys) -> tuple:
    """
    Add each series capacitor's ``ElmScap`` and its bypass ``ElmCoup`` to
    ``rows`` and ``names``; return the notes (module docstring).
    """
    caps = SC.series_caps(net, live_only=False)
    joined = SC._switched(net)
    vn = net.bus["vn_kv"]
    notes, coupler = [], {}
    if not caps.empty:
        notes.append(
            "ElmScap: class and attribute names pending verification on first "
            "PowerFactory import (no public reference reached): "
            + ", ".join(SCAP_PENDING_VERIFICATION)
            + ". A misnamed attribute may be ignored on import, which leaves the "
            "capacitor at PowerFactory's default reactance: after import, check each "
            "capacitor's Xc in PowerFactory against the value listed here."
        )
    for k, sc in caps.iterrows():
        a, b = int(sc["from_bus"]), int(sc["to_bus"])
        r, x = cap_pu(net, k, WHAT)
        # from-bus kV for Z base and ucn: checked_pu (in cap_pu) refuses unequal vn_kv
        ohm = float(vn.at[a]) ** 2 / SBASE_MVA
        name = str(_val(sc, "name", ""))
        eid = next(ids)
        dname = nm("ElmScap", name or f"series_cap_{k}")
        xc = -x * ohm  # the Xc written, positive
        rows["ElmScap"].append(
            (eid, dname, grid, float(vn.at[a]), xc, r * ohm, _out(sc))
        )
        notes.append(f"series capacitor {name}: Xc {xc!r} ohm (ElmScap {dname})")
        cubic(eid, a, 0, dname)
        cubic(eid, b, 1, dname)
        names.append(
            ("series_cap", k, name, "ElmScap", dname, *keys[("series_cap", k)])
        )
        cid = next(ids)
        cname = nm("ElmCoup", f"{dname[: NAME_LEN - len('~bypass')]}~bypass")
        rows["ElmCoup"].append((cid, cname, grid, int(frozenset((a, b)) in joined)))
        cubic(cid, a, 0, cname)
        cubic(cid, b, 1, cname)
        names.append(
            (
                "series_cap_bypass",
                k,
                f"{name}~bypass",
                "ElmCoup",
                cname,
                None,
                None,
                None,
            )
        )
        coupler[k] = cname
    for k in fault_shorted(net):
        notes.append(
            f"series capacitor {net.impedance.at[k, 'name']}: our fault levels short it "
            "(IEC 60909-0 neglects a series capacitor with a voltage-limiting device in "
            f"parallel); the .dgs keeps it in, coupler {coupler[k]} open, as in steady "
            f"state. A PowerFactory short-circuit run should close coupler {coupler[k]}."
        )
    capped = {
        frozenset((int(a), int(b))) for a, b in zip(caps["from_bus"], caps["to_bus"])
    }
    sw = net.switch
    for i, s in sw[(sw["et"] == "b") & sw["closed"].astype(bool)].iterrows():
        a, b = int(s["bus"]), int(s["element"])
        if frozenset((a, b)) in capped:
            continue  # the capacitor's coupler, closed
        label = _val(s, "name", None) or f"switch_{i}"
        notes.append(
            f"bus-bus switch {label} ({net.bus.at[a, 'name']}-{net.bus.at[b, 'name']}): "
            "closed, not written; the .dgs keeps its buses apart"
        )
    return tuple(notes)


def _branch_keys(net) -> dict:
    """
    ``{(table, index): (from_bus, to_bus, ckt)}`` — the load flow's branch
    identity (``static.loadflow.branch_keys``), so a PowerFactory branch
    export keyed by DGS name joins onto ``lf_branch_flow.csv``.
    """
    from gridspine.static.loadflow import branch_keys

    keys = branch_keys(net)
    return {
        (r.element_type, r.element_index): (r.from_bus, r.to_bus, r.ckt)
        for r in keys.itertuples()
    }
