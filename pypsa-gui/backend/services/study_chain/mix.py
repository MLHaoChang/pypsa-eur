"""
The candidate mixes of a mix comparison (DC chain 21, spec §2.5).

A mix comparison is a set of forks of the DC base, run on the scenario
bundle's lifecycle (``bundle_run.MIX``). Each fork holds one override, its
candidate mix (``bundle.CANDIDATE_MIX``), and nothing else: the forks share
the base's ledger exactly as the scenario bundle's do.

**What a mix is.** A mix names the technology classes the planning solve may
build. ``apply_mix`` runs on the fork's private network copy just before its
solve (``bundle.apply_overrides``), never on the saved network. An extendable
asset whose class is outside the mix is **held**: it is made not extendable
at its built size (``p_nom``, or ``e_nom`` for a Store, never the solved
``*_opt``), so it keeps what is built and nothing new. With nothing built,
the copy drops it (a held Store takes its charger and discharger with it):
validation refuses both a fixed asset at 0 and an extendable one capped at
0, and no reader can credit an asset that is not there. A minimum build above
the built size cannot be held and is refused by name. ``free`` holds nothing.

**What an asset is.** The class comes from what the asset is, never from its
name: the pack technology the template priced it as (``TECHNOLOGY``), else
its component and carrier (``CARRIER_CLASS``). In the DC template every gas
candidate is carrier ``gas``, so a gas asset without a technology has no
class. In a restricted mix an asset with no class is held, and named in the
run notes; in ``free`` it is left as it is.

**Kept in every mix.** The load-side smoothing battery of the 4-stage BESS
(issue 19) is found by its role (``bess_roles``), not its class, and is
never held. The firm-power and availability rows (issue 20) are solver rows,
not assets, so a mix does not touch them.

**What a planned mix shows.** ``planned_figures`` reads three figures off a
fork's solved network for its planning table: the availability of the planned
design through the agreed metric (``availability.system_metric`` on the
issue 13 diagram), the CO2 per year as the front reads it, and the hourly
CFE score. A figure that cannot be read is None with its reason, never 0.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping
from typing import Any

from services.study_chain import bundle as B

# ── the mixes ─────────────────────────────────────────────────────────────

GAS_SC = "gas_simple_cycle"
GAS_CC = "gas_combined_cycle"
GENSET = "genset"
FUEL_CELL = "fuel_cell"
PV = "pv"
BESS = "bess"
#: Classes a template prices but no mix allows: held in a restricted mix
#: without being named unknown.
WIND = "wind"
DIESEL_GENSET = "diesel_genset"
ELECTROLYSIS = "electrolysis"

SCGT_HEAVY = "scgt_heavy"
CC_BESS = "cc_bess"
FC_PV_BESS = "fc_pv_bess"
FREE = "free"

#: Each mix: its label and the classes it may build (None: any).
MIXES: dict[str, dict[str, Any]] = {
    SCGT_HEAVY: {
        "label": "Gas simple-cycle heavy",
        "classes": frozenset({GAS_SC, GENSET}),
    },
    CC_BESS: {"label": "Combined cycle + BESS", "classes": frozenset({GAS_CC, BESS})},
    FC_PV_BESS: {
        "label": "Fuel cell + PV + BESS",
        "classes": frozenset({FUEL_CELL, PV, BESS}),
    },
    FREE: {"label": "Solver's free choice", "classes": None},
}
#: The forks a mix comparison makes when none are named, in slot order.
DEFAULT_MIXES = (SCGT_HEAVY, CC_BESS, FC_PV_BESS, FREE)
MIN_FORKS = 3

#: The asset column holding the pack technology the template priced it as.
TECHNOLOGY = "eh_technology"
#: Pack technology -> class.
TECHNOLOGY_CLASS: dict[str, str] = {
    "scgt": GAS_SC,
    "ccgt": GAS_CC,
    "gas-genset": GENSET,
    "sofc": FUEL_CELL,
    "pemfc": FUEL_CELL,
    "fuel-cell": FUEL_CELL,
    "battery": BESS,
    "solar-utility": PV,
    "solar-rooftop": PV,
    "onwind": WIND,
    "diesel-genset": DIESEL_GENSET,
    "electrolysis": ELECTROLYSIS,
}


def technology_problem(value: Any) -> str | None:
    """Why ``value`` cannot be written to the ``TECHNOLOGY`` column, None when
    it can: blank clears it, otherwise it must be a ``TECHNOLOGY_CLASS`` key.
    Every write path (PUT, bulk edit, chat tools) runs this one check."""
    raw = _text(value)
    text = raw.strip()
    if text != raw:
        return f"technology '{raw}' has spaces around it; write it as '{text}'" + (
            ", or leave it blank" if text else " (blank clears it)"
        )
    if not text or text in TECHNOLOGY_CLASS:
        return None
    return (
        f"technology '{text}' is not one the mix knows; use one of "
        f"{', '.join(sorted(TECHNOLOGY_CLASS))}, or leave it blank"
    )


#: (component, carrier) -> class, for an asset with no technology. A carrier
#: that several technologies share (``gas``) or none (blank) has no class.
CARRIER_CLASS: dict[tuple[str, str], str | None] = {
    ("Generator", "solar"): PV,
    ("Generator", "H2"): FUEL_CELL,
    ("Generator", "gas"): None,
    ("Generator", ""): None,
    ("Link", "fuel_cell"): FUEL_CELL,
    ("Link", "H2 Fuel Cell"): FUEL_CELL,
    ("Link", "OCGT"): GAS_SC,
    ("Link", "CCGT"): GAS_CC,
    ("Link", "battery charger"): BESS,
    ("Link", "battery discharger"): BESS,
    ("StorageUnit", "battery"): BESS,
    ("Store", "battery"): BESS,
}

#: (pypsa class, frame attribute, size, extendable flag, minimum, maximum).
_FRAMES = (
    ("Generator", "generators", "p_nom", "p_nom_extendable", "p_nom_min", "p_nom_max"),
    ("Link", "links", "p_nom", "p_nom_extendable", "p_nom_min", "p_nom_max"),
    (
        "StorageUnit",
        "storage_units",
        "p_nom",
        "p_nom_extendable",
        "p_nom_min",
        "p_nom_max",
    ),
    ("Store", "stores", "e_nom", "e_nom_extendable", "e_nom_min", "e_nom_max"),
)
#: The firm classes that make a mix worth comparing: a mix is offered when
#: the network holds an extendable candidate of one of them (``offered``).
FIRM_CLASSES = frozenset({GAS_SC, GAS_CC, GENSET, FUEL_CELL})


def label(mix: Any) -> str:
    return MIXES[mix]["label"] if mix in MIXES else str(mix)


def mix_problems(raw: Any) -> list[str]:
    """Why ``raw`` is not a mix id (empty when it is)."""
    if isinstance(raw, str) and raw in MIXES:
        return []
    return [f"candidate_mix must be one of {', '.join(MIXES)}"]


def validate_overrides(raw: Any) -> dict:
    """A mix fork's override block: ``{candidate_mix: <mix>}`` and nothing
    else. Raises BundleError naming every problem."""
    problems = B.override_problems(raw, None, (B.CANDIDATE_MIX,))
    if isinstance(raw, Mapping) and B.CANDIDATE_MIX not in raw:
        problems.append("candidate_mix is required")
    if problems:
        raise B.BundleError("mix_overrides_invalid", "; ".join(problems))
    return {B.CANDIDATE_MIX: raw[B.CANDIDATE_MIX]}


def check_forks(raw: Any) -> list[dict]:
    """The forks to make: one per mix in ``DEFAULT_MIXES`` when ``raw`` is
    None, else ``raw`` as a list of at least ``MIN_FORKS`` distinct mix ids."""
    if raw is None:
        return [{B.CANDIDATE_MIX: m} for m in DEFAULT_MIXES]
    if not isinstance(raw, list) or len(raw) < MIN_FORKS or len(raw) > len(MIXES):
        raise B.BundleError(
            "mix_comparison_fork_count",
            f"a mix comparison has {MIN_FORKS} to {len(MIXES)} mixes",
        )
    problems = [f"mix {i}: {p}" for i, m in enumerate(raw, 1) for p in mix_problems(m)]
    if problems:
        raise B.BundleError("mix_overrides_invalid", "; ".join(problems))
    if len(set(raw)) != len(raw):
        raise B.BundleError(
            "mix_comparison_forks_not_distinct", "the forks must hold different mixes"
        )
    return [{B.CANDIDATE_MIX: m} for m in raw]


#: What to turn on so a mix is offered, in the user's words.
_CANDIDATE_HINT = {
    SCGT_HEAVY: "a simple-cycle gas turbine or genset",
    CC_BESS: "a combined-cycle gas turbine (CCGT)",
    FC_PV_BESS: "a fuel cell",
}

_WHERE_CANDIDATES = "to the network as a unit that the plan may build (for a data centre, turn it on under “Backup and power”)"


def forks_for(raw: Any, have: list[str] | None) -> list[dict]:
    """``check_forks``, then held against the mixes the base offers
    (``offered`` on its saved network; None when it has none, which the forks
    refuse by name when they run). Without a list, the forks are the offered
    mixes in ``DEFAULT_MIXES`` order; fewer than ``MIN_FORKS`` is refused
    naming the candidates to turn on. A named mix that is not offered is
    refused by name."""
    if have is None:
        return check_forks(raw)
    if raw is None:
        picked = [m for m in DEFAULT_MIXES if m in have]
        if len(picked) < MIN_FORKS:
            missing = [_CANDIDATE_HINT[m] for m in DEFAULT_MIXES if m not in have]
            raise B.BundleError(
                "mix_comparison_too_few_offered",
                f"Only {len(picked)} of the candidate mixes can be compared on this project; "
                f"a comparison needs {MIN_FORKS}. Add "
                + " or ".join(missing)
                + f" {_WHERE_CANDIDATES}, then make the comparison again.",
                409,
            )
        return check_forks(picked)
    forks = check_forks(raw)
    absent = [f[B.CANDIDATE_MIX] for f in forks if f[B.CANDIDATE_MIX] not in have]
    if absent:
        raise B.BundleError(
            "mix_not_offered",
            "; ".join(
                f"the {label(m)} mix has nothing of its own to build: add "
                f"{_CANDIDATE_HINT[m]} {_WHERE_CANDIDATES}"
                for m in absent
            ),
            409,
        )
    return forks


def offered_on_disk(base_dir) -> list[str] | None:
    """``offered`` on the base's saved network; None when it has none."""
    import pathlib

    import pypsa

    path = pathlib.Path(base_dir) / "network.nc"
    if not path.exists():
        return None
    from services.pypsa_service import PyPSAService

    with PyPSAService.get_netcdf_io_lock():
        n = pypsa.Network(str(path))
    return offered(n)


