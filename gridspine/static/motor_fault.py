"""What the campus's stated motors feed into a fault (E2-06).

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
  grid, 0 where the campus states that it cannot (``drive_feeds_back``).
  Not stated counts as feeding back, and is named as assumed.

A load states its largest motor alone. What else hangs on it, and a load that
states none, is named by ``motor_note``: a missing motor makes the current too
low.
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
    "a load states its largest motor alone; its other motors, and those of a load without motor data, are not counted",
)


#: What the cable choice says beside itself where a motor feeds the fault.
CABLE_BASIS = "counted for the whole clearing time (their current fades sooner, so a cable is never too small for it)"


def fault_multiple(motor: dict) -> tuple[float, bool]:
    """``(k, assumed)``: a stated motor's fault current over its rated
    current, and whether that is an assumption."""
    method = motor["start_method"]
    if method == "vfd":
        feeds_back = motor.get("drive_feeds_back")
        return (0.0, False) if feeds_back is False else (DRIVE_K, True)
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


def add_motors(net, campus) -> None:
    """Put the campus's stated motors on ``net`` (a short-circuit copy)."""
    for uid, motor in campus.motors.items():
        k, _ = fault_multiple(motor)
        if not k:
            continue
        bus, kv = _bus(net, uid)
        pp.create_motor(net, bus, pn_mech_mw=motor["motor_kw"] / 1000.0, cos_phi=ETA_PF_RATED, cos_phi_n=ETA_PF_RATED,
                        efficiency_n_percent=100.0, vn_kv=kv, lrc_pu=k, rx=_rx(motor, kv), name=uid)


def motor_sources(campus) -> tuple[dict, dict]:
    """``({bus index: MVA}, {bus index: kA})``, complex: what the stated
    motors take at nominal voltage as an impedance, and the current ``c``
    times that voltage drives through it. For the solves pandapower does not
    do: ``island_sc.current_source_fault`` and ``island_sc_seq``."""
    shunts, currents = {}, {}
    for uid, motor in campus.motors.items():
        k, _ = fault_multiple(motor)
        if not k:
            continue
        bus, kv = _bus(campus.net, uid)
        rx = _rx(motor, kv)
        s = k * motor["motor_kw"] / 1000.0 / ETA_PF_RATED * math.sqrt(1.0 + rx**2) / complex(rx, 1.0)
        shunts[bus] = shunts.get(bus, 0.0) + s
        currents[bus] = currents.get(bus, 0.0) + c_factor(kv, "max") * s / (math.sqrt(3.0) * kv)
    return shunts, currents


def _names(uids) -> str:
    uids = sorted(map(str, uids))
    more = len(uids) - NAMED
    return ", ".join(uids[:NAMED]) + (f" and {more} more" if more > 0 else "")


def feeds_fault(campus) -> bool:
    """Whether any stated motor feeds a fault."""
    return any(fault_multiple(m)[0] for m in campus.motors.values())


def motor_note(campus) -> str:
    """What the verdict on the switchgear counts of the campus's motors, and
    what it does not; empty for a campus without a load."""
    loads = [str(u) for u in campus.units.index[campus.units["kind"] == "load"]]
    parts, counted = [], []
    for uid, motor in sorted(campus.motors.items()):
        k, assumed = fault_multiple(motor)
        what = f"{uid} ({motor['motor_kw'] / 1000.0:g} MW, {METHOD_NAMES[motor['start_method']]}, "
        if not k:
            what += "cannot feed back: 0)"
        elif motor["start_method"] == "vfd" and motor.get("drive_feeds_back") is None:
            what += f"assumed to feed back with {k:g} x rated current)"
        else:
            what += f"{k:g} x rated current{', assumed' if assumed else ''})"
        counted.append(what)
    if counted:
        parts.append(f"motors counted: {', '.join(counted)}; other motors of these loads are not stated")
    missing = [u for u in loads if u not in campus.motors]
    if missing:
        parts.append(f"no motor data for {_names(missing)}: motors there would raise this current")
    return "; ".join(parts)
