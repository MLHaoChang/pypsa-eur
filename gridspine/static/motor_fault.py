"""
What the campus's stated motors feed into a fault (E2-06).

A running induction motor feeds a short circuit from its own rotating field
for the first cycles, so it counts in the maximum current and in the peak, not
in the minimum (pandapower leaves ``net.motor`` out of the minimum case).
``add_motors`` puts one pandapower motor per stated motor on the bus of its
load:

    Z_M = U_n² / (k * S_rM),   S_rM = P / (eta * pf)

``k`` is the motor's own locked-rotor current over its rated current:

* direct on line: the stated start current, else ``START_MULTIPLE["dol"]``;
* soft starter: the direct-on-line default. The stated start current is what
  the starter lets through at the start; a running motor is not behind it;
* variable-speed drive: ``DRIVE_K`` where the drive can feed back into the
  grid, 0 where it cannot (``drive_feeds_back``). Not stated is 0 at the low
  end and ``DRIVE_K`` at the high end below.

A load states its largest motor alone, and many state none. How much of the
rest is motors is not known, so the maximum has two ends (owner,
MOTOR-RANGE-1): the low end counts the stated motors, the high end takes the
rest of each load as motors started direct on line as well
(``unstated_motors``). ``motors_total_kw`` of a load states all of them. ``motor_note`` names both.
"""

import math

import pandapower as pp

from gridspine.schema.switches import refuse_built
from gridspine.static.motor_start import (
    ETA_PF_RATED,
    METHOD_NAMES,
    START_MULTIPLE,
    s_start_mva,
)
from gridspine.static.voltage_factor import c_factor

#: A drive that can feed back: 3 times its rated current with R/X 0.10
#: (IEC 60909-0, static converter fed drives; the edition is not verified).
DRIVE_K, DRIVE_RX = 3.0, 0.10
#: R/X of a motor above 1 kV (the smaller of IEC 60909-0's two values: the
#: higher peak; the pole pairs are not known) and of one at 1 kV or below.
MOTOR_RX_MV, MOTOR_RX_LV = 0.10, 0.42
#: How many loads a note names before it counts the rest.
NAMED = 3

LEDGER = (
    f"stated motors feed the maximum fault current and the peak, never the minimum: rated power over {ETA_PF_RATED:g} "
    f"(efficiency times power factor), {START_MULTIPLE['dol']:g} times rated current where the motor's own start "
    f"current is not stated, R/X {MOTOR_RX_MV:g} above 1 kV and {MOTOR_RX_LV:g} up to 1 kV; a drive that can feed back "
    f"gives {DRIVE_K:g} times (all assumed; IEC 60909-0, the edition is not verified)",
    "a motor counts at the voltage and on the bus of its load, without a transformer or cable of its own, and whether "
    "or not it runs (both make the current higher)",
    "a load states its largest motor alone, or none. The maximum has two ends: the low end counts the stated motors, the "
    f"high end takes the rest of each load as motors too, {START_MULTIPLE['dol']:g} times rated current. Switchgear fails "
    "when the low end is above its rating, passes when both are within it, and is not decided between the two. "
    "What a UPS carries of a load, up to its own rating, feeds nothing back (a UPS with a rectifier, assumed). A motor "
    "stated for a load that the UPS carries only in part counts whole",
)


#: What the choice of a cable and of switchgear says beside itself where a motor may feed the fault.
CABLE_BASIS = (
    "motors count, a load without motor data as motors too, for the whole clearing time (their current fades sooner, "
    "so a cable is never too small for it)"
)
SWITCHGEAR_BASIS = "motors count, a load without motor data as motors too, so that the chosen rating passes either way"


def fault_multiple(motor: dict, high=False) -> tuple[float, bool]:
    """
    ``(k, assumed)``: a stated motor's fault current over its rated
    current, and whether that is an assumption. A drive of which nobody says
    whether it feeds back does so at the ``high`` end only.
    """
    method = motor["start_method"]
    if method == "vfd":
        feeds_back = motor.get("drive_feeds_back")
        return (
            (DRIVE_K, True)
            if feeds_back or (high and feeds_back is None)
            else (0.0, False)
        )
    own = motor.get("i_start_pu")
    if method == "dol" and own is not None:
        return float(own), False
    return START_MULTIPLE["dol"], True