# ── classes and the hold ──────────────────────────────────────────────────


def _text(v: Any) -> str:
    return "" if v is None or (isinstance(v, float) and math.isnan(v)) else str(v)


def class_of(component: str, row: Mapping) -> str | None:
    """The asset's class from what it is (module docstring), None when it
    has none."""
    tech = _text(row.get(TECHNOLOGY)).strip()
    if tech:
        return TECHNOLOGY_CLASS.get(tech)
    return CARRIER_CLASS.get((component, _text(row.get("carrier"))))


def _kept_by_role(n) -> set[tuple[str, str]]:
    """The load-side smoothing batteries (issue 19 stage 4), by role: the
    StorageUnits that take the smoothing schedule, and the split Stores whose
    role is load-side, with their charger and discharger Links."""
    from services.solver import bess_roles

    try:
        kept = {("StorageUnit", s) for s in bess_roles.scheduled(n)}
    except (KeyError, ValueError) as exc:  # a role that is not one, by name
        raise B.BundleError("mix_role_refused", str(exc)) from exc
    for s in n.stores.index:
        try:
            role = bess_roles.store_role(n.stores, s)
        except (bess_roles.StoreRoleError, ValueError) as exc:  # as the StorageUnits
            raise B.BundleError("mix_role_refused", str(exc)) from exc
        if bess_roles.SMOOTHING in bess_roles.constraint_sets(
            role
        ) and not bess_roles.hourly_credit(role):
            kept.add(("Store", s))
            kept |= {("Link", lk) for lk in _store_links(n, s)}
    return kept


