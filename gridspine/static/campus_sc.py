"""Short-circuit levels on the campus, against its switchgear (plan C4c).

``campus_fault_levels(campus, installed)`` runs IEC 60909 at every bus. The
max case gives Ik'' and the peak ip; the min case gives Ik'', and on request
the same with the cables as hot as the fault leaves them. Every unit in
``installed`` (those that exist in the period being checked) is energised,
whatever its dispatch, because a converter or a running genset feeds the
fault whether or not it is producing. Every other unit is out.

Since island plan I5 the net comes from ``island_sc.machine_net``: a genset
is a synchronous machine behind x''d with IEC's K_G (or K_S behind its own
unit transformer), not a current source of 1/x''d, and a GFM converter feeds
its current limit ``i_max_pu`` instead of ``k_sc``. The motors the loads
state count in the max case (``motor_fault``, E2-06).

A bus (or the PCC) with ``ik_rated_ka`` is judged by ``judge``:

* Ik'' max must not exceed the rated short-time current;
* ip must not exceed the rated peak withstand current, ``PEAK_FACTOR[f]``
  times the rated short-time current. The factor is 2.5 at 50 Hz and 2.6
  at 60 Hz, the standard ratio of IEC 62271-1. That ratio was not checked
  against the text, so it is ledgered as assumed.

A bus without a rating is reported, with ``adequate`` left as None, rather
than passed.

``DEFAULT_LV_IK_RATED_KA`` gives the rating a drafted deployment-unit class
bus (DC 14) takes from its LV voltage, so its board is judged rather than
left unrated; the draft writes it as ``assumed``, and an LV voltage not in
the table gets no rating ("not evaluated").

**Switches.** ``campus_fault_levels`` takes the campus in the position it
stands in; a bus without supply has no figure. ``position_fault_levels``
runs it in every position the interlocks allow, also in those they allow
only while one transformer or cable is out: with two incomers and a coupler
that never all close, that is where one transformer meets the machines of
both sides. It adds what a closed switch carries for a fault on either side.

The calculation runs on a copy; ``campus.net`` is not changed. Allowed to
import pandapower (``static/``).
"""
import json
import math
from typing import NamedTuple

import pandas as pd

from gridspine.schema.contracts import ContractError
from gridspine.schema.switches import allowed_positions, contacts, refuse_built
from gridspine.static import voltage_factor as VF
from gridspine.static.island_sc import machine_net
from gridspine.static.island_sc_seq import NOT_SETTLED
from gridspine.static.motor_fault import has_range, motor_note
from gridspine.static.series_caps import PROTECTION, series_caps
from gridspine.static.switches import dead_buses, joined, with_position

#: Rated peak withstand current over rated short-time current (IEC 62271-1).
PEAK_FACTOR = {50: 2.5, 60: 2.6}

#: Default rated short-time current (kA) of a drafted LV class board, by its
#: nominal kV: typical low-voltage switchboard ratings (IEC 61439-2) and a
#: medium-voltage motor-control board at 4.16 kV (IEC 62271-200). Assumed.
DEFAULT_LV_IK_RATED_KA = ((0.4, 65.0), (0.415, 65.0), (0.48, 65.0), (0.69, 50.0), (4.16, 40.0))
#: The most switch positions whose fault levels are calculated in one period:
#: about 10 s at 70 ms each (nine boards). Above it only those with at most one
#: operation are, and no board reads as a pass.
MAX_FAULT_POSITIONS = 128
#: Which figure a switch is judged on (``_switch_rows``).
FULL, SHARE, SHARE_UNKNOWN, NOT_CLOSED = "bus", "share", "share_unknown", "not_closed"
#: The impedance of a closed switch, in ohm per kV² of its voltage, that gives
#: its current: pandapower joins the buses of one without.
SWITCH_OHM = 1e-8
#: How well what a switch carries for a fault on its two sides must add up to
#: the fault current of the bus.
SHARE_TOL = 0.01
NO_SUPPLY = "no supply in this switch position"
NO_SUPPLY_ANYWHERE = "Not judged: no supply in any calculated switch position"
OWN_NOT_CALCULATED = "; the fault current of its own machines and converters is not calculated"
#: Tolerance on the kV key, as for the other float keys (``_standard_mva``).
KV_KEY_TOL = 1e-9