def _bus(net, uid) -> tuple[int, float]:
    """The bus index and nominal voltage (kV) of a load."""
    bus = int(net.load.loc[net.load["name"] == uid, "bus"].iloc[0])
    return bus, float(net.bus.at[bus, "vn_kv"])


def _rx(motor, kv) -> float:
    if motor["start_method"] == "vfd":
        return DRIVE_RX
    return MOTOR_RX_MV if kv > 1.0 else MOTOR_RX_LV


def _present(campus, kind, built) -> list:
    """The units of ``kind`` that exist: those in ``built``, or all (None)."""
    ids = campus.units.index[campus.units["kind"] == kind]
    return [str(u) for u in ids if built is None or u in built]


def _behind_ups(campus, built=None) -> dict:
    """
    ``{load: MW}``: what a UPS carries of each load, up to its own rating. Its
    rectifier feeds nothing back (owner, MOTOR-RANGE-2). A UPS smaller than
    the loads it names carries the same share of each.
    """
    blocks = campus.island.get("units", {})
    loads = set(_present(campus, "load", built))
    mw = campus.units["p_mw"].astype(float)
    out = {}
    for u in _present(campus, "ups", built):
        mine = [i for i in map(str, blocks[u]["it_load"]) if i in loads]
        total = sum(mw[i] for i in mine)
        for i in mine:
            share = min(1.0, mw[u] / total) if total > 0 else 1.0
            out[i] = min(mw[i], out.get(i, 0.0) + share * mw[i])
    return out


def _stated(campus, built=None) -> dict:
    """
    ``{load: motor}``: the stated motors that can feed a fault: not those of
    a load that is not built, nor of one a UPS carries whole.
    """
    behind, mw = _behind_ups(campus, built), campus.units["p_mw"]
    there = set(_present(campus, "load", built))
    return {
        u: m
        for u, m in campus.motors.items()
        if u in there and behind.get(u, -1.0) < float(mw[u]) - 1e-9
    }


def _stated_mw(campus, uid) -> float:
    """The largest motor a load states, 0 where it states none."""
    return campus.motors.get(uid, {"motor_kw": 0.0})["motor_kw"] / 1000.0


def unstated_motors(campus, built=None) -> dict:
    """
    ``{load: MW}``: what may be motors and is not stated (owner,
    MOTOR-RANGE-1): a load's rating less its stated motor and less what a UPS
    carries. A load that states ``motors_total_kw`` leaves nothing open.
    """
    behind, out = _behind_ups(campus, built), {}
    for uid in _present(campus, "load", built):
        if uid in campus.motor_totals:
            continue
        rest = (
            float(campus.units.at[uid, "p_mw"])
            - _stated_mw(campus, uid)
            - behind.get(uid, 0.0)
        )
        if rest > 1e-9:
            out[uid] = rest
    return out


def _rest_of_totals(campus, built=None) -> dict:
    """
    ``{load: MW}``: a stated total less the load's largest motor, at most
    what no UPS carries.
    """
    behind = _behind_ups(campus, built)
    out = {}
    for uid in _present(campus, "load", built):
        if uid in campus.motor_totals:
            free = float(campus.units.at[uid, "p_mw"]) - behind.get(uid, 0.0)
            total = campus.motor_totals[uid] / 1000.0
            out[uid] = (min(total, free) if uid in behind else total) - _stated_mw(
                campus, uid
            )
    return out


def _entries(campus, high, built=None) -> list:
    """
    ``[(load, motor, k)]``: the stated motors, the rest of a stated total,
    and at the ``high`` end what else may be motors; both rests direct on
    line. ``built``: the units that exist (None: every one).
    """
    rest = {
        **_rest_of_totals(campus, built),
        **(unstated_motors(campus, built) if high else {}),
    }
    stated = [
        (u, m, fault_multiple(m, high)[0]) for u, m in _stated(campus, built).items()
    ]
    others = [
        (u, {"motor_kw": mw * 1000.0, "start_method": "dol"}, START_MULTIPLE["dol"])
        for u, mw in rest.items()
        if mw > 1e-9
    ]
    return [e for e in stated + others if e[2]]


def has_range(campus, built=None) -> bool:
    """Whether the maximum has two ends."""
    return bool(unstated_motors(campus, built)) or any(
        fault_multiple(m) != fault_multiple(m, high=True)
        for m in _stated(campus, built).values()
    )