def _store_links(n, store: str) -> list[str]:
    """A Store's own charger and discharger: the Links its split-storage tags
    name (``split_storage.STORE_COLUMNS``), else the battery charger and
    discharger Links at its bus. Never any other Link on that bus: an
    electrolyser or a fuel cell there is an asset of its own."""
    links = n.links
    if links.empty:
        return []
    stores = n.stores
    tagged = [
        str(stores.at[store, col])
        for col in ("charger", "discharger")
        if col in stores.columns
        and isinstance(stores.at[store, col], str)
        and stores.at[store, col]
    ]
    if tagged:
        return [lk for lk in tagged if lk in links.index]
    bus = stores.at[store, "bus"]
    at = ((links["bus0"] == bus) | (links["bus1"] == bus)) & links["carrier"].isin(
        ("battery charger", "battery discharger")
    )
    return list(links.index[at])


#: How a candidate a mix removed reads wherever it is named (GK A R2, R4).
NOT_BUILT = "not built in this mix"
#: ``n.meta`` key holding the (class, name) pairs ``apply_mix`` removed, so a
#: reader of the fork's copy exempts exactly those names (GK A R2).
REMOVED_META = "mix_removed"
#: ``{supply: asset}``: a removed fuel supply and the asset it fed (GK A (65)
#: A1b); never labelled ``NOT_BUILT``, since a supply may be built.
REMOVED_WITH = "mix_removed_with"
#: Bus carriers that carry electricity: a Generator there is never swept.
_ELECTRIC = frozenset({"", "AC", "DC"})