def default_lv_rating(kv: float):
    """The default rating (kA) for an LV class board at ``kv``, or None when
    ``kv`` is not in ``DEFAULT_LV_IK_RATED_KA``."""
    for key, ka in DEFAULT_LV_IK_RATED_KA:
        if abs(float(kv) - key) <= KV_KEY_TOL:
            return ka
    return None


#: How the detail of a rated bus starts that neither passes nor fails for want
#: of motor data.
NOT_DECIDED = "not decided"
#: How the detail of a rated bus starts whose current has no value: neither a
#: pass nor open for want of motor data.
NO_CURRENT = "fault current not known"


def judge(ik_ka: float, ip_ka: float, rated_ka: float, f_hz: int):
    """``(adequate, detail)`` for one bus against its switchgear rating;
    None (``NO_CURRENT``) where a current that breaks nothing has no value."""
    peak_rated = PEAK_FACTOR[int(f_hz)] * rated_ka
    problems = []
    if ik_ka > rated_ka:
        problems.append(f"Ik'' {ik_ka:.2f} kA above the rated {rated_ka:g} kA")
    if ip_ka > peak_rated:
        problems.append(f"peak {ip_ka:.2f} kA above the rated peak withstand {peak_rated:.2f} kA")
    if problems:
        return False, "; ".join(problems)
    if math.isnan(ik_ka) or math.isnan(ip_ka) or math.isnan(rated_ka):
        return None, f"{NO_CURRENT}: Ik'' {ik_ka:.2f} kA and peak {ip_ka:.2f} kA against {rated_ka:g} kA"
    return True, f"Ik'' {ik_ka:.2f} kA and peak {ip_ka:.2f} kA within {rated_ka:g} kA / {peak_rated:.2f} kA"


def judge_range(low, high, rated_ka: float, f_hz: int):
    """``(adequate, detail)`` where the current lies between ``low`` and
    ``high``, each ``(ik_ka, ip_ka)``: False when the low end fails, True
    when both ends pass, None otherwise: not decided, or ``NO_CURRENT``."""
    ok, detail = judge(*low, rated_ka, f_hz)
    if not ok or low == high:
        return ok, detail
    high_ok, high_detail = judge(*high, rated_ka, f_hz)
    if high_ok is not False:
        return high_ok, high_detail
    return None, f"{NOT_DECIDED}: {detail} without motors that are not stated; with all of them {high_detail}"


def _end_of_fault_ka(campus, installed, island, net) -> dict:
    """``{bus index: (kA, settled)}``: the minimum at each bus with the cables as hot as
    ``fault_heat.CLEARING_S`` of that fault leave them. The temperatures come
    from the sequence networks (``island_sc_seq.hot_net``), the current from
    the minimum case of ``net``, as ``ikss_min_ka``."""
    from gridspine.static import fault_heat as FH
    from gridspine.static import island_sc_seq as SEQ
    from gridspine.static.island_sc import _sources

    sources, cache, out = _sources(campus, installed), {}, {}
    names = net.line["name"].astype(str)
    for i in net.bus.index:
        _, theta, settled = SEQ.hot_net(campus, sources, island, SEQ._gfl_min_case(campus, None), str(net.bus.at[i, "name"]),
                                  "3ph", FH.CLEARING_S, cache)
        net.line["endtemp_degree"] = [theta.get(n, FH.THETA_START_C) for n in names]
        VF.calc_sc(net, case="min", bus=i)
        out[i] = float(net.res_bus_sc["ikss_ka"].at[i]), settled
    return out


