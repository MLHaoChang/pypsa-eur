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

The calculation runs on a copy; ``campus.net`` is not changed. Allowed to
import pandapower (``static/``).
"""
import math

import pandas as pd

from gridspine.static import voltage_factor as VF
from gridspine.static.campus_compliance import NO_CURRENT
from gridspine.static.island_sc import machine_net
from gridspine.static.island_sc_seq import NOT_SETTLED
from gridspine.static.motor_fault import has_range, motor_note
from gridspine.static.series_caps import PROTECTION, series_caps

#: Rated peak withstand current over rated short-time current (IEC 62271-1).
PEAK_FACTOR = {50: 2.5, 60: 2.6}

#: Default rated short-time current (kA) of a drafted LV class board, by its
#: nominal kV: typical low-voltage switchboard ratings (IEC 61439-2) and a
#: medium-voltage motor-control board at 4.16 kV (IEC 62271-200). Assumed.
DEFAULT_LV_IK_RATED_KA = ((0.4, 65.0), (0.415, 65.0), (0.48, 65.0), (0.69, 50.0), (4.16, 40.0))
#: Tolerance on the kV key, as for the other float keys (``_standard_mva``).
KV_KEY_TOL = 1e-9


def default_lv_rating(kv: float):
    """The default rating (kA) for an LV class board at ``kv``, or None when
    ``kv`` is not in ``DEFAULT_LV_IK_RATED_KA``."""
    for key, ka in DEFAULT_LV_IK_RATED_KA:
        if abs(float(kv) - key) <= KV_KEY_TOL:
            return ka
    return None


#: How the detail of a rated bus starts that neither passes nor fails.
NOT_DECIDED = "not decided"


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


def campus_fault_levels(campus, installed, *, island=False, end_of_fault=False, motors=True) -> pd.DataFrame:
    """One row per bus: ``bus``, ``vn_kv``, ``ikss_max_ka``, ``ip_max_ka``,
    ``ikss_min_ka``, ``rated_ka``, ``rating_source``, ``adequate``,
    ``detail``. ``island`` takes the grid out (GC-08b). ``end_of_fault``
    adds ``ikss_min_end_ka``, the minimum for protection with the cables as
    hot as the fault leaves them; ``ikss_min_ka`` has them at their operating
    limit. ``ikss_max_ka`` and ``ip_max_ka`` count the stated motors;
    ``ikss_max_high_ka`` and ``ip_max_high_ka`` take the rest of each load as
    motors too. A rated bus with an empty ``adequate`` is not decided
    (``judge_range``). ``motor_note`` names the motors of both ends;
    ``motors=False`` leaves them out, for a reader that needs the machines or
    the grid alone."""
    net = machine_net(campus, installed, island=island, motors=motors)
    VF.calc_sc(net, case="max", ip=True)
    ik_max = net.res_bus_sc["ikss_ka"].copy()
    ip_max = net.res_bus_sc["ip_ka"].copy()
    ik_high, ip_high = ik_max, ip_max
    if motors and has_range(campus, installed):
        top = machine_net(campus, installed, island=island, high=True)
        VF.calc_sc(top, case="max", ip=True)
        ik_high, ip_high = top.res_bus_sc["ikss_ka"], top.res_bus_sc["ip_ka"]
    VF.calc_sc(net, case="min")
    ik_min = net.res_bus_sc["ikss_ka"].copy()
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
        row["detail"] += cap_note
        if end_of_fault and not ik_end[i][1]:
            row["detail"] += f"; {NOT_SETTLED}"
        rows.append(row)
    return pd.DataFrame(rows)
