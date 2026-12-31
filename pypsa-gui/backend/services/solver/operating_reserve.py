"""Operating reserve (homer-parity 01b): dispatchable headroom held every snapshot.

HOMER's operating reserve: in every time step the dispatchable units hold spare capacity of at least

    required(t) = a·load(t) + b·PV(t) + c·wind(t)

with ``a``, ``b``, ``c`` the shares in `SolverConfig` (``reserve_share_load``, ``reserve_share_pv``,
``reserve_share_wind``, 0–1; all None or 0 is off and adds nothing). One LP row per snapshot, ``ROW``:

    Σ_g headroom_g(t) + Σ_s r_s(t) ≥ required(t)

- ``load(t)``: the electrical Loads' p_set as the LP reads it (`renewable_fraction._load_mw`, 01a R4).
- ``PV(t)``, ``wind(t)``: the dispatched output p(t) of the solar and wind Generators on electrical buses (HOMER's
  "% of output"; GK B Q1 (a)), so curtailing them lowers their own reserve need.
- Dispatchable Generators (GK B O3): active, on an electrical bus, sign > 0 and never withdrawing, not a slack
  (VoLL, DSR, lost production) and not variable renewable (solar, PV, wind, run-of-river, wave, tidal); the same
  classification as the renewable fraction (`renewable_fraction.classify`). Their headroom is
  ``p_nom·status(t)·p_max_pu(t) − p(t)`` when committable (an off unit holds none: the reserve can make a genset
  run; for a plant of modules ``p_nom_mod`` in place of ``p_nom``, since its status counts the modules that run), ``p_nom·p_max_pu(t) − p(t)`` otherwise, with ``p_nom`` the LP variable when extendable. A committable and
  extendable unit holds ``h ≤ p_nom·p_max_pu − p`` and ``h ≤ p_nom_max·status·p_max_pu − p`` (linear; it needs a
  finite ``p_nom_max``, and holds none without one, with a warning: 0 in the row and in the result, its output
  not subtracted). On a multi-period network a unit holds headroom only in the periods it is active (build year
  and lifetime, `period_utils.active_assets`).
- What stands behind a grid import (`behind_imports`) is left out altogether: its units and batteries hold no
  reserve for the site, and its loads, solar and wind ask for none.
- StorageUnits on electrical buses whose battery role takes reserve (`bess_roles`: unset, generation-side or
  both; a load-side unit holds none) (GK B Q2 (a), O4): ``r_s(t) ≥ 0`` with
  ``r_s ≤ p_nom·p_max_pu(t) − p_dispatch(t) + p_store(t)`` (the power it could still add, cancelling its charge
  included) and ``r_s ≤ p_store(t) + η_dispatch·(soc(t)/w(t) − η_store·p_store(t))``: cancelling the charge needs
  no stored energy but leaves the step's end short of what that charge would have stored, and the extra discharge
  must come from what is then left at the end of the step, with ``w`` the snapshot's own ``stores`` weighting
  (the one the SoC balance uses). Cancelling x MW of the charge still leaves the step's end ``w·η_store·x``
  short, so also ``w·η_store·r_s ≤ soc(t)`` (GK B F1; the two bounds' minimum is concave, so it stays an LP).
  Written multiplied, it needs no division: at ``w = 0`` or ``η_store = 0`` it reads ``0 ≤ soc`` and bounds
  nothing, and a zero-weight snapshot holds no stored-energy reserve through the first energy bound already. The SoC at the end of the step already nets the planned dispatch, standing loss
  and inflow, so no wrap at the first snapshot is needed and the planned discharge is not counted twice (a
  deliberate change from O4's soc(t−1), which counts it twice). A Store-and-Link battery is not counted; the
  result lists it under ``not_counted``.

Reserve products and deliverability (DC study chain 23). The row above is the **spinning** product (response
``T`` = 10 min, sustained ``D`` = 60 min; ``reserve_spinning_response_min`` and ``reserve_spinning_duration_min``).
``reserve_fast_share`` f in (0, 1] adds the **fast** product (``T`` = 10 s, ``D`` = 10 min; ``reserve_fast_*``),
its own row ``ROW_FAST``: Σ fast holdings ≥ f·required(t). The defaults are assumed (generic engineering; the
SAGC (May 2026) frames a seconds-scale and a 10-minute response) and the result names them as such. Per product:

- A generator with a finite ``ramp_limit_up`` (per unit of p_nom per snapshot, as PyPSA reads it) holds its own
  ``h ≥ 0``, at most its headroom in the forms above and at most what it can ramp within ``T``:
  ``h ≤ (status·)p_nom·ramp_limit_up·T/Δ_t``, ``Δ_t`` the snapshot's own length in minutes (its ``stores``
  weighting, which linked representative days leave at the step length; a weighting of 0 caps nothing there). A ramp limit of 0 holds 0. A unit with no finite ramp limit
  (NaN, inf, unset) delivers its whole headroom within any ``T`` and keeps the aggregate form, so with the fast
  product off and no finite ramp limit the LP is master's, byte for byte (GK A R4).
- A battery holds its own ``r ≥ 0`` per product in the three forms above, and also
  ``D·r − min(D, w(t))·p_store(t) ≤ η_dispatch·soc(t)``: what it holds can be sustained over the product's
  duration. A cancelled charge draws no stored energy but lasts only through the planned charge's own step, so it
  is credited for at most ``min(D, w(t))`` hours; the rest comes from the end-of-step SoC. A battery that is not
  charging holds at most ``η_d·soc/D``. The row is added only when some step is shorter than ``D``; otherwise the
  step-energy row implies it. Its role applies to both products alike (`bess_roles`).
- Nesting: fast ⊂ spinning. A MW delivered within 10 s is also delivered within 10 min, so one MW of headroom
  counts in both rows; the fast row asks that f of the requirement be fast, not that it be held twice. A
  battery's own fast holding is at most its spinning holding (``r_fast ≤ r_spin``, row ``…-within-spinning``), so
  its fast MW draw on the same SoC as its spinning MW and are sustained the spinning duration, as `scuc`'s
  ``fast_j ≤ r_j`` has them; without it the two sustain rows would each count the whole SoC.
- N-1 (`scuc`, chain 22): the contingency row adds the spinning requirement R(t) on top of the loss, and the fast
  requirement f·R(t) ≤ R(t) is a part of that R(t), so it is not added again. The rows are exact in aggregate:
  any holding that meets Σ_{j≠k} r_j ≥ loss_k + R, the fast row and the spinning row splits per unit into a loss
  part and a reserve part whose fast MW lie in the reserve part (a unit's fast holding is within what it can
  respond within ``scuc_response_min``, which `scuc` enforces as ``fast_j ≤ r_j`` for every unit holding its own
  fast variable: a battery's fast holding then also lasts the spinning duration), so a MW never covers both the
  loss and the fast need. The fast row is pre-contingency, like the spinning row; the contingency response is the spinning-time
  (``scuc_response_min``) response, not the fast product.

Rolling and myopic windows are per snapshot as well, so the rows are the same on every path (O8). Binding (O2)
is read from the solved values only, by slack: held − required ≤ 1e-6·required + 1e-6 MW, the same rule on an
LP and a MILP (a committable unit makes the solve a MILP, whose duals are absent or from a fixed relaxation).
"""