def campus_fault_levels(campus, installed, *, island=False, minimum=True, end_of_fault=False, motors=True) -> pd.DataFrame:
    """One row per bus: ``bus``, ``vn_kv``, ``ikss_max_ka``, ``ip_max_ka``,
    ``ikss_min_ka``, ``rated_ka``, ``rating_source``, ``adequate``,
    ``detail``. ``island`` takes the grid out (GC-08b), and refuses
    switches. Without ``minimum`` the min case is left out (NaN).
    ``end_of_fault`` adds ``ikss_min_end_ka``, the minimum for protection with
    the cables as hot as the fault leaves them, and refuses switches too;
    ``ikss_min_ka`` has them at their operating limit. ``ikss_max_ka`` and
    ``ip_max_ka`` count the stated motors; ``ikss_max_high_ka`` and
    ``ip_max_high_ka`` take the rest of each load as motors too. A rated bus
    with an empty ``adequate`` is not decided (``judge_range``).
    ``motor_note`` names the motors of both ends; ``motors=False`` leaves them
    out, for a reader that needs the machines or the grid alone."""
    if island or end_of_fault:
        refuse_built(campus)
    dead = dead_buses(campus.net) if campus.switches else set()
    net = machine_net(campus, installed, island=island, motors=motors)
    VF.calc_sc(net, case="max", ip=True)
    ik_max = net.res_bus_sc["ikss_ka"].copy()
    ip_max = net.res_bus_sc["ip_ka"].copy()
    ik_high, ip_high = ik_max, ip_max
    if motors and has_range(campus, installed):
        top = machine_net(campus, installed, island=island, high=True)
        VF.calc_sc(top, case="max", ip=True)
        ik_high, ip_high = top.res_bus_sc["ikss_ka"], top.res_bus_sc["ip_ka"]
    if minimum:
        VF.calc_sc(net, case="min")
    ik_min = net.res_bus_sc["ikss_ka"].copy() if minimum else ik_max * math.nan
    ik_end = _end_of_fault_ka(campus, installed, island, net) if end_of_fault else {}
    p = campus.params
    ratings = p[p["param"] == "ik_rated_ka"].set_index("element")
    f_hz = int(round(float(net.f_hz)))
    caps = series_caps(campus.net)
    bypassed = sorted(map(str, caps.loc[caps[PROTECTION] != "none", "name"])) if not caps.empty else []
    # GC-01b: machine_net shorts each bypassed series capacitor (IEC 60909-0)
    cap_note = (f"; series capacitor(s) {bypassed} neglected: assumes the MOV or bypass conducts for every fault"
                if bypassed else "")
    note = motor_note(campus, installed) if motors else ""
    rows = []
    for i in net.bus.index:
        name = str(net.bus.at[i, "name"])
        row = {"bus": name, "vn_kv": float(net.bus.at[i, "vn_kv"]),
               "ikss_max_ka": float(ik_max.at[i]), "ip_max_ka": float(ip_max.at[i]),
               "ikss_max_high_ka": float(ik_high.at[i]), "ip_max_high_ka": float(ip_high.at[i]),
               "ikss_min_ka": float(ik_min.at[i]), **({"ikss_min_end_ka": ik_end[i][0]} if end_of_fault else {}),
               "motor_note": note,
               "rated_ka": math.nan, "rating_source": None, "adequate": None, "detail": "no switchgear rating given"}
        if name in ratings.index:
            rated = float(ratings.at[name, "value"])
            adequate, detail = judge_range((row["ikss_max_ka"], row["ip_max_ka"]),
                                           (row["ikss_max_high_ka"], row["ip_max_high_ka"]), rated, f_hz)
            detail += f". {note}" if note else ""
            row.update(rated_ka=rated, rating_source=ratings.at[name, "source"], adequate=adequate, detail=detail)
        if i in dead:                 # its machines are no supply: nobody runs them alone here
            row.update(dict.fromkeys(("ikss_max_ka", "ip_max_ka", "ikss_max_high_ka", "ip_max_high_ka", "ikss_min_ka"), math.nan),
                       adequate=None, detail=NO_SUPPLY)
        row["detail"] += cap_note
        if end_of_fault and not ik_end[i][1]:
            row["detail"] += f"; {NOT_SETTLED}"
        rows.append(row)
    return pd.DataFrame(rows)