_ONE_PORTS = (
    ("Generator", "generators"),
    ("Load", "loads"),
    ("StorageUnit", "storage_units"),
    ("Store", "stores"),
    ("ShuntImpedance", "shunt_impedances"),
)
_BRANCHES = (("Link", "links"), ("Line", "lines"), ("Transformer", "transformers"))


def removed_names(n) -> frozenset[str]:
    """The names ``apply_mix`` removed from this copy (``REMOVED_META``);
    empty on any other network. A reader that checks names against the
    network exempts exactly these and reads them as ``NOT_BUILT``."""
    meta = getattr(n, "meta", None) or {}
    return frozenset(str(p[1]) for p in meta.get(REMOVED_META, ()))


#: The sidecars beside a fork's network that name assets (GK A R2).
NAMING_SIDECARS = (
    "island_config.json",
    "adequacy_common_cause.json",
    "adequacy_maintenance.json",
)


def _names_in(value: Any, wanted: frozenset[str], found: set[str]) -> None:
    if isinstance(value, str):
        if value in wanted:
            found.add(value)
    elif isinstance(value, Mapping):
        for k, v in value.items():
            _names_in(k, wanted, found)
            _names_in(v, wanted, found)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for v in value:
            _names_in(v, wanted, found)
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        # The solver config is a dataclass (``solver_service.SolverConfig``).
        _names_in(dataclasses.asdict(value), wanted, found)


def removed_with(n) -> dict[str, str]:
    """``{supply: asset}`` for the fuel supplies ``apply_mix`` removed."""
    meta = getattr(n, "meta", None) or {}
    return {str(k): str(v) for k, v in (meta.get(REMOVED_WITH) or {}).items()}


