"""Which elements of a project network the harmonic screens read, and what each
one states (engine check E6-03).

Loads, generators, batteries and Links all carry harmonic inputs. A source that
is left out reads as 0 %, so every element that can emit is listed, and one
without its inputs stays "no input", which blocks a pass:

* every Load, and every StorageUnit, on an electrical bus;
* every Generator on an electrical bus, except the synchronous ones
  (``SYNCHRONOUS``); a carrier this module does not know is listed;
* every Link that is a process unit (``eh_process``) or converts to or from an
  AC bus (an electrolyser, a fuel cell, a DC converter), unless its carrier is
  a synchronous machine's;
* and any of them that states a ``harmonic_source`` or ``harmonic_spectrum``.

An element at or below ``P_TOL_MW`` is not built, and one that is switched off
is not running: neither emits, so neither is listed. ``linear`` is how a user declares that an element emits none.
"""
from __future__ import annotations

import pandas as pd

from gridspine.producers.campus import CARRIER_KIND, GRID_CARRIERS, _marked, _rating, is_solved
from gridspine.schema.campus import P_TOL_MW

#: Sources behind a rotating machine or the grid itself: no converter, so no harmonic input is asked for.
SYNCHRONOUS = GRID_CARRIERS | {c for c, kind in CARRIER_KIND.items() if kind == "genset"} | {"hydro", "ror", "steam"}
AC_CARRIERS = frozenset({"", "ac", "electricity", "low voltage", "lv", "mv", "hv"})
#: A load on a DC bus draws through a converter, so it counts as electrical too.
ELECTRICAL_CARRIERS = AC_CARRIERS | {"dc"}

COLUMNS = ("unit", "poc", "rated_mva", "harmonic_source", "harmonic_spectrum", "post_filter", "component",
           "generation")
_TABLES = (("Link", "links"), ("Load", "loads"), ("Generator", "generators"), ("StorageUnit", "storage_units"))

#: How the stored screens pick their sources. A run that names another way, or none, is out of date.
HARMONIC_RULE = "links, loads, generators and storage units; one without inputs blocks a pass"


def _text(value) -> str:
    return "" if pd.isna(value) else str(value).strip()


def _process(value) -> bool:
    return _text(value).lower() in ("true", "1", "1.0")


def _built(n, component: str, df, name) -> bool:
    """False for an element at or below ``P_TOL_MW``, or switched off
    (``active``). The size of an extendable one is unknown before a solve, so
    it counts as built."""
    if "active" in df.columns and not df.at[name, "active"]:
        return False
    if component == "Load":
        values = [df.at[name, "p_set"]] if "p_set" in df.columns else []
        if name in n.loads_t.p_set.columns:
            values = list(n.loads_t.p_set[name])
        return not values or pd.Series(values, dtype=float).abs().max() > P_TOL_MW
    if "p_nom_extendable" in df.columns and _marked(df.at[name, "p_nom_extendable"]) and not is_solved(n):
        return True
    return not abs(_rating(df, name)) <= P_TOL_MW  # a rating that is no number counts as built


def harmonic_units(n, poc: str, process_only: bool = False) -> pd.DataFrame:
    """The harmonic sources of a project network (``COLUMNS``), all lumped at
    ``poc``. ``component`` and ``unit`` together name one element.
    ``generation``: it feeds an AC bus and is not the grid itself, so IEEE 519 holds it to its strictest row.
    ``process_only``: the Links alone that are process units or state a source, for
    the screens whose inputs only those have."""
    bus_carrier = n.buses["carrier"].map(lambda c: _text(c).lower())

    def on(bus, carriers) -> bool:
        return bus in bus_carrier.index and bus_carrier[bus] in carriers

    rows = []
    for component, attr in _TABLES:
        df = getattr(n, attr)
        ports = [c for c in df.columns if c.startswith("bus") and c[3:].isdigit()]
        for name in df.index:
            def field(col):
                return df.at[name, col] if col in df.columns else None

            stated = bool(_text(field("harmonic_source")) or _text(field("harmonic_spectrum")))
            carrier = _text(field("carrier")).lower()
            synchronous = carrier in SYNCHRONOUS
            generation = component in ("Generator", "StorageUnit") and carrier not in GRID_CARRIERS
            if component == "Link":
                ends = [on(df.at[name, "bus0"], AC_CARRIERS), on(df.at[name, "bus1"], AC_CARRIERS)]
                converts = any(on(df.at[name, p], AC_CARRIERS) for p in ports) and not all(ends)
                emits = _process(field("eh_process")) or (converts and not synchronous)
                generation = ends == [False, True]
            else:
                emits = on(df.at[name, "bus"], ELECTRICAL_CARRIERS) and not (component == "Generator" and synchronous)
            if process_only and not (component == "Link" and (stated or _process(field("eh_process")))):
                continue
            if (stated or emits) and _built(n, component, df, name):
                rows.append((name, poc, field("rated_mva"), field("harmonic_source"), field("harmonic_spectrum"),
                             field("spectrum_post_filter"), component, generation))
    return pd.DataFrame(rows, columns=list(COLUMNS))