class FaultLevels(NamedTuple):
    """The fault levels of one period over the switch positions
    (:func:`position_fault_levels`)."""
    buses: pd.DataFrame
    positions: pd.DataFrame
    switches: pd.DataFrame


def fault_positions(campus) -> tuple:
    """
    ``([(position, out)], total)``: the positions to calculate, the normal one
    first, with the transformer or cable that is out (None: nothing is), and
    how many there are. An element that is out is asked only for positions the
    interlocks forbid otherwise: any other one has one source more without it.
    ``total`` is None when there are too many to list.
    """
    others = sorted({m for k in campus.interlocks.values() for m in k["members"]} - set(campus.switches))

    def ways(most):
        found = [(p, None) for p, _ in allowed_positions(campus, max_operations=most)]
        intact = [p for p, _ in found]
        for x in others:
            found += [(p, x) for p, _ in allowed_positions(campus, out=[x], max_operations=most) if p not in intact]
        return found

    try:
        full = ways(None)
    except ContractError:                              # more than allowed_positions lists
        full = None
    if full is not None and len(full) <= MAX_FAULT_POSITIONS:
        return full, len(full)
    return ways(1)[:MAX_FAULT_POSITIONS], None if full is None else len(full)


def _elements(net) -> list:
    """The transformers and cables in service: each can be the one that is out."""
    return [str(x) for t in ("trafo", "line") for x in net[t].loc[net[t]["in_service"].astype(bool), "name"]]


def not_calculated(done, total) -> str:
    """Why nothing passes when only ``done`` of ``total`` positions are calculated ("" when all are)."""
    if done == total:
        return ""
    if total is None:
        return f"only {done} switch positions are calculated, and there are too many to list, so this is not judged"
    return f"{total - done} of {total} switch positions are not calculated, so this is not judged"


def _in_position(campus, position, out):
    placed = with_position(campus, position, out=[out] if out else [])
    for table in ("trafo", "line"):
        placed.net[table].loc[placed.net[table]["name"] == out, "in_service"] = False
    return placed


def _utilisation(ik_ka, ip_ka, f_hz):
    """What decides between two positions: ``judge`` compares both with one rating."""
    return max(ik_ka, ip_ka / PEAK_FACTOR[f_hz])


def _shares(campus, installed, high=False) -> dict:
    """
    ``{contact: (Ik'' in kA, peak in kA)}``: the larger of what each closed
    contact carries for a fault on its two sides, fed from the other side.
    Only where that is known: not beside another closed way, where pandapower
    gives 0 or any split, and only when the two sides add up to the fault
    current of the bus. ``high``: with everything that may be a motor as one.
    """
    net = machine_net(campus, installed, high=high)
    # every closed switch gets the impedance: pandapower fails on a mix of switches with and without
    net.switch = net.switch[net.switch["closed"].astype(bool)].astype({"z_ohm": "float64"})
    sw = net.switch
    ways = {i: (int(sw.at[i, "bus"]), int(sw.at[i, "element"])) for i in sw.index}
    own = {c for name, row in campus.switches.items() for c, *_ in contacts(name, row)}
    alone = []
    for i, (a, b) in ways.items():
        sw.at[i, "closed"] = False
        node = joined(net)
        sw.at[i, "closed"] = True
        if sw.at[i, "name"] in own and node[a] != node[b]:
            alone.append(i)
    sw["z_ohm"] = SWITCH_OHM * net.bus.loc[sw["bus"], "vn_kv"].to_numpy() ** 2
    VF.calc_sc(net, case="max", ip=True, branch_results=True, return_all_currents=True)
    out = {}
    for i in alone:
        a, b = ways[i]
        sides = [net.res_switch_sc.loc[(i, bus)] for bus in (a, b)]
        whole = float(net.res_bus_sc.at[a, "ikss_ka"])
        ik = [float(side["ikss_ka"]) for side in sides]
        ip = [float(side["ip_ka"]) for side in sides]
        if min(*ik, *ip) > 0 and abs(sum(ik) - whole) <= SHARE_TOL * whole:
            out[str(sw.at[i, "name"])] = (max(ik), max(ip))
    return out