def said(n, names) -> str:
    """How removed ``names`` read: ``"a, b: not built in this mix"``, and a
    fuel supply ``"s: removed with <asset>"`` (GK A (65) A1b)."""
    supplies = removed_with(n)
    names = list(dict.fromkeys(map(str, names)))
    parts = []
    plain = [x for x in names if x not in supplies]
    if plain:
        parts.append(f"{', '.join(plain)}: {NOT_BUILT}")
    for asset in dict.fromkeys(supplies[x] for x in names if x in supplies):
        fed = [x for x in names if supplies.get(x) == asset]
        parts.append(f"{', '.join(fed)}: removed with {asset}")
    return "; ".join(parts)


def named_not_built(n, sources: Mapping[str, Any]) -> list[str]:
    """One run note per source (a settings dict or a sidecar's JSON) that
    names an asset this mix removed: ``"<source> names <names>: not built in
    this mix"``, so no reference is dropped silently (GK A R2). Exact names
    from ``removed_names``, never a pattern."""
    wanted = removed_names(n)
    if not wanted:
        return []
    notes = []
    for source, value in sources.items():
        found: set[str] = set()
        _names_in(value, wanted, found)
        if found:
            notes.append(f"{source} names {said(n, sorted(found))}")
    return notes


def _bus_columns(df) -> list[str]:
    return [
        c for c in df.columns if c == "bus" or (c.startswith("bus") and c[3:].isdigit())
    ]


def _at_bus(n, bus: str) -> list[tuple[str, str]]:
    """Every (class, name) attached to ``bus``."""
    out = []
    for cls, attr in (*_ONE_PORTS, *_BRANCHES):
        df = getattr(n, attr)
        if df.empty:
            continue
        for col in _bus_columns(df):
            out += [(cls, name) for name in df.index[df[col].astype(str) == bus]]
    return out


def _buses_of(n, cls: str, name: str) -> set[str]:
    attr = dict((*_ONE_PORTS, *_BRANCHES))[cls]
    df = getattr(n, attr)
    return {
        str(df.at[name, c])
        for c in _bus_columns(df)
        if isinstance(df.at[name, c], str) and df.at[name, c]
    }


def _built(n, cls: str, name: str) -> bool:
    """Whether ``name`` has something built: a Store's energy, a Link's power."""
    if cls == "Store":
        return float(n.stores.at[name, "e_nom"]) > 0
    if cls == "Link":
        return float(n.links.at[name, "p_nom"]) > 0
    return False


def _orphaned(
    n,
    bus: str,
    left: list[tuple[str, str]],
    kept: set[tuple[str, str]],
    fed: set[str],
) -> bool:
    """Whether what a removal leaves on ``bus`` only served the removed
    assets: Stores with nothing built and fuel supplies, none kept by role.
    A fuel supply is a Generator on a bus that is not electric, from which a
    removed Link drew (``fed``); since nothing else is left on the bus, every
    Link it fed is removed (GK A R1, (65) A1b). Any other Generator, built or
    not, keeps the bus."""
    supply = str(n.buses.at[bus, "carrier"]) not in _ELECTRIC and bus in fed
    for cls, name in left:
        if (cls, name) in kept:
            return False
        if cls == "Store" and not _built(n, cls, name):
            continue
        if cls == "Generator" and supply:
            continue
        return False
    return True


def _remove_whole(
    n, unbuilt: list[tuple[str, str]], kept: set[tuple[str, str]]
) -> list[tuple[str, str]]:
    """Remove each unbuilt held candidate as a whole asset (GK A R1): a Store
    takes its own charger and discharger, and a bus the removed assets leave
    with only unbuilt Stores and supply Generators on it goes with them. What
    a role keeps (M4) or has something built is never swept. The removed
    (class, name) pairs, in removal order, are also kept on
    ``n.meta[REMOVED_META]``."""
    removed: list[tuple[str, str]] = []
    #: bus -> the removed Links that drew from it (bus0), for the supplies.
    drew: dict[str, list[str]] = {}
    with_: dict[str, str] = {}
    todo = list(unbuilt)
    for cls, name in unbuilt:
        if cls == "Store":
            todo += [
                ("Link", lk)
                for lk in _store_links(n, name)
                if ("Link", lk) not in todo
                and ("Link", lk) not in kept
                and not _built(n, "Link", lk)
            ]
    while todo:
        touched: set[str] = set()
        for cls, name in todo:
            touched |= _buses_of(n, cls, name)
            if cls == "Link":
                drew.setdefault(str(n.links.at[name, "bus0"]), []).append(name)
        for cls, name in todo:
            n.remove(cls, name)
            removed.append((cls, name))
        todo = []
        for bus in sorted(touched):
            if bus not in n.buses.index:
                continue
            left = _at_bus(n, bus)
            if not left:
                n.remove("Bus", bus)
                removed.append(("Bus", bus))
            elif _orphaned(n, bus, left, kept, set(drew)):
                # Only the removed assets used them: they go next pass, and
                # their bus with them.
                todo += [p for p in left if p not in todo]
                for cls, name in left:
                    if cls == "Generator":
                        with_[name] = ", ".join(drew[bus])
    if removed:
        n.meta = {
            **(n.meta or {}),
            REMOVED_META: [list(p) for p in removed],
            **({REMOVED_WITH: with_} if with_ else {}),
        }
    return removed