from __future__ import annotations

import functools
import math
from typing import Any, NamedTuple

import numpy as np
import pandas as pd
import xarray as xr

from services.carrier_kind import unknown_bus_carriers
from services.period_utils import active_assets
from services.results.carrier_kpis import _without_hydrogen_words
from services.solver.renewable_fraction import (
    _electrical_buses,
    reads_other_buses,
    target_of,
    _load_mw,
    _withdrawing_generators,
    classify,
)
from services.solver.bess_roles import RESERVE, takes
from services.solver import module_shares, module_stages
from services.solver.runtime import _safe_log

ROW = "operating_reserve"
LABEL = "Operating reserve"
#: ``generators_t`` tables of a solve, one per product: the MW that the modules of a plant could add in time, where
#: a start, stop or ramp limit holds some of them lower than the others.
READY = "eh_modules_ready_mw"
SHARES = ("reserve_share_load", "reserve_share_pv", "reserve_share_wind")
_AUX = "operating_reserve-StorageUnit-r"
_AUX_G = "operating_reserve-Generator-h"
# Substrings, like the renewable KPI's carrier match (`carrier_kpis._RENEWABLE_KW`), on the same normalised name.
_PV_KW = ("solar", "pv")
_WIND_KW = ("wind",)
_VRE_KW = _PV_KW + _WIND_KW + ("ror", "run-of-river", "run of river", "wave", "tidal")
_REL, _ABS = 1e-6, 1e-6


def shares_of(cfg: Any) -> tuple[float, float, float] | None:
    """(a, b, c) when any share is on, else None. A missing, None, non-finite or 0 share is 0."""
    out = []
    for k in SHARES:
        v = cfg.get(k) if isinstance(cfg, dict) else getattr(cfg, k, None)
        try:
            f = float(v) if v is not None else 0.0
        except (TypeError, ValueError):
            f = 0.0
        out.append(f if math.isfinite(f) else 0.0)
    return tuple(out) if any(out) else None  # type: ignore[return-value]


# ── products (DC study chain 23) ────────────────────────────────────────────

SPINNING, FAST = "spinning", "fast"
# Assumed defaults (generic engineering; the SAGC (May 2026) frames a fast and a 10-minute response): spinning
# responds within 10 min and is sustained 60 min (until replacement reserve takes over); fast responds within
# 10 s and is sustained 10 min (until spinning has arrived). Each is editable.
SPIN_RESPONSE_MIN, SPIN_DURATION_MIN = 10.0, 60.0
FAST_RESPONSE_S, FAST_DURATION_MIN = 10.0, 10.0
PRODUCT_FIELDS = (
    "reserve_fast_share",
    "reserve_fast_response_s",
    "reserve_fast_duration_min",
    "reserve_spinning_response_min",
    "reserve_spinning_duration_min",
)
ROW_FAST = f"{ROW}-fast"
# The fast product's own per-unit variables (ramped generators, batteries); `scuc` links them to its responses.
FAST_RAMPED = f"{ROW_FAST}-Generator-ramped"
FAST_STORAGE = f"{ROW_FAST}-StorageUnit-r"


class Product(NamedTuple):
    key: str  # SPINNING or FAST
    share: float  # of the requirement R(t); spinning is R itself
    response_min: float  # T: the ramp window
    duration_h: float  # D: how long the reserve is sustained
    assumed: tuple[
        str, ...
    ]  # "response_s", "duration_min": the ones left at their default
    row: str  # the requirement row
    tag: str  # "" for spinning (master's names), "-fast" otherwise


def _read(cfg: Any, key: str) -> Any:
    return cfg.get(key) if isinstance(cfg, dict) else getattr(cfg, key, None)


def _positive(cfg: Any, key: str) -> float | None:
    """The setting when a positive finite number, else None (the default applies; the schema and
    `reliability_goal.invalid_goal_fields` refuse a bad one)."""
    v = _read(cfg, key)
    try:
        f = float(v) if v is not None and not isinstance(v, bool) else None
    except (TypeError, ValueError):
        return None
    return f if f is not None and math.isfinite(f) and f > 0 else None


def products_of(cfg: Any) -> list[Product]:
    """[spinning] or [spinning, fast]: fast only when ``reserve_fast_share`` is a share in (0, 1]."""
    cfg = cfg or {}
    t, d = (_positive(cfg, k) for k in PRODUCT_FIELDS[3:5])
    out = [
        Product(
            SPINNING,
            1.0,
            SPIN_RESPONSE_MIN if t is None else t,
            (SPIN_DURATION_MIN if d is None else d) / 60.0,
            tuple(k for k, v in (("response_s", t), ("duration_min", d)) if v is None),
            ROW,
            "",
        )
    ]
    f = _positive(cfg, "reserve_fast_share")
    if f is not None and f <= 1:
        t, d = (_positive(cfg, k) for k in PRODUCT_FIELDS[1:3])
        out.append(
            Product(
                FAST,
                f,
                (FAST_RESPONSE_S if t is None else t) / 60.0,
                (FAST_DURATION_MIN if d is None else d) / 60.0,
                tuple(
                    k for k, v in (("response_s", t), ("duration_min", d)) if v is None
                ),
                ROW_FAST,
                "-fast",
            )
        )
    return out