def _switch_rows(campus, installed, levels, f_hz) -> list:
    """
    One row per closed contact with supply in the position of ``campus``.
    ``basis`` says which figure is judged: ``bus``, the full fault current,
    which a switch never exceeds; ``share``, its own, when the full one is
    above its rating; ``share_unknown``, the full one for want of its own.
    Both ends of the motors are judged on the same basis; ``not_decided``: the
    rating lies between them. ``utilisation`` is that of the high end.
    """
    at, shares, rows = levels.set_index("bus"), None, []
    for name, row in campus.switches.items():
        rating = row["ik_rated_ka"]
        for contact, bus, _, _ in contacts(name, row):
            if not campus.net.switch.loc[campus.net.switch["name"] == contact, "closed"].all():
                continue
            low, high = ((float(at.at[bus, f"ikss_max{end}"]), float(at.at[bus, f"ip_max{end}"])) for end in ("_ka", "_high_ka"))
            basis = FULL
            if math.isnan(low[0]):
                continue
            adequate, used = None, math.nan
            if rating is not None:
                adequate, _ = judge_range(low, high, rating["value"], f_hz)
                if not adequate:
                    if shares is None:
                        at_low = _shares(campus, installed)
                        shares = at_low, _shares(campus, installed, high=True) if has_range(campus, installed) else at_low
                    basis = SHARE if all(contact in s for s in shares) else SHARE_UNKNOWN
                    if basis == SHARE:
                        low, high = (s[contact] for s in shares)
                    adequate, _ = judge_range(low, high, rating["value"], f_hz)
                used = _utilisation(*high, f_hz) / rating["value"]
            rows.append({"switch": name, "ikss_max_ka": low[0], "ip_max_ka": low[1], "ikss_max_high_ka": high[0],
                         "ip_max_high_ka": high[1], "basis": basis, "utilisation": used,
                         "not_decided": rating is not None and adequate is None,
                         "rated_ka": math.nan if rating is None else rating["value"],
                         "rating_source": None if rating is None else rating["source"], "adequate": adequate})
    return rows