def apply_mix(n, mix: str) -> list[str]:
    """Hold, on ``n`` (a private copy), every extendable asset the mix may not
    build (module docstring); the run notes. Raises BundleError for a mix id
    that is not one, or a minimum build above the built size."""
    if mix not in MIXES:
        raise B.BundleError("mix_overrides_invalid", mix_problems(mix)[0])
    allowed = MIXES[mix]["classes"]
    if allowed is None:
        return [f"mix {label(mix)}: every candidate may be built"]
    kept = _kept_by_role(n)
    hold: list[tuple[str, str]] = []
    unknown: list[str] = []
    diesel: list[str] = []
    for cls, attr, size, flag, low, _high in _FRAMES:
        df = getattr(n, attr)
        if df.empty or flag not in df.columns:
            continue
        for name in df.index[df[flag].astype(bool)]:
            if (cls, name) in kept:
                continue
            got = class_of(cls, df.loc[name])
            if got is not None and got in allowed:
                continue
            hold.append((cls, name))
            if got is None:
                unknown.append(name)
            elif got == DIESEL_GENSET:
                diesel.append(name)
    # A held battery Store holds its charger and discharger too (M2).
    for cls, name in list(hold):
        if cls == "Store":
            for lk in _store_links(n, name):
                if (
                    ("Link", lk) not in hold
                    and ("Link", lk) not in kept
                    and bool(n.links.at[lk, "p_nom_extendable"])
                ):
                    hold.append(("Link", lk))
    frames = {c: (a, s, f, lo, hi) for c, a, s, f, lo, hi in _FRAMES}
    refused = []
    for cls, name in hold:
        attr, size, _flag, low, _high = frames[cls]
        df = getattr(n, attr)
        built = float(df.at[name, size])
        floor = float(df.at[name, low]) if low in df.columns else 0.0
        if floor > built:
            refused.append(f"'{name}' (minimum {floor:g}, built {built:g})")
    if refused:
        raise B.BundleError(
            "mix_hold_refused",
            f"The {label(mix)} mix cannot hold "
            + ", ".join(refused)
            + ": a minimum build is above what is built. Lower the minimum or pick another mix.",
        )
    unbuilt: list[tuple[str, str]] = []
    for cls, name in hold:
        attr, size, flag, _low, _high = frames[cls]
        df = getattr(n, attr)
        if float(df.at[name, size]) > 0:
            df.at[name, flag] = False
        else:
            # Nothing built: validation refuses both a fixed asset at 0 and an
            # extendable one capped at 0, so the private copy drops it.
            unbuilt.append((cls, name))
    removed = _remove_whole(n, unbuilt, kept)
    gone = {name for _, name in removed}
    fixed = [name for _, name in hold if name not in gone]
    notes = [
        f"mix {label(mix)}: held at their built size: {', '.join(fixed) or 'none'}"
    ]
    supplies = removed_with(n)
    plain = [name for cls, name in removed if cls != "Bus" and name not in supplies]
    if plain:
        notes.append(f"mix {label(mix)}: {NOT_BUILT}: {', '.join(plain)}")
    for asset in dict.fromkeys(supplies.values()):
        fed = [x for x, a in supplies.items() if a == asset]
        notes.append(f"mix {label(mix)}: removed with {asset}: {', '.join(fed)}")
    if unknown:
        notes.append(
            f"mix {label(mix)}: held, no technology class: {', '.join(unknown)}"
        )
    if diesel:
        notes.append(
            f"mix {label(mix)}: {', '.join(diesel)}: a diesel genset is in no "
            "restricted mix (the gensets of the gas simple-cycle mix are gas gensets)"
        )
    return notes