def _ramp_frame(n, sns, names, response_min: float) -> pd.DataFrame:
    """ramp_limit_up(t)·T/Δ_t per unit of p_nom: what a unit can add within the response time, Δ_t the snapshot's
    own length in minutes. NaN where the ramp is not finite or Δ_t ≤ 0 (no cap). The length is the ``stores``
    weighting, the hours a step lasts, as the storage rows read it: linked representative days scale the other
    weightings by the days a day stands for, never this one (`linked_periods`)."""
    ramp = _dense(n, "Generator", "ramp_limit_up", sns, names)
    step = n.snapshot_weightings["stores"].reindex(sns).astype(float) * 60.0
    rf = ramp.mul(response_min / step.where(step > 0, np.nan), axis=0)
    return rf.where(np.isfinite(rf))


def by_module(gens: pd.DataFrame, names) -> pd.Series:
    """{unit: MW of one module} for the on/off units whose size counts in modules: PyPSA's status is then the number of
    modules that run, whatever size the plan chooses (issue 33)."""
    if "p_nom_mod" not in gens.columns or "committable" not in gens.columns:
        return pd.Series(dtype=float)
    g = gens.loc[names]
    size = pd.to_numeric(g["p_nom_mod"], errors="coerce").fillna(0.0)
    return size[g["committable"].fillna(False).astype(bool) & (size > 0)]


def on_size(gens: pd.DataFrame, names) -> pd.Series:
    """What one step of a unit's status stands for, MW: a module where it has them, else the whole unit."""
    size = gens.loc[names, "p_nom"].astype(float)
    size.update(by_module(gens, names))
    return size


def _held_down(n, sns, names, rf):
    """``(plant, its rows' part, what a module can ramp in time in MW)`` where a start or a stop limit holds some of the
    modules down. ``rf`` is what one can ramp in time, p.u. of it."""
    for g, size in by_module(n.generators, names).items():
        x = module_shares.plant(n, "Generator", str(g), math.inf, float(size), sns)
        if x.few is not None:
            cap = xr.DataArray(rf[g].to_numpy(dtype=float) * size, coords=[sns])
            yield str(g), x, cap


def hold_in_time(n, sns, names, held, rf, key: str) -> None:
    """Keep ``held`` to what such modules can add in time. Where the modules are planned one by one, `_write_modules`
    does it, and any other plant can share its output evenly."""
    for g, x, cap in _held_down(n, sns, names, rf):
        module_shares.groups(n.model, f"{key}-{g}", x, held.sel(name=g), cap)


def ramped_units(n, sns, names) -> list[str]:
    """The units with a finite ramp limit at some snapshot: they hold reserve through their own variable."""
    if not names:
        return []
    ramp = _dense(n, "Generator", "ramp_limit_up", sns, names)
    return [g for g in names if np.isfinite(ramp[g].to_numpy()).any()]


def _sustain_bound(
    m, r, pst, soc, eta_d: pd.Series, duration_h: float, w: pd.Series, sus, name: str
) -> None:
    """D·r − min(D, w(t))·p_store(t) ≤ η_d·soc(t): what the battery holds can be sustained over the product's
    duration D. Cancelling the planned charge draws no stored energy, but the plan charges only through its own
    step w(t), so the cancelled charge is credited for at most min(D, w(t)) hours and the rest comes from the
    end-of-step SoC (the same soc(t) the step-energy bound reads, GK B F1; GK A R2 amended)."""
    idx = soc.indexes["snapshot"]
    if (w.reindex(idx).astype(float) >= duration_h).all():
        # Every step lasts at least D: the step-energy row r ≤ (1 − η_d·η_s)·p_store + η_d·soc/w already implies
        # this one (η_d·soc/w ≤ η_d·soc/D and the charge credit is p_store), so no row is added and an hourly
        # LP stays master's (GK A R4).
        return
    eta = xr.DataArray(
        eta_d[sus].to_numpy(dtype=float), dims=["name"], coords={"name": sus}
    )
    credit = xr.DataArray(
        np.minimum(duration_h, w.reindex(idx).astype(float).clip(lower=0.0)).to_numpy(),
        dims=["snapshot"],
        coords={"snapshot": soc.coords["snapshot"]},
    )
    m.add_constraints(r * duration_h - pst * credit - soc * eta <= 0, name=name)


def _carrier(n, g) -> str:
    return _without_hydrogen_words(str(n.generators.at[g, "carrier"]))


def _has(carrier: str, kws) -> bool:
    return any(k in carrier for k in kws)


def most(n, comp: str, name: str, attr: str, *, least=False) -> float:
    """The largest (or least) value ``attr`` takes over the run."""
    c = n.c[comp]
    values = c.dynamic[attr] if attr in c.dynamic else None
    if values is not None and name in values.columns:
        return float(values[name].min() if least else values[name].max())
    return float(c.static.at[name, attr])


def in_service(n, comp: str) -> pd.DataFrame:
    """The rows of ``comp`` that are not switched off."""
    c = n.c[comp]
    return c.static[~c.static.index.isin(c.inactive_assets)]


def grid_imports(links: pd.DataFrame) -> list[str]:
    """The grid-import Links (``eh_role == "grid_import"``), sorted."""
    if "eh_role" not in links.columns:
        return []
    return sorted(
        str(x) for x in links.index[links["eh_role"].astype(str) == "grid_import"]
    )


def behind_imports(n) -> set[str]:
    """The buses whose power reaches the site only through grid imports. What stands there is not the site's: at the
    loss of the import it can't answer, and at any other loss it is bound by the room the import has left. A branch
    counts as a way round where it is open in every hour and period."""
    links = n.links
    imports = grid_imports(links)
    if not imports:
        return set()

    def joined(always: bool) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for comp in ("Line", "Transformer", "Link"):
            df = in_service(n, comp)
            if always:
                for p in n.investment_periods:
                    df = df[active_assets(n, comp, p).reindex(df.index)]
            for x in df.index.difference(imports) if comp == "Link" else df.index:
                a, b = str(df.at[x, "bus0"]), str(df.at[x, "bus1"])
                if comp != "Link" or most(n, "Link", x, "p_max_pu", least=always) > 0:
                    out.setdefault(a, set()).add(b)
                if (
                    comp != "Link"
                    or most(n, "Link", x, "p_min_pu", least=not always) < 0
                ):
                    out.setdefault(b, set()).add(a)
        return out

    def reached(ways: dict[str, set[str]], bus: str) -> set[str]:
        seen, todo = {bus}, [bus]
        while todo:
            new = ways.get(todo.pop(), set()) - seen
            seen |= new
            todo += new
        return seen

    always, ever = joined(True), joined(False)
    out: set[str] = set()
    for x in imports:  # one that is switched off joins the grid's plants to the site no more than one that is lost
        start, site = str(links.at[x, "bus0"]), str(links.at[x, "bus1"])
        out |= {b for b in reached(ever, start) if site not in reached(always, b)}
    return out