def add_motors(net, campus, high=False, built=None) -> None:
    """
    Put the campus's motors on ``net`` (a short-circuit copy): the stated
    ones, and with ``high`` the rest of each load as well.
    """
    for uid, motor, k in _entries(campus, high, built):
        bus, kv = _bus(net, uid)
        pp.create_motor(
            net,
            bus,
            pn_mech_mw=motor["motor_kw"] / 1000.0,
            cos_phi=ETA_PF_RATED,
            cos_phi_n=ETA_PF_RATED,
            efficiency_n_percent=100.0,
            vn_kv=kv,
            lrc_pu=k,
            rx=_rx(motor, kv),
            name=uid,
        )


def motor_sources(campus, high=False, built=None) -> tuple[dict, dict]:
    """
    ``({bus index: MVA}, {bus index: kA})``, complex: what the motors of
    ``add_motors`` take at nominal voltage as an impedance, and the current ``c``
    times that voltage drives through it. For the solves pandapower does not
    do: ``island_sc.current_source_fault`` and ``island_sc_seq``. They know no
    switches, so a campus with some is refused.
    """
    refuse_built(campus)
    shunts, currents = {}, {}
    for uid, motor, k in _entries(campus, high, built):
        bus, kv = _bus(campus.net, uid)
        rx = _rx(motor, kv)
        s = (
            s_start_mva(motor["motor_kw"], k)
            * math.sqrt(1.0 + rx**2)
            / complex(rx, 1.0)
        )
        shunts[bus] = shunts.get(bus, 0.0) + s
        currents[bus] = currents.get(bus, 0.0) + c_factor(kv, "max") * s / (
            math.sqrt(3.0) * kv
        )
    return shunts, currents


#: What a user can do about a range.
SETTLE = (
    "To settle it, state the total motor power of the load in the campus file "
    "(motors_total_kw, in kW; 0 for no motors)"
)


def _names(uids) -> str:
    uids = sorted(map(str, uids))
    more = len(uids) - NAMED
    return ", ".join(uids[:NAMED]) + (f" and {more} more" if more > 0 else "")


def feeds_fault(campus) -> bool:
    """Whether any motor feeds a fault, at the high end."""
    return bool(_entries(campus, high=True))


def motor_note(campus, built=None) -> str:
    """
    Which motors both ends of the maximum count, which only the high end
    does and what settles it; empty for a campus without a load.
    """
    parts, counted = [], []
    behind, there = _behind_ups(campus, built), _present(campus, "load", built)
    for uid, motor in sorted(_stated(campus, built).items()):
        k, assumed = fault_multiple(motor, high=True)
        what = f"{uid} ({motor['motor_kw'] / 1000.0:g} MW, {METHOD_NAMES[motor['start_method']]}, "
        if not k:
            what += "cannot feed back: 0)"
        elif fault_multiple(motor)[0] != k:
            what += f"not stated whether it feeds back: 0 at the low end, {k:g} x rated current at the high end)"
        else:
            what += f"{k:g} x rated current{', assumed' if assumed else ''})"
        counted.append(what)
    p = campus.params
    assumed_total = set(
        p.loc[(p["param"] == "motors_total_kw") & (p["source"] == "assumed"), "element"]
    )
    totals = [
        f"{u} ({kw / 1000.0:g} MW in all{', assumed' if u in assumed_total else ''})"
        for u, kw in sorted(campus.motor_totals.items())
        if u in there and behind.get(u, -1.0) < float(campus.units.at[u, "p_mw"]) - 1e-9
    ]
    if counted or totals:
        parts.append(f"motors counted: {', '.join(counted + totals)}")
    if rest := unstated_motors(campus, built):
        parts.append(
            f"not stated how much of {_names(rest)} is motors ({sum(rest.values()):.4g} MW): none at the low end, "
            f"all of it at the high end, {START_MULTIPLE['dol']:g} x rated current, assumed. {SETTLE}"
        )
    if behind:
        parts.append(
            f"{_names(behind)} behind a UPS cannot feed back ({sum(behind.values()):.4g} MW, up to the UPS's rating; "
            "a UPS with a rectifier is assumed)"
        )
    return ". ".join(p[0].upper() + p[1:] for p in parts)