#: The ledger row pinning a mix fork's class assignment (GK A A4).
CLASSES_KEY = "scenario/mix_classes"
_CLASSES_CACHE: dict[tuple, str] = {}


def class_assignment(n) -> dict[str, str | None]:
    """``{"<class>:<name>": class}`` over ``n``'s extendable candidates: what
    a mix holds or builds is decided by these, so a fork pins them."""
    out: dict[str, str | None] = {}
    for cls, attr, _size, flag, _low, _high in _FRAMES:
        df = getattr(n, attr)
        if df.empty or flag not in df.columns:
            continue
        for name in df.index[df[flag].astype(bool)]:
            out[f"{cls}:{name}"] = class_of(cls, df.loc[name])
    return out


def classes_row(project_dir) -> tuple[dict | None, str | None]:
    """(row, problem): the ledger row pinning a mix fork's class assignment
    on its saved network, the one a run loads (``ic_sensitivity._load_saved``).
    ``eh_technology`` stays out of the network fingerprint (M1c), so an edit
    to it moves this row instead, and the fork's records read out of date
    (GK A A4). Cached on the saved file's size and time."""
    import pathlib

    import pypsa

    from harness.guards import fingerprint
    from services.pypsa_service import PyPSAService

    path = pathlib.Path(project_dir) / "network.nc"
    try:
        st = path.stat()
    except OSError:
        return None, "the mix fork has no saved network"
    key = (str(path), st.st_mtime_ns, st.st_size)
    value = _CLASSES_CACHE.get(key)
    if value is None:
        try:
            with PyPSAService.get_netcdf_io_lock():
                n = pypsa.Network(str(path))
        except Exception as exc:  # noqa: BLE001 - named, never read as fresh
            return None, f"the mix fork's saved network cannot be read: {exc}"
        value = fingerprint(class_assignment(n))
        _CLASSES_CACHE.clear()  # one entry per fork read; never grows
        _CLASSES_CACHE[key] = value
    return {
        "key": CLASSES_KEY,
        "item": "Candidate technology classes",
        "value": value,
        "source": "eh_technology and carrier",
        "provenance": "user",
    }, None


def offered(n) -> list[str]:
    """The mixes ``n`` can compare, in ``MIXES`` order: ``free`` always, and a
    restricted mix when ``n`` holds an extendable candidate of one of its
    firm classes (``FIRM_CLASSES``). A candidate capped at a maximum of 0
    is not on offer (GK A F2a-1)."""
    have = set()
    for cls, attr, _size, flag, _low, high in _FRAMES:
        df = getattr(n, attr)
        if df.empty or flag not in df.columns:
            continue
        for name in df.index[df[flag].astype(bool)]:
            if high in df.columns and float(df.at[name, high]) <= 0:
                continue
            got = class_of(cls, df.loc[name])
            if got is not None:
                have.add(got)
    return [
        m
        for m, spec in MIXES.items()
        if spec["classes"] is None or spec["classes"] & FIRM_CLASSES & have
    ]


# ── the planned mix's figures ─────────────────────────────────────────────