def reserve_changed(n, cfg) -> bool:
    """Whether a run before issue 34 held its reserve on other parts (`solve_rules`): another list of electric buses,
    or what stands behind a grid import, which counted."""
    from services.solver import scuc

    cover = scuc.enabled(cfg)
    if not cover and shares_of(cfg) is None:
        return target_of(cfg) is not None and reads_other_buses(n)
    if reads_other_buses(n) or _counted(n, set()) != assets(n):
        return True
    gens = in_service(n, "Generator")
    far = gens[gens["bus"].astype(str).isin(behind_imports(n))]
    return cover and bool(far["committable"].any())


def assets(n) -> dict[str, list[str]]:
    """Which assets the reserve reads (see the module docstring)."""
    return _counted(n, behind_imports(n))


def _counted(n, behind: set[str]) -> dict[str, list[str]]:
    cls = classify(n)
    gens = n.generators
    elec = _electrical_buses(n) - behind
    sign = gens["sign"] if "sign" in gens.columns else pd.Series(1.0, index=gens.index)
    withdraw = set(_withdrawing_generators(n)) | set(cls["injecting_generators"])
    dispatchable = [
        g
        for g in cls["nonren_generators"] + cls["renewable_generators"]
        if float(sign[g]) > 0
        and str(gens.at[g, "bus"]) in elec
        and g not in withdraw
        and not _has(_carrier(n, g), _VRE_KW)
    ]
    vre = [
        g
        for g in cls["renewable_generators"]
        if g not in withdraw and str(gens.at[g, "bus"]) not in behind
    ]
    su = n.storage_units
    stores = n.stores
    return {
        "dispatchable": sorted(dispatchable),
        "pv": sorted(g for g in vre if _has(_carrier(n, g), _PV_KW)),
        "wind": sorted(
            g
            for g in vre
            if _has(_carrier(n, g), _WIND_KW) and not _has(_carrier(n, g), _PV_KW)
        ),
        # A load-side battery (DC chain 04) holds its headroom for smoothing and ride-through.
        "storage_units": sorted(
            s for s in su.index if str(su.at[s, "bus"]) in elec and takes(n, s, RESERVE)
        ),
        "not_counted": sorted(
            s
            for s in stores.index
            if str(stores.at[s, "bus"]) not in elec
            and _feeds_elec(n, str(stores.at[s, "bus"]), elec)
        ),
        "loads": [l for l in cls["loads"] if str(n.loads.at[l, "bus"]) not in behind],
    }


def _on(n, comp: str, names) -> list[str]:
    """Those of ``names`` that are not switched off."""
    return [str(x) for x in in_service(n, comp).index.intersection(names)]


def nothing_holds(n) -> str | None:
    """Why nothing on the site can hold a reserve or answer a loss, with what to do; None where something can."""
    from services.solver.scuc import supply_links

    sel = assets(n)
    if _on(n, "Generator", sel["dispatchable"]) or _on(
        n, "StorageUnit", sel["storage_units"]
    ):
        return None
    gens = in_service(n, "Generator")
    stands = {
        str(gens.at[g, "bus"]) for g in gens.index if not _has(_carrier(n, g), _VRE_KW)
    }
    stands |= set(in_service(n, "StorageUnit")["bus"].astype(str))
    stands -= behind_imports(n)
    unknown = [
        f"“{b}” (carrier “{carrier}”)"
        for carrier, buses in unknown_bus_carriers(n).items()
        for b in buses
        if b in stands
    ]
    if len(unknown) == 1:
        return (
            f"the app doesn't know what bus {unknown[0]} carries, so the units there don't count. If it carries "
            "electricity, set its carrier to AC. If not, set it to what it carries, for example gas."
        )
    if unknown:
        more = f", and {len(unknown) - 3} more" if len(unknown) > 3 else ""
        return (
            f"the app doesn't know what the buses {', '.join(unknown[:3])}{more} carry, so the units there don't "
            "count. If they carry electricity, set their carrier to AC. If not, set it to what they carry, for "
            "example gas."
        )
    out = []
    if supply_links(n) or _on(n, "Store", sel["not_counted"]):
        out.append(
            "units built as links and batteries built as stores don't count here"
        )
    # What is left there after the checks above: batteries whose role takes no reserve.
    at = in_service(n, "StorageUnit")["bus"].astype(str)
    load_side = at.isin(_electrical_buses(n) - behind_imports(n)).any()
    if load_side:
        out.append(
            "a battery on the load side (smoothing, ride-through) holds no reserve"
        )
    if out:
        role = " or give the battery another role" if load_side else ""
        return (
            f"{', and '.join(out)}. No other unit that can be controlled and no other battery is in service on the "
            f"site's own electric buses. Add one as a generator or a storage unit{role}, or switch this setting off."
        )
    return (
        "no unit that can be controlled and no battery is in service on the site's own electric buses. "
        "Add one or switch one on, or switch this setting off."
    )


def refusal(n, cfg) -> str | None:
    """`nothing_holds` for a run that has the rows: a power flow enforces nothing, so a setting left on must not stop
    it. A battery role the app doesn't know is left to the run, which names it."""
    if (_read(cfg, "mode") or "lopf") != "lopf":
        return None
    try:
        return nothing_holds(n)
    except ValueError:
        return None


def issues(n, cfg) -> list[tuple[str, str, str, str]]:
    """``(severity, code, name, message)`` for the preflight."""
    shares = shares_of(cfg)
    if shares is None:
        return []
    if (why := refusal(n, cfg)) is None:
        return []
    sel = assets(n)
    asks = zip(shares, ("loads", "pv", "wind"), strict=True)
    comps = {"loads": "Load", "pv": "Generator", "wind": "Generator"}
    if not any(share and _on(n, comps[part], sel[part]) for share, part in asks):
        return []
    return [("error", "reserve_nothing_holds_it", "", f"{LABEL}: {why}")]


def _feeds_elec(n, bus: str, elec: set[str]) -> bool:
    links = n.links
    if not len(links):
        return False
    return bool(
        (
            (links["bus0"].astype(str) == bus) & links["bus1"].astype(str).isin(elec)
        ).any()
    )