def position_fault_levels(campus, installed) -> FaultLevels:
    """
    :func:`campus_fault_levels` over the positions of :func:`fault_positions`.

    ``buses`` has its rows with the highest Ik'' max and the highest peak of
    all positions, at both ends of the motors, which are within the rating
    exactly when every position is, and Ik'' min in the normal position
    (``ikss_min_position``). ``moved`` (JSON ``{switch: position}``) and
    ``out`` name the position that decides: the one with the highest
    utilisation of the stated motors where that is over the rating or there is
    none, else of all that may be motors. A rated bus is adequate only when
    every position is calculated and one gives it a figure. ``positions`` has every position that was
    calculated, ``switches`` one row per switch (:func:`_switch_rows`) in the
    position where it is closest to its rating; one that is closed nowhere
    with supply has no figure and ``basis`` ``not_closed``.

    The fault current of a bus is never higher with a transformer or cable
    out, but the share of a switch can be: the grid then feeds more through
    it. So where a switch passes on its share only, the position is also
    calculated with each element out in turn. These calculations count
    towards ``MAX_FAULT_POSITIONS``; a switch without all of them is not
    judged.
    """
    ways, total = fault_positions(campus)
    f_hz = int(round(float(campus.net.f_hz)))
    levels, carried = [], []

    def calculate(position, out):
        placed = _in_position(campus, position, out)
        moved = {k: p for k, p in position.items() if p != campus.switches[k]["normal_position"]}
        at = {"moved": json.dumps(moved, sort_keys=True), "out": out}
        found = campus_fault_levels(placed, installed, minimum=not levels)
        levels.append(found.assign(**at))
        rows = [{**row, **at} for row in _switch_rows(placed, installed, found, f_hz)]
        carried.extend(rows)
        return {r["switch"] for r in rows if r["basis"] == SHARE and r["adequate"] is not False}, _elements(placed.net)

    room, unsure = MAX_FAULT_POSITIONS - len(ways), set()
    for position, out in ways:
        on_share, elements = calculate(position, out)
        if not on_share or out is not None:
            continue
        if len(elements) > room:
            unsure |= on_share
            continue
        room -= len(elements)
        for element in elements:
            calculate(position, element)
    open_question = not_calculated(len(ways), total)
    every = pd.concat(levels, ignore_index=True)

    buses = []
    for row in levels[0].to_dict("records"):
        mine = every[(every["bus"] == row["bus"]) & every["ikss_max_ka"].notna()].reset_index(drop=True)
        rated = not math.isnan(row["rated_ka"])
        if not len(mine):
            detail = NO_SUPPLY_ANYWHERE + (OWN_NOT_CALCULATED if _has_source(campus, installed, row["bus"]) else "")
            row.update(detail=detail, adequate=None)
        else:
            end = "_ka" if not rated or mine["adequate"].eq(False).any() else "_high_ka"
            used = [_utilisation(ik, ip, f_hz) for ik, ip in zip(mine[f"ikss_max{end}"], mine[f"ip_max{end}"])]
            row.update(mine.loc[used.index(max(used)), ["detail", "adequate", "moved", "out"]])
            row.update(mine[["ikss_max_ka", "ip_max_ka", "ikss_max_high_ka", "ip_max_high_ka"]].max())
            if rated and open_question and not mine["adequate"].eq(False).any():
                row.update(adequate=None, detail=open_question)
        buses.append(row)

    switches = []
    for name, entry in campus.switches.items():
        mine = [r for r in carried if r["switch"] == name]
        # a position over the rating decides, then the highest current with all that may be motors, whichever figure it
        # is judged on: a position that is not decided has a higher one than any that passes
        top = max(mine, default=None, key=lambda r: (r["adequate"] is False,
                                                     _utilisation(r["ikss_max_high_ka"], r["ip_max_high_ka"], f_hz)))
        if top is None:
            rating = entry["ik_rated_ka"] or {"value": math.nan, "source": None}
            top = {"switch": name, "ikss_max_ka": math.nan, "ip_max_ka": math.nan, "ikss_max_high_ka": math.nan,
                   "ip_max_high_ka": math.nan, "basis": NOT_CLOSED, "utilisation": math.nan, "not_decided": False,
                   "rated_ka": rating["value"], "rating_source": rating["source"], "adequate": None, "moved": "{}",
                   "out": None}
        if top["adequate"] is not False and (open_question or name in unsure):
            top = {**top, "adequate": None, "not_decided": False}
        switches.append(top)
    return FaultLevels(pd.DataFrame(buses).assign(ikss_min_position="normal", positions=len(ways),
                                                    positions_total=total),
                       every[["bus", "moved", "out", "ikss_max_ka", "ip_max_ka", "ikss_max_high_ka", "ip_max_high_ka", "adequate"]], pd.DataFrame(switches))


def _has_source(campus, installed, bus) -> bool:
    units = campus.units
    return bool(((units["bus"] == bus) & (units["kind"] != "load") & units.index.isin(list(installed))).any())
