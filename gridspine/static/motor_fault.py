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

from gridspine.static.motor_start import ETA_PF_RATED, METHOD_NAMES, START_MULTIPLE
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
    "A load behind a UPS feeds nothing back",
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


def _behind_ups(campus) -> set:
    """The loads a UPS carries: its rectifier feeds nothing back."""
    blocks = campus.island.get("units", {})
    return {
        str(i)
        for u in campus.units.index[campus.units["kind"] == "ups"]
        for i in blocks[u]["it_load"]
    }


def unstated_motors(campus) -> dict:
    """
    ``{load: MW}``: what may be motors and is not stated (owner,
    MOTOR-RANGE-1): a load's rating less its stated motor. A load that states
    ``motors_total_kw`` leaves nothing open.
    """
    units = campus.units[campus.units["kind"] == "load"]
    out = {}
    for uid in units.index.difference(_behind_ups(campus)).difference(
        list(campus.motor_totals)
    ):
        rest = (
            float(units.at[uid, "p_mw"])
            - campus.motors.get(uid, {"motor_kw": 0.0})["motor_kw"] / 1000.0
        )
        if rest > 1e-9:
            out[str(uid)] = rest
    return out


def _entries(campus, high) -> list:
    """
    ``[(load, motor, k)]``: the stated motors, the rest of a stated total,
    and at the ``high`` end what else may be motors; both rests direct on
    line.
    """
    rest = {
        u: kw / 1000.0 - campus.motors.get(u, {"motor_kw": 0.0})["motor_kw"] / 1000.0
        for u, kw in campus.motor_totals.items()
    }
    rest = {**rest, **(unstated_motors(campus) if high else {})}
    stated = [(u, m, fault_multiple(m, high)[0]) for u, m in campus.motors.items()]
    others = [
        (u, {"motor_kw": mw * 1000.0, "start_method": "dol"}, START_MULTIPLE["dol"])
        for u, mw in rest.items()
        if mw > 1e-9
    ]
    return [e for e in stated + others if e[2]]


def has_range(campus) -> bool:
    """Whether the maximum has two ends."""
    return bool(unstated_motors(campus)) or any(
        fault_multiple(m) != fault_multiple(m, high=True)
        for m in campus.motors.values()
    )


def add_motors(net, campus, high=False) -> None:
    """
    Put the campus's motors on ``net`` (a short-circuit copy): the stated
    ones, and with ``high`` the rest of each load as well.
    """
    for uid, motor, k in _entries(campus, high):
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


def motor_sources(campus, high=False) -> tuple[dict, dict]:
    """
    ``({bus index: MVA}, {bus index: kA})``, complex: what the motors of
    ``add_motors`` take at nominal voltage as an impedance, and the current ``c``
    times that voltage drives through it. For the solves pandapower does not
    do: ``island_sc.current_source_fault`` and ``island_sc_seq``.
    """
    shunts, currents = {}, {}
    for uid, motor, k in _entries(campus, high):
        bus, kv = _bus(campus.net, uid)
        rx = _rx(motor, kv)
        s = (
            k
            * motor["motor_kw"]
            / 1000.0
            / ETA_PF_RATED
            * math.sqrt(1.0 + rx**2)
            / complex(rx, 1.0)
        )
        shunts[bus] = shunts.get(bus, 0.0) + s
        currents[bus] = currents.get(bus, 0.0) + c_factor(kv, "max") * s / (
            math.sqrt(3.0) * kv
        )
    return shunts, currents


#: What a user can do about a range.
SETTLE = "motors_total_kw of a load in the campus file settles it (0: no motors)"


def _names(uids) -> str:
    uids = sorted(map(str, uids))
    more = len(uids) - NAMED
    return ", ".join(uids[:NAMED]) + (f" and {more} more" if more > 0 else "")


def feeds_fault(campus) -> bool:
    """Whether any motor feeds a fault, at the high end."""
    return bool(_entries(campus, high=True))


def motor_note(campus) -> str:
    """
    Which motors both ends of the maximum count, which only the high end
    does and what settles it; empty for a campus without a load.
    """
    parts, counted = [], []
    for uid, motor in sorted(campus.motors.items()):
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
    ]
    if counted or totals:
        parts.append(f"motors counted: {', '.join(counted + totals)}")
    if rest := unstated_motors(campus):
        parts.append(
            f"not stated how much of {_names(rest)} is motors ({sum(rest.values()):.4g} MW): none at the low end, "
            f"all of it at the high end, {START_MULTIPLE['dol']:g} x rated current, assumed. {SETTLE}"
        )
    loads = {str(u) for u in campus.units.index[campus.units["kind"] == "load"]}
    if it := _behind_ups(campus) & loads:
        parts.append(f"{_names(it)} behind a UPS cannot feed back")
    return "; ".join(parts)