def _active(n, comp: str, sns, names) -> pd.DataFrame:
    """1.0 where the asset is in service at the snapshot: its period's `active_assets` on a multi-period
    network (build year and lifetime), the static ``active`` flag otherwise."""
    if not names:
        return pd.DataFrame(index=sns)
    if isinstance(sns, pd.MultiIndex):
        periods = sns.get_level_values(0)
        rows = np.zeros((len(sns), len(names)))
        for P in pd.unique(periods):
            act = active_assets(n, comp, P).reindex(names).fillna(False)
            rows[np.asarray(periods == P)] = act.to_numpy(dtype=float)
        return pd.DataFrame(rows, index=sns, columns=names)
    act = n.get_active_assets(comp).reindex(names).fillna(False).astype(float)
    return pd.DataFrame(
        np.tile(act.to_numpy(), (len(sns), 1)), index=sns, columns=names
    )


def _dense(n, comp: str, attr: str, sns, names) -> pd.DataFrame:
    if not names:
        return pd.DataFrame(index=sns)
    return n.get_switchable_as_dense(comp, attr, sns)[names].astype(float)


def _avail(n, comp: str, sns, names) -> pd.DataFrame:
    """p_max_pu(t) × in service(t): the share of p_nom a unit can run at."""
    return _dense(n, comp, "p_max_pu", sns, names) * _active(n, comp, sns, names)


