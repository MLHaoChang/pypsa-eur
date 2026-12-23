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

A load states its largest motor alone, and many state none. How much of the
rest is motors is not known, so the maximum has two ends (owner,
MOTOR-RANGE-1): the low end counts the stated motors, the high end takes the
rest of each load as motors started direct on line as well
(``unstated_motors``). ``motor_note`` names both.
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
    "when the low end is above its rating, passes when the high end is within it, and is not decided between the two. "
    "A load behind a UPS feeds nothing back",
)


#: What the choice of a cable and of switchgear says beside itself where a motor may feed the fault.
CABLE_BASIS = ("motors count, a load without motor data as motors too, for the whole clearing time (their current fades sooner, "
               "so a cable is never too small for it)")
SWITCHGEAR_BASIS = "motors count, a load without motor data as motors too, so that the chosen rating passes either way"


def fault_multiple(motor: dict) -> tuple[float, bool]:
    """``(k, assumed)``: a stated motor's fault current over its rated
    current, and whether that is an assumption."""
    method = motor["start_method"]
    if not motor["motor_kw"]:
        return 0.0, False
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


def _behind_ups(campus) -> set:
    """The loads a UPS carries: its rectifier feeds nothing back."""
    blocks = campus.island.get("units", {})
    return {str(i) for u in campus.units.index[campus.units["kind"] == "ups"] for i in blocks[u]["it_load"]}


def unstated_motors(campus) -> dict:
    """``{load: MW}``: what may be motors and is not stated (owner,
    MOTOR-RANGE-1): a load's rating less its stated motor. ``motor_kw`` 0
    states that a load has none."""
    units = campus.units[campus.units["kind"] == "load"]
    out = {}
    for uid in units.index.difference(_behind_ups(campus)):
        kw = campus.motors[uid]["motor_kw"] if uid in campus.motors else None
        rest = float(units.at[uid, "p_mw"]) - (kw or 0.0) / 1000.0
        if kw != 0 and rest > 1e-9:
            out[str(uid)] = rest
    return out


def _entries(campus, whole_load) -> list:
    """``[(load, motor)]``: the stated motors, and with ``whole_load`` what
    else may be motors, started direct on line."""
    rest = unstated_motors(campus) if whole_load else {}
    return [*campus.motors.items(), *((uid, {"motor_kw": mw * 1000.0, "start_method": "dol"}) for uid, mw in rest.items())]


def add_motors(net, campus, whole_load=False) -> None:
    """Put the campus's motors on ``net`` (a short-circuit copy): the stated
    ones, and with ``whole_load`` the rest of each load as well."""
    for uid, motor in _entries(campus, whole_load):
        k, _ = fault_multiple(motor)
        if not k:
            continue
        bus, kv = _bus(net, uid)
        pp.create_motor(net, bus, pn_mech_mw=motor["motor_kw"] / 1000.0, cos_phi=ETA_PF_RATED, cos_phi_n=ETA_PF_RATED,
                        efficiency_n_percent=100.0, vn_kv=kv, lrc_pu=k, rx=_rx(motor, kv), name=uid)


def motor_sources(campus, whole_load=False) -> tuple[dict, dict]:
    """``({bus index: MVA}, {bus index: kA})``, complex: what the motors of
    ``add_motors`` take at nominal voltage as an impedance, and the current ``c``
    times that voltage drives through it. For the solves pandapower does not
    do: ``island_sc.current_source_fault`` and ``island_sc_seq``."""
    shunts, currents = {}, {}
    for uid, motor in _entries(campus, whole_load):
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
    """Whether any motor feeds a fault, at the high end."""
    return any(fault_multiple(m)[0] for _, m in _entries(campus, whole_load=True))


def motor_note(campus) -> str:
    """Which motors both ends of the maximum count, and which only the high
    end does; empty for a campus without a load."""
    parts, counted = [], []
    for uid, motor in sorted(campus.motors.items()):
        k, assumed = fault_multiple(motor)
        if not motor["motor_kw"]:
            continue
        what = f"{uid} ({motor['motor_kw'] / 1000.0:g} MW, {METHOD_NAMES[motor['start_method']]}, "
        if not k:
            what += "cannot feed back: 0)"
        elif motor["start_method"] == "vfd" and motor.get("drive_feeds_back") is None:
            what += f"assumed to feed back with {k:g} x rated current)"
        else:
            what += f"{k:g} x rated current{', assumed' if assumed else ''})"
        counted.append(what)
    if counted:
        parts.append(f"motors counted: {', '.join(counted)}")
    if (rest := unstated_motors(campus)):
        parts.append(f"not stated how much of {_names(rest)} is motors ({sum(rest.values()):.4g} MW): none at the low end, "
                     f"all of it at the high end, {START_MULTIPLE['dol']:g} x rated current, assumed")
    loads = {str(u) for u in campus.units.index[campus.units["kind"] == "load"]}
    if (it := _behind_ups(campus) & loads):
        parts.append(f"{_names(it)} behind a UPS cannot feed back")
    return "; ".join(parts)