NOT_RECORDED = "not recorded: the planning table predates the mix figures"
#: A staged design's availability stored before it was worked out per period.
ALL_PERIODS_FIGURE = (
    "out of date: its availability was not worked out for each investment "
    "period. Run this option again."
)
#: The availability of a design with one period and a connection schedule,
#: stored before it counted the schedule.
SCHEDULE_FIGURE = (
    "out of date: an app update corrected the availability, which left out the "
    "connection schedule. Run this option again."
)
#: The availability of a design with a limited connection or feeder, stored
#: before it counted the limit (E4-07).
LIMITS_FIGURE = (
    "out of date: an app update corrected how the reliability diagram counts a "
    "limited connection or feeder. Run this option again."
)
CFE_GRID_ASSUMED = "assumed: the grid counted as not carbon-free"


def _figure(value: float | None, reason: str | None, **extra) -> dict:
    v = value if isinstance(value, (int, float)) and math.isfinite(value) else None
    return {
        "value": v,
        "reason": None if v is not None else (reason or "not a finite number"),
        **extra,
    }


def _co2(n) -> dict:
    from services.adequacy import front

    try:
        t = front._co2(n, [])[0]
    except Exception:  # noqa: BLE001 - a figure, never the run
        t = None
    return _figure(t, "the emissions cannot be read off the solved network")


def _cfe(n, cfg) -> dict:
    from services.results.cfe_score import compute_cfe_score

    try:
        got = compute_cfe_score(n, cfg)
    except Exception:  # noqa: BLE001
        return _figure(None, "the CFE score cannot be computed on this network")
    if got is None:
        return _figure(None, "no commercial set-up: the CFE score needs one")
    periods = list((got.get("per_period") or {}).values())
    if not periods or any(p.get("score") is None for p in periods):
        return _figure(None, "the site load of a period is not established")
    load = sum(float(p["load_mwh"]) for p in periods)
    matched = sum(float(p["matched_mwh"]) for p in periods)
    flags = list(got.get("flags") or [])
    assumed = [CFE_GRID_ASSUMED] if "grid_cfe_share_missing" in flags else []
    return _figure(
        matched / load if load > 0 else None,
        "no site load",
        assumed=assumed,
        flags=flags,
    )


def _availability(n, target: float | None) -> dict:
    from services.adequacy.energization import has_flat_schedule
    from services.adequacy.activity import period_blocks
    from services.adequacy.rbd import (
        PeriodDiagramError,
        has_limited_branch,
        period_rbds,
    )
    from services.study_chain import availability as AV
    from services.study_chain.record import LIMITS_KEY, SCHEDULE_KEY

    counted = {
        **({SCHEDULE_KEY: True} if has_flat_schedule(n) else {}),
        **({LIMITS_KEY: True} if has_limited_branch(n) else {}),
    }
    try:
        m = AV.period_metric(period_rbds(n), target=target)
    except PeriodDiagramError as exc:
        missed = AV.missed_beside_a_gap(exc.models, exc.causes, target)
        if missed is None:
            return _figure(None, f"the planned design has no availability: {exc}")
        labels = [b[0] for b in period_blocks(n.snapshots)]
        return _figure(
            None,
            f"{missed} ({exc})",
            target=target,
            meets_target=False,
            **AV.undrawn_periods(labels, exc.models, exc.causes, target=target),
            **counted,
        )
    except (ValueError, AV.MetricInputError) as exc:
        return _figure(None, f"the planned design has no availability: {exc}")
    except Exception:  # noqa: BLE001 - a figure, never the run
        return _figure(None, "the planned design's availability could not be read")
    return _figure(
        m["availability"],
        None,
        metric=m["metric"],
        value_pct=m["value_pct"],
        lole_hours_per_year=m["lole_hours_per_year"],
        eue_mwh_per_year=m["eue_mwh_per_year"],
        target=m["target"],
        meets_target=m["meets_target"],
        note=m["note"],
        # A staged network's worst period, and every period (STAGED-OUTAGE-1).
        **{k: m[k] for k in ("period", "periods") if k in m},
        **counted,
    )


def planned_figures(n, cfg, target: float | None) -> dict:
    """The planned design's availability, CO2 (t/yr) and CFE share, read off
    the fork's solved network (module docstring)."""
    return {
        "availability": _availability(n, target),
        "co2_t_per_yr": _co2(n),
        "cfe": _cfe(n, cfg),
    }