def _wrap_with_operating_reserve(network, user_fn, cfg, log_queue=None):
    """Chain the per-snapshot reserve rows after ``user_fn``; ``user_fn`` unchanged when the reserve is off."""
    results = {} if network is None else network.generators_t
    for attr in [k for k in results if k.startswith(READY)]:
        del results[attr]  # no record of an earlier run
    shares = shares_of(cfg)
    if shares is None:
        return user_fn

    def wrapped(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        add_rows(n, snapshots, shares, log_queue, products)

    products = products_of(cfg)
    return wrapped


def add_rows(n, snapshots, shares, log_queue=None, products=None) -> None:
    a, b, c = shares
    products = products or products_of({})
    m = n.model
    sel = assets(n)
    gvar = m.variables["Generator-p"] if "Generator-p" in m.variables else None
    svar = (
        m.variables["StorageUnit-p_dispatch"]
        if "StorageUnit-p_dispatch" in m.variables
        else None
    )
    ref = gvar if gvar is not None else svar
    if ref is None:
        _safe_log(
            log_queue,
            f"{LABEL}: no Generator or StorageUnit in the LP; no row ({ROW}) added.",
        )
        return
    coord = ref.coords["snapshot"]
    # Every right-hand side is built on the LP's own snapshot coordinate, by label (never by position).
    sns = coord.to_index()

    def da(frame: pd.DataFrame, names):
        return xr.DataArray(
            frame[names].to_numpy(dtype=float),
            dims=["snapshot", "name"],
            coords={"snapshot": coord, "name": names},
        )

    def names_in(var, wanted):
        return [x for x in wanted if var is not None and x in var.indexes["name"]]

    gens = n.generators
    stat = (
        m.variables["Generator-status"] if "Generator-status" in m.variables else None
    )
    gext = m.variables["Generator-p_nom"] if "Generator-p_nom" in m.variables else None
    every = names_in(gvar, sel["dispatchable"])
    # A committable and extendable unit without a finite p_nom_max holds none: it stays on the plain path below.
    # One that counts in modules is not sized by its p_nom here: its modules that run decide.
    ext_all = set(names_in(gext, every)) - set(by_module(gens, every).index)
    no_max = {
        g
        for g in names_in(stat, every)
        if g in ext_all and not math.isfinite(float(gens.at[g, "p_nom_max"]))
    }
    # A unit with a finite ramp limit holds reserve through its own variable per product (chain 23); every other
    # unit keeps the aggregate form, so with no finite ramp the rows are master's.
    ramped = [g for g in ramped_units(n, sns, every) if g not in no_max]
    disp = [g for g in every if g not in set(ramped)]
    committed = names_in(stat, disp)
    extendable = [g for g in disp if g in ext_all and g not in committed]
    both = [g for g in committed if g in ext_all]
    committed = [g for g in committed if g not in both]
    fixed = [
        g for g in disp if g not in committed and g not in extendable and g not in both
    ]
    avail = _avail(n, "Generator", sns, disp)

    lhs = 0
    const = pd.Series(0.0, index=sns)
    if committed:
        cap = avail[committed].mul(on_size(gens, committed))
        lhs = lhs + (stat.sel(name=committed) * da(cap, committed)).sum("name")
    if extendable:
        lhs = lhs + (gext.sel(name=extendable) * da(avail, extendable)).sum("name")
    if fixed:
        const += avail[fixed].mul(gens.loc[fixed, "p_nom"]).sum(axis=1)
    if disp:
        lhs = lhs - gvar.sel(name=disp).sum("name")
    if both:
        big = gens.loc[both, "p_nom_max"].astype(float)
        bounded = [g for g in both if math.isfinite(big[g])]
        if len(bounded) < len(both):
            _safe_log(
                log_queue,
                f"{LABEL}: WARNING committable and extendable generator(s) "
                + ", ".join(g for g in both if g not in bounded)
                + " have no finite p_nom_max, so they hold no reserve here.",
            )
            # Holding none is 0, not −p: their output is added back to the −Σp above.
            lhs = lhs + gvar.sel(name=[g for g in both if g not in bounded]).sum("name")
        if bounded:
            h = m.add_variables(
                coords=[sns, pd.Index(bounded, name="name")], name=_AUX_G
            )
            pb = gvar.sel(name=bounded)
            m.add_constraints(
                h + pb - gext.sel(name=bounded) * da(avail, bounded) <= 0,
                name=f"{_AUX_G}-capacity",
            )
            m.add_constraints(
                h
                + pb
                - stat.sel(name=bounded) * da(avail[bounded].mul(big[bounded]), bounded)
                <= 0,
                name=f"{_AUX_G}-status",
            )
            # The p term of these units is inside h, so it is added back to the −Σp above.
            lhs = lhs + h.sum("name") + pb.sum("name")

    # Per product: the plain headroom above (it delivers in full: no ramp limit), plus each ramped unit's and
    # each battery's own deliverable reserve.
    held = {pr.key: lhs for pr in products}
    for pr in products:
        if ramped:
            held[pr.key] = held[pr.key] + _ramped_rows(
                n, m, sns, ramped, pr, gvar, stat, gext, da
            ).sum("name")

    sus = names_in(svar, sel["storage_units"])
    if sus:
        su = n.storage_units
        pdis = svar.sel(name=sus)
        pst = m.variables["StorageUnit-p_store"].sel(name=sus)
        soc = m.variables["StorageUnit-state_of_charge"].sel(name=sus)
        su_avail = _avail(n, "StorageUnit", sns, sus)
        sext = (
            m.variables["StorageUnit-p_nom"]
            if "StorageUnit-p_nom" in m.variables
            else None
        )
        ext = names_in(sext, sus)
        fix = [s for s in sus if s not in ext]
        w = n.snapshot_weightings["stores"].reindex(sns).astype(float)
        eta_d = su.loc[sus, "efficiency_dispatch"].astype(float)
        eta_s = su.loc[sus, "efficiency_store"].astype(float)
        soc_coef = pd.DataFrame(
            {s: eta_d[s] / w.where(w > 0, np.inf) for s in sus}, index=sns
        )
        store_coef = pd.DataFrame(
            {s: 1.0 - eta_d[s] * eta_s[s] for s in sus}, index=sns
        )
        cancel_coef = pd.DataFrame({s: w * eta_s[s] for s in sus}, index=sns)
        r_spin = None
        for pr in products:
            aux = _AUX if not pr.tag else FAST_STORAGE
            r = m.add_variables(
                lower=0.0, coords=[sns, pd.Index(sus, name="name")], name=aux
            )
            power = r + pdis - pst
            if fix:
                m.add_constraints(
                    power.sel(name=fix)
                    <= da(su_avail[fix].mul(su.loc[fix, "p_nom"]), fix),
                    name=f"{aux}-power-fixed",
                )
            if ext:
                m.add_constraints(
                    power.sel(name=ext) - sext.sel(name=ext) * da(su_avail, ext) <= 0,
                    name=f"{aux}-power-ext",
                )
            m.add_constraints(
                r - pst * da(store_coef, sus) - soc * da(soc_coef, sus) <= 0,
                name=f"{aux}-energy",
            )
            # Cancelling x MW of charge still leaves the step's end w·η_s·x short: w·η_s·r ≤ soc(t). At
            # w·η_s = 0 the row reads 0 ≤ soc and bounds nothing.
            m.add_constraints(
                r * da(cancel_coef, sus) - soc <= 0,
                name=f"{aux}-energy-cancel",
            )
            _sustain_bound(
                m, r, pst, soc, eta_d, pr.duration_h, w, sus, f"{aux}-duration"
            )
            if r_spin is None:
                r_spin = r
            else:
                # Fast ⊂ spinning on the one SoC: the fast MW are spinning MW, so they are sustained the spinning
                # duration and the SoC is not counted twice (GK A R3; `scuc` adds the same ``fast_j ≤ r_j``).
                m.add_constraints(r - r_spin <= 0, name=f"{aux}-within-spinning")
            held[pr.key] = held[pr.key] + r.sum("name")

    load = _load_mw(n, sel["loads"], sns)
    need = 0
    pv = names_in(gvar, sel["pv"])
    wind = names_in(gvar, sel["wind"])
    if b and pv:
        need = need + b * gvar.sel(name=pv).sum("name")
    if c and wind:
        need = need + c * gvar.sel(name=wind).sum("name")
    for pr in products:
        got = held[pr.key]
        if isinstance(got, int) and isinstance(need, int):
            _safe_log(
                log_queue,
                f"{LABEL}: nothing to hold or to cover; no row ({pr.row}) added.",
            )
            continue
        k = pr.share
        expr = got if isinstance(need, int) else got - (need if k == 1.0 else k * need)
        rhs = (k * a * load - const).reindex(sns)
        m.add_constraints(
            expr
            >= xr.DataArray(
                rhs.to_numpy(), dims=["snapshot"], coords={"snapshot": coord}
            ),
            name=pr.row,
        )
    _safe_log(
        log_queue,
        f"{LABEL} (row {ROW}, one per snapshot): headroom of {len(every)} generator(s) and {len(sus)} storage "
        f"unit(s) ≥ {a:.0%} of load + {b:.0%} of PV + {c:.0%} of wind"
        + (
            f"; not counted: {', '.join(sel['not_counted'])} (a Store battery)"
            if sel["not_counted"]
            else ""
        )
        + "".join(
            f"; {pr.key} reserve (row {pr.row}): {pr.share:.0%} of it, delivered within "
            f"{pr.response_min * 60:g} s and sustained {pr.duration_h * 60:g} min"
            for pr in products
            if pr.tag
        ),
    )


def _ramped_rows(n, m, sns, ramped, pr, gvar, stat, gext, da):
    """One h ≥ 0 per ramped unit and snapshot for product ``pr``: at most its headroom (in the operating reserve's
    forms) and at most what it can ramp within the product's response time, (status·)p_nom·ramp·T/Δ_t."""
    gens = n.generators
    names = pd.Index(ramped, name="name")
    h = m.add_variables(
        lower=0.0, coords=[sns, names], name=f"{ROW}{pr.tag}-Generator-ramped"
    )
    p = gvar.sel(name=ramped)
    avail = _avail(n, "Generator", sns, ramped)
    rf = _ramp_frame(n, sns, ramped, pr.response_min)
    # No finite cap at a snapshot: the headroom bounds it there (the cap reads avail − p_min_pu, never below it).
    rf = rf.where(rf.notna(), avail - _dense(n, "Generator", "p_min_pu", sns, ramped))
    is_com = set(ramped) & set(stat.indexes["name"] if stat is not None else [])
    is_ext = set(ramped) & set(gext.indexes["name"] if gext is not None else [])
    is_ext -= set(by_module(gens, ramped).index)
    com = [g for g in ramped if g in is_com and g not in is_ext]
    ext = [g for g in ramped if g in is_ext]
    both = [g for g in ext if g in is_com]
    fix = [g for g in ramped if g not in is_com and g not in is_ext]
    tag = f"{ROW}{pr.tag}-Generator-ramped"
    if com:
        p_nom = on_size(gens, com)
        m.add_constraints(
            h.sel(name=com)
            + p.sel(name=com)
            - stat.sel(name=com) * da(avail[com].mul(p_nom), com)
            <= 0,
            name=f"{tag}-status",
        )
        m.add_constraints(
            h.sel(name=com) - stat.sel(name=com) * da(rf[com].mul(p_nom), com) <= 0,
            name=f"{tag}-ramp-status",
        )
        hold_in_time(n, sns, com, h, rf, tag)
        module_stages.beside(
            n,
            m,
            functools.partial(_write_modules, sns, com, pr, rf),
            functools.partial(_read_modules, sns, com, pr, rf),
        )
    if ext:
        m.add_constraints(
            h.sel(name=ext) + p.sel(name=ext) - gext.sel(name=ext) * da(avail, ext)
            <= 0,
            name=f"{tag}-capacity",
        )
        m.add_constraints(
            h.sel(name=ext) - gext.sel(name=ext) * da(rf, ext) <= 0,
            name=f"{tag}-ramp-capacity",
        )
    if both:
        big = gens.loc[both, "p_nom_max"].astype(float)
        m.add_constraints(
            h.sel(name=both)
            + p.sel(name=both)
            - stat.sel(name=both) * da(avail[both].mul(big), both)
            <= 0,
            name=f"{tag}-max-status",
        )
    if fix:
        p_nom = gens.loc[fix, "p_nom"]
        m.add_constraints(
            h.sel(name=fix) + p.sel(name=fix) <= da(avail[fix].mul(p_nom), fix),
            name=f"{tag}-fixed",
        )
        m.add_constraints(
            h.sel(name=fix) <= da(rf[fix].mul(p_nom), fix), name=f"{tag}-ramp-fixed"
        )
    return h


def _write_modules(sns, com, pr, rf, n, m) -> None:
    """The reserve of a plant whose modules have outputs of their own is what each can add (`module_shares`)."""
    names = module_shares.planned_apart(m, "Generator", com)
    if names:
        size, most_ = on_size(n.generators, names), _avail(n, "Generator", sns, names)
        held = m.variables[f"{ROW}{pr.tag}-Generator-ramped"].sel(name=names)
        key = f"reserve{pr.tag}"
        module_shares.of_modules(
            m, "Generator", key, names, size, most_, held, rf[names]
        )


def _read_modules(sns, com, pr, rf, n, m) -> None:
    """Keep what the modules of the plan can add where the plant's output alone doesn't tell it."""
    key = f"{ROW}{pr.tag}-Generator-ramped"
    ready = {
        g: module_shares.group_ready(x, f"{key}-{g}", cap).to_numpy()
        for g, x, cap in _held_down(n, sns, com, rf)
    }
    if names := module_shares.planned_apart(m, "Generator", com):
        size, most_ = on_size(n.generators, names), _avail(n, "Generator", sns, names)
        ready |= module_shares.ready_of(m, "Generator", names, size, most_, rf[names])
    if not ready:
        return
    kept = n.generators_t.get(READY + pr.tag, pd.DataFrame(index=n.snapshots))
    kept = kept.reindex(columns=kept.columns.union(list(ready), sort=False))
    kept.loc[sns, list(ready)] = pd.DataFrame(ready, index=sns)
    n.generators_t[READY + pr.tag] = kept


# ── the result ──────────────────────────────────────────────────────────────


def _col(frame, name, sns) -> pd.Series | None:
    if frame is None or name not in getattr(frame, "columns", []):
        return None
    return frame[name].reindex(sns).astype(float)


def _solved_p_nom(df, name) -> float:
    """p_nom_opt when extendable (the solved size), else p_nom."""
    if bool(df.at[name, "p_nom_extendable"]) and "p_nom_opt" in df.columns:
        return float(df.at[name, "p_nom_opt"])
    return float(df.at[name, "p_nom"])


def _committable(df, name) -> bool:
    return "committable" in df.columns and bool(df.at[name, "committable"])


def _unbounded_extendable(df, name) -> bool:
    return bool(df.at[name, "p_nom_extendable"]) and not math.isfinite(
        float(df.at[name, "p_nom_max"])
    )


def _label(t) -> str:
    """A snapshot as people read it: "2030-01-01 12:00", with the period first on a multi-period network."""
    if isinstance(t, tuple):
        return f"{t[0]} {pd.Timestamp(t[1]):%Y-%m-%d %H:%M}"
    try:
        return f"{pd.Timestamp(t):%Y-%m-%d %H:%M}"
    except (TypeError, ValueError):
        return str(t)


def operating_reserve_result(n, shares, cfg=None) -> dict[str, Any]:
    """Per snapshot required and held MW from the solved frames only (a missing column is None, O6), and the
    snapshots where the reserve binds (O2). ``shares`` is the solve's (a, b, c), or None when it was off; ``cfg``
    its settings (the product fields, chain 23), defaults when absent. The top level is the spinning product;
    a ``products`` block (spinning, fast) is added only when the fast product is on (GK A R6)."""
    sns = n.snapshots
    sel = assets(n)
    out: dict[str, Any] = {
        "shares": dict(zip(("load", "pv", "wind"), shares)) if shares else None,
        "not_counted": sel["not_counted"],
        "per_snapshot": [],
        "binding": [],
        "reason": None,
    }
    if shares is None:
        out["reason"] = "the operating reserve was off for this solve"
        return out
    a, b, c = shares
    gens = n.generators
    gp = n.generators_t.p
    unknown: list[str] = []

    def need(name, frame):
        s = _col(frame, name, sns)
        if s is None:
            unknown.append(name)
        return s

    products = products_of(cfg)
    # (name, kind, headroom) per unit and product: the terms `held` sums
    by: dict[str, list[tuple[str, str, pd.Series]]] = {pr.key: [] for pr in products}
    avail = _avail(n, "Generator", sns, sel["dispatchable"])
    status = getattr(n.generators_t, "status", None)
    ramped = set(ramped_units(n, sns, sel["dispatchable"]))
    ramp_caps = {
        pr.key: _ramp_frame(n, sns, sorted(ramped), pr.response_min) for pr in products
    }
    modules = by_module(gens, sel["dispatchable"])
    for g in sel["dispatchable"]:
        size = modules.get(g, _solved_p_nom(gens, g))
        if (
            g not in modules
            and _committable(gens, g)
            and _unbounded_extendable(gens, g)
        ):
            continue  # holds none, as in the LP
        p = need(g, gp)
        if p is None:
            continue
        cap = avail[g] * size
        on = 1.0
        if _committable(gens, g):
            st = need(g, status)
            if st is None:
                continue
            cap = cap * st
            on = st
        # Solver noise (a dispatch within _ABS of its cap) holds 0; a real overdraw stays negative, as in the
        # LP row, so held and the units are one sum.
        room = cap - p
        for pr in products:
            hold = room
            if g in ramped:
                # What it can ramp within T (the LP's ramped variable is ≥ 0, so a negative room reads 0).
                lim = (ramp_caps[pr.key][g] * size * on).fillna(np.inf)
                hold = np.minimum(room, lim).clip(lower=0.0)
                own = _col(n.generators_t.get(READY + pr.tag), g, sns)
                if own is not None:  # not all its modules give the same
                    hold = own.where(own.notna(), hold)
            by[pr.key].append((str(g), "generator", hold.mask(hold.abs() <= _ABS, 0.0)))
    su = n.storage_units
    su_t = n.storage_units_t
    w = n.snapshot_weightings["stores"].reindex(sns).astype(float)
    su_avail = _avail(n, "StorageUnit", sns, sel["storage_units"])
    for s in sel["storage_units"]:
        pdis, pst, soc = (
            need(s, getattr(su_t, k, None))
            for k in ("p_dispatch", "p_store", "state_of_charge")
        )
        if pdis is None or pst is None or soc is None:
            continue
        eta_d, eta_s = (
            float(su.at[s, "efficiency_dispatch"]),
            float(su.at[s, "efficiency_store"]),
        )
        power = su_avail[s] * _solved_p_nom(su, s) - pdis + pst
        energy = pst + eta_d * (soc / w.where(w > 0, np.inf) - eta_s * pst)
        ws = w * eta_s
        cancel = soc / ws.where(
            ws > 0, np.nan
        )  # w·η_s = 0: no bound (as the LP's 0 ≤ soc)
        hold = np.minimum(np.minimum(power, energy), cancel.fillna(np.inf))
        for pr in products:
            credit = np.minimum(pr.duration_h, w.clip(lower=0.0))
            sustain = (eta_d * soc + credit * pst) / pr.duration_h
            by[pr.key].append(
                (str(s), "storage_unit", np.minimum(hold, sustain).clip(lower=0.0))
            )
    parts = by[SPINNING]
    held_by = {pr.key: _held(by[pr.key], sns) for pr in products}
    held = held_by[SPINNING]
    req = a * _load_mw(n, sel["loads"], sns)
    for share, names in ((b, sel["pv"]), (c, sel["wind"])):
        if not share:
            continue
        for g in names:
            p = need(g, gp)
            if p is not None:
                req = req + share * p
    if unknown:
        out["reason"] = "the solve has no dispatch for " + ", ".join(
            sorted(set(map(str, unknown)))
        )
        return out
    if not all(np.isfinite(x.to_numpy()).all() for x in (req, *held_by.values())):
        out["reason"] = "the dispatch has missing values (NaN)"
        return out
    for t in sns:
        r, h = float(req[t]), float(held[t])
        binds = r > 0 and h - r <= _REL * r + _ABS
        row = {"snapshot": _label(t), "required_mw": r, "held_mw": h, "binding": binds}
        if binds:
            # Binding hours only (01d); a unit's headroom is what the sum above added, so the units add up to held_mw.
            row["holders"] = sorted(
                (
                    {"name": name, "kind": kind, "held_mw": float(v[t])}
                    for name, kind, v in parts
                    if float(v[t]) != 0
                ),
                key=lambda x: (-x["held_mw"], x["name"]),
            )
        out["per_snapshot"].append(row)
        if binds:
            out["binding"].append(_label(t))
    if len(products) > 1:
        out["products"] = [_product_block(pr, req, held_by[pr.key]) for pr in products]
    return out


def _held(parts, sns) -> pd.Series:
    """The exactly rounded sum of the units' headroom (order-free), so a binding hour's units add up to held_mw
    with `==`."""
    cols = np.array([v.to_numpy(dtype=float) for _, _, v in parts]).reshape(
        len(parts), len(sns)
    )
    return pd.Series(
        [math.fsum(c) if np.isfinite(c.sum()) else float(c.sum()) for c in cols.T],
        index=sns,
    )


def _product_block(pr: Product, req: pd.Series, held: pd.Series) -> dict[str, Any]:
    """One product's required (its share of R) and held MW per snapshot, by the same slack rule; ``assumed``
    names the settings left at their default."""
    rows, binding = [], []
    for t in req.index:
        r, h = pr.share * float(req[t]), float(held[t])
        binds = r > 0 and h - r <= _REL * r + _ABS
        rows.append(
            {"snapshot": _label(t), "required_mw": r, "held_mw": h, "binding": binds}
        )
        if binds:
            binding.append(_label(t))
    return {
        "key": pr.key,
        "share": pr.share,
        "response_s": pr.response_min * 60.0,
        "duration_min": pr.duration_h * 60.0,
        "assumed": list(pr.assumed),
        "per_snapshot": rows,
        "binding": binding,
    }


def infeasibility_lines(n, cfg) -> list[str]:
    """O7: name the snapshots only when the load share alone exceeds the most headroom the inputs allow
    (capacity·p_max_pu while in service, p_nom_max when extendable, plus storage power); otherwise say the
    reserve may contribute."""
    shares = shares_of(cfg)
    if shares is None:
        return []
    a = shares[0]
    sns = n.snapshots
    sel = assets(n)

    def most(comp, df, names):
        if not names:
            return pd.Series(0.0, index=sns)
        p_nom = pd.Series(
            {
                x: float(df.at[x, "p_nom_max"])
                if bool(df.at[x, "p_nom_extendable"])
                else float(df.at[x, "p_nom"])
                for x in names
            }
        )
        return _avail(n, comp, sns, names).mul(p_nom).sum(axis=1)

    top = most("Generator", n.generators, sel["dispatchable"]) + most(
        "StorageUnit", n.storage_units, sel["storage_units"]
    )
    req = a * _load_mw(n, sel["loads"], sns)
    short = [t for t in sns if float(req[t]) > float(top[t]) + _ABS]
    if short:
        shown = ", ".join(_label(t) for t in short[:3]) + (
            f" and {len(short) - 3} more" if len(short) > 3 else ""
        )
        return [
            f"{LABEL}: at {shown} the reserve needs {float(req[short[0]]):,.1f} MW but the dispatchable units and "
            f"storage can hold at most {float(top[short[0]]):,.1f} MW (row {ROW}). Lower the reserve shares or "
            "add dispatchable capacity."
        ]
    return [
        f"{LABEL}: the reserve may contribute to the infeasibility (row {ROW}); lower the reserve shares to "
        "check."
    ]
