"""The harmonic impedance scan at the point of connection (PoC)
(datacenter grid readiness issue 12, part 3).

The harmonic screen (``harmonics.py``) takes the grid as Z_sc = U^2 / S_k at
every order. This scan shows what that leaves out: the campus network's own
frequency response, seen from the PoC, with its cables' capacitance and its
capacitor banks, which can form a parallel resonance with the grid:

    Z_poc(h) = [Y(h)^-1]_poc,poc                  (ohm at the PoC voltage)
    f        = h * net.f_hz,  h = 1, 1 + dh, ..., h_max

Y(h) is built here from the pandapower tables, per order h:

* cable: lumped pi, R sqrt(h) + j h X in series, R the 20 degC DC value
  (``cable_r.line_r20``: least damping, and no skin effect counted twice;
  the sqrt(h) term is skin
  effect), j h B / 2 at each end, B = 2 pi f0 C;
* transformer: R sqrt(h) + j h X from vk / vkr at its rated ratio; no
  magnetising branch;
* grid: c Un^2 / S_sc (IEC 60909's equivalent source, c as
  ``island_sc_seq.c_factor``; 1.0 in the normal case) split by the case's
  R/X, R sqrt(h) + j h X, a shunt at its bus;
* capacitor bank: j h B per step in service; shunt reactor: -j B / h;
* series capacitor (GC-01b's marked ``impedance``, ``series_caps.py``):
  R - j Xc / h between its buses, as ``subsync_scan.z_poc``.

So one grid and one bank of Q_c at the PoC resonate at h_r = sqrt(S_sc / (c Q_c)),
and a PoC fed from the grid through a series capacitor alone has its series
resonance (minimum |Z|) at h_r = sqrt(Xc / X_grid).

**Cases.** One scan per short-circuit case (``max``, ``min``, ``normal``) and
per capacitor state: each step count 0..max_step of every switched shunt,
since a part-switched bank is often the state that lands on a characteristic
order. With more combinations than ``MAX_CAP_STATES``, all-in, all-out and
each shunt stepped alone with the others in are scanned, and a note says so.

**Resonance rows.** A local maximum of |Z| counts only when it stands at least
``PEAK_RATIO`` times above the higher of its two neighbouring minima (no load
damping is modelled, so every ripple is a local maximum). Its margin is the
distance in orders to the nearest order that counts: 6k +- 1, plus every order
a unit's spectrum injects. Verdict ``flag`` when the margin is below the
grid code's ``harmonic_resonance_clearance_h``, else ``clear``; without that
key the limit is ``DEFAULT_CLEARANCE_H`` and the row is ``assumed``.
Those rows are ``kind`` ``parallel``. When a series capacitor sits in the
PoC's network, each |Z| minimum as prominent (``series_resonances``) is a row of
``kind`` ``series`` too, with its minimum in ``z_peak_ohm``, judged the same way:
a low-impedance resonance on a characteristic order draws that current in.

**Envelope.** For each whole order h, the bounds of R, X and |Z| over every
case and capacitor state and every scan point within h +- 0.5.

**Filters.** ``filters`` puts designed filter banks (``harmonic_filter.py``) in place as shunts, so the
re-scan shows the parallel resonance they shift below their tuning.

Screening only.

Pure numpy and pandas; no engine import.
"""
from __future__ import annotations

import dataclasses
import itertools
import math

import numpy as np
import pandas as pd

from gridspine.schema.contracts import ContractError
from gridspine.static import series_caps as SC
from gridspine.static.branch_years import not_there
from gridspine.static.cable_r import line_r20
from gridspine.static.harmonics import H_MAX
from gridspine.static.island_sc_seq import c_factor
from gridspine.static.parallel import Stopped
from gridspine.static.switches import in_position, joined, position_text, study_positions

DH = 0.1
#: Short-circuit cases in the order they are scanned.
CASES = ("max", "min", "normal")
#: Above this many capacitor states the scan falls back to all-in, all-out and one shunt stepped at a time.
MAX_CAP_STATES = 64
#: A peak counts only when |Z| stands this many times above the higher of its neighbouring minima.
PEAK_RATIO = 1.5
#: A cable longer than this fraction of a quarter wavelength at h_max * f0 is named in a note.
PI_FRACTION = 0.4
#: The resonance clearance, in orders, when the grid code sets none (demo value).
DEFAULT_CLEARANCE_H = 0.5
TOLERANCE = 1e-9

LABEL = "screening; filter design and the binding answer are a harmonic study with the grid's own impedance loci"

LEDGER = (
    "loads, converters and gensets are left out: no damping, so a peak's height is conservative, and no "
    "detuning by motor or load reactance, so its frequency is approximate",
    f"a resonance peak counts when |Z| stands at least {PEAK_RATIO} times above the higher of its "
    "neighbouring minima (PEAK_RATIO)",
    f"each cable is one lumped pi, valid while it is short against a quarter wavelength at h_max * f0; a "
    f"cable longer than {PI_FRACTION} of that is named in a note (PI_FRACTION)",
    "R rises with sqrt(h) (skin effect) on cables, transformers and the grid; X with h",
    "the grid is IEC 60909's equivalent source c Un^2 / S_sc (c = 1.1 in the max case, 1.0 in the min "
    "case above 1 kV, as island_sc_seq.c_factor), so h_r = sqrt(S_sc / (c Q_c)); the normal case takes c = "
    "1.0 (assumed)",
    "transformers at their rated ratio (no off-nominal correction where a bus's kV differs from the "
    "winding's), without the magnetising branch",
    "a peak at or above h_max is not reported (the scan has no point beyond it)",
    f"with a series capacitor in the PCC's network, each |Z| minimum whose neighbouring maxima both stand "
    f"{PEAK_RATIO} times above it is a resonance row of kind 'series' (z_peak_ohm holds the minimum), "
    "judged like a peak; a shallower minimum, or one at h = 1 or h_max, is not reported. Without one, "
    "minima are not reported",
)

SCAN_COLUMNS = ("case", "cap_state", "h", "f_hz", "r_ohm", "x_ohm", "z_ohm", "label")
ENVELOPE_COLUMNS = ("h", "f_hz", "r_min_ohm", "r_max_ohm", "x_min_ohm", "x_max_ohm", "z_max_ohm", "points",
                    "note", "label")
RESONANCE_COLUMNS = ("case", "cap_state", "kind", "h_r", "f_hz", "z_peak_ohm", "prominence", "nearest_order",
                     "order_set", "margin_h", "limit_h", "verdict", "assumed", "note", "label")

CHARACTERISTIC = "6k±1"
SPECTRUM = "unit spectrum"
SPECTRUM_DEMO = "demo unit spectrum"
NO_NORMAL = "no normal case given (pcc.sk_normal_mva), so it is not scanned"


@dataclasses.dataclass
class ScanStudy:
    scan: pd.DataFrame
    envelope: pd.DataFrame
    resonance: pd.DataFrame
    notes: list


def series_cap_note(names: list) -> str:
    """The note on a series-resonance row: how it is judged and which series capacitors sit in the PCC's network."""
    if not names:
        return ""
    return (f"Judged like a peak. Series {'capacitor' if len(names) == 1 else 'capacitors'} in the PCC's "
            f"network: {', '.join(map(str, names))}.")


def orders(h_max: float = H_MAX, dh: float = DH) -> np.ndarray:
    """The scanned orders 1, 1 + dh, ..., h_max."""
    if dh <= 0 or h_max < 1:
        raise ContractError(f"harmonic scan: need dh > 0 and h_max >= 1, got dh={dh}, h_max={h_max}")
    return np.round(np.arange(1.0, h_max + dh / 2, dh), 9)


def characteristic_orders(h_max: float = H_MAX) -> set:
    """6k +- 1 up to ``h_max``."""
    return {h for k in range(1, int(h_max) // 6 + 2) for h in (6 * k - 1, 6 * k + 1) if h <= h_max}


def _in_service(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["in_service"].astype(bool)] if "in_service" in df.columns else df


def branches(net, f0: float, h_max: float = H_MAX):
    """``(series, notes)``: each in-service cable and transformer as ``(from bus, to bus, r pu, x pu,
    b pu)`` on ``net.sn_mva`` and the bus voltages, at the fundamental."""
    sbase, vn = float(net.sn_mva), net.bus["vn_kv"].astype(float)
    series, notes = [], []
    f_top = h_max * f0
    for _, ln in _in_service(net.line).iterrows():
        a, b = int(ln["from_bus"]), int(ln["to_bus"])
        length, par = float(ln["length_km"]), float(ln.get("parallel", 1) or 1)
        zbase = vn[a] ** 2 / sbase
        r = line_r20(ln) * length / par / zbase   # LG-05: 20 degC DC R; sqrt(h) adds the skin effect once
        x = float(ln["x_ohm_per_km"]) * length / par / zbase
        c = float(ln["c_nf_per_km"]) * 1e-9
        bsh = 2 * math.pi * f0 * c * length * par * zbase
        series.append((a, b, r, x, bsh))
        l_h = float(ln["x_ohm_per_km"]) / (2 * math.pi * f0)
        if c > 0 and l_h > 0:
            quarter = 1.0 / math.sqrt(l_h * c) / (4 * f_top)
            if length > PI_FRACTION * quarter:
                notes.append(f"cable {ln['name']} ({length:g} km) is longer than {PI_FRACTION} of a quarter "
                             f"wavelength at {f_top:g} Hz ({quarter:.3g} km): one lumped pi understates its "
                             f"resonances")
    for _, tr in _in_service(net.trafo).iterrows():
        a, b = int(tr["hv_bus"]), int(tr["lv_bus"])
        par = float(tr.get("parallel", 1) or 1)
        scale = sbase / float(tr["sn_mva"]) * (float(tr["vn_hv_kv"]) / vn[a]) ** 2 / par
        zk, rk = float(tr["vk_percent"]) / 100 * scale, float(tr["vkr_percent"]) / 100 * scale
        series.append((a, b, rk, math.sqrt(max(zk ** 2 - rk ** 2, 0.0)), 0.0))
    return series, notes


#: The old private name, kept for callers that still use it.
_branches = branches


def switched_shunts(net) -> pd.DataFrame:
    """The in-service shunts (capacitor banks and reactors), index the shunt: ``name``, ``bus``,
    ``max_step``, ``q_step_pu`` (load convention: negative is capacitive) on ``net.sn_mva`` at the bus
    voltage, ``g_step_pu``."""
    sh = _in_service(net.shunt)
    if sh.empty:
        return pd.DataFrame(columns=["name", "bus", "max_step", "q_step_pu", "g_step_pu"])
    vn = net.bus["vn_kv"].astype(float)
    sbase = float(net.sn_mva)
    out = pd.DataFrame(index=sh.index)
    out["name"] = sh["name"].astype(str)
    out["bus"] = sh["bus"].astype(int)
    out["max_step"] = sh["max_step"].astype(int) if "max_step" in sh.columns else 1
    ratio = (vn[out["bus"]].to_numpy() / sh["vn_kv"].astype(float).to_numpy()) ** 2 \
        if "vn_kv" in sh.columns else 1.0
    out["q_step_pu"] = sh["q_mvar"].astype(float).to_numpy() * ratio / sbase
    out["g_step_pu"] = sh["p_mw"].astype(float).to_numpy() * ratio / sbase
    return out


def cap_states(shunts: pd.DataFrame) -> tuple[list, list]:
    """``(states, notes)``: each state ``{shunt: steps in service}``. Every combination of 0..max_step
    when there are at most ``MAX_CAP_STATES``; else all-in, all-out and each shunt stepped through its
    steps alone with the others in."""
    if shunts.empty:
        return [{}], []
    idx = list(shunts.index)
    ranges = [range(int(shunts.at[i, "max_step"]) + 1) for i in idx]
    count = math.prod(len(r) for r in ranges)
    if count <= MAX_CAP_STATES:
        return [dict(zip(idx, combo)) for combo in itertools.product(*ranges)], []
    full = {i: int(shunts.at[i, "max_step"]) for i in idx}
    states = [full, {i: 0 for i in idx}]
    for i in idx:
        for s in range(int(shunts.at[i, "max_step"])):
            if {**full, i: s} not in states:
                states.append({**full, i: s})
    note = (f"{count} capacitor states are more than the {MAX_CAP_STATES} the scan steps through in full: scanned "
            f"all in, all out and each shunt stepped alone with the others in ({len(states)} states)")
    return states, [note]


def state_label(shunts: pd.DataFrame, state: dict) -> str:
    """``"C1=2/3;R1=0/1"``, or ``"none"`` without a switched shunt."""
    if not state:
        return "none"
    return ";".join(f"{shunts.at[i, 'name']}={s}/{int(shunts.at[i, 'max_step'])}" for i, s in state.items())


def _component(n: int, edges, start: int) -> list:
    adj = {i: set() for i in range(n)}
    for a, b in edges:
        adj[a].add(b)
        adj[b].add(a)
    seen, stack = {start}, [start]
    while stack:
        for j in adj[stack.pop()]:
            if j not in seen:
                seen.add(j)
                stack.append(j)
    return sorted(seen)


def grid_c(vn_kv: float, case: str) -> float:
    """IEC 60909's voltage factor c for the grid's equivalent source in ``case``; the normal case
    (not an IEC 60909 case) takes 1.0."""
    return c_factor(vn_kv, case) if case in ("max", "min") else 1.0


def poc_component(net, poc_bus: int, series, caps) -> tuple[dict, list, list]:
    """``(pos, series, caps)``: ``{bus: row}`` for each in-service bus the PoC reaches over ``series``
    (``branches``'s), ``caps`` (``series_caps.series_branches``'s) and closed bus-bus switches, and
    those two lists kept to the elements between in-service buses. The buses a closed switch joins
    are one node and have the same row; an open switch is no connection."""
    buses = list(_in_service(net.bus).index)
    at = {b: i for i, b in enumerate(buses)}
    if poc_bus not in at:
        raise ContractError(f"harmonic scan: PoC bus {poc_bus} is not an in-service bus")
    series = [s for s in series if s[0] in at and s[1] in at]
    caps = [c for c in caps if c[0] in at and c[1] in at]
    node = joined(net)
    shut = [(at[b], at[n]) for b, n in node.items() if n != b and b in at and n in at]
    part = _component(len(buses), [(at[a], at[b]) for a, b, *_ in series + caps] + shut, at[poc_bus])
    if not shut:
        return {buses[k]: i for i, k in enumerate(part)}, series, caps
    row = {n: i for i, n in enumerate(sorted({node[buses[k]] for k in part}))}
    return {buses[k]: row[node[buses[k]]] for k in part}, series, caps


def shorted(net, series) -> list:
    """The names of the in-service cables and transformers whose two ends a closed switch joins:
    no current takes their impedance, so the scan leaves it out. ``series`` is ``branches``'s."""
    node = joined(net)
    names = [str(x["name"]) for t in ("line", "trafo") for _, x in _in_service(net[t]).iterrows()]
    return [n for n, (a, b, *_) in zip(names, series) if node[a] == node[b]]


def unreached(net, poc_bus: int, series, caps, filters=None) -> tuple[set, list]:
    """``(buses, notes)``: the in-service buses without a connection to the PoC, and one note for
    each shunt and filter (``z_poc``'s) on one of them: it is not in the scan."""
    pos = poc_component(net, poc_bus, series, caps)[0]
    away = set(_in_service(net.bus).index) - set(pos)
    here = " in this switch position" if (net.switch["et"] == "b").any() else ""

    def said(what, name, bus):
        return (f"{what} {name} at bus {net.bus.at[bus, 'name']} has no connection to the PoC{here} "
                "and is not in the scan")

    sh = _in_service(net.shunt)
    notes = [said("capacitor bank" if float(x["q_mvar"]) < 0 else "shunt reactor", x["name"], int(x["bus"]))
             for _, x in sh[sh["bus"].isin(away)].iterrows()]
    notes += [said("harmonic filter", k + 1, int(bus)) for k, (bus, _) in enumerate(filters or ())
              if int(bus) in away]
    if away:
        names = sorted(str(net.bus.at[b, "name"]) for b in away)
        notes.append(f"bus{'es' if len(names) > 1 else ''} {', '.join(names)} {'have' if len(names) > 1 else 'has'} "
                     f"no connection to the PoC{here}: what stands there is not in the scan")
    return away, notes


def z_poc(net, poc_bus: int, s_sc_mva: float, rx: float, state: dict, shunts: pd.DataFrame,
          hs: np.ndarray, series=None, case: str = "normal", caps=None, filters=None,
          read_buses=None) -> np.ndarray:
    """Complex Z seen from ``poc_bus`` (ohm at its voltage) at each order in ``hs``, for one grid case
    and one capacitor state. ``series`` is ``branches``'s and ``caps`` ``series_caps.series_branches``'s, when
    already built. ``case`` sets the grid's voltage factor c (``grid_c``). ``filters``: ``[(bus, z)]``,
    each a shunt whose ``z(hs)`` gives its complex impedance in ohm at that bus's voltage
    (``harmonic_filter.Filter.z``). ``read_buses``: the transfer impedances from ``poc_bus`` to these buses
    instead, one column each (NaN for a bus without a path)."""
    if series is None:
        series, _ = branches(net, float(net.f_hz))
    if caps is None:
        caps = SC.series_branches(net)
    pos, series, caps = poc_component(net, poc_bus, series, caps)
    m, sbase = len(set(pos.values())), float(net.sn_mva)
    hs = np.asarray(hs, dtype=float)
    sq = np.sqrt(hs)
    y = np.zeros((len(hs), m, m), dtype=complex)

    def shunt(bus, yh):
        if bus in pos:
            y[:, pos[bus], pos[bus]] += yh

    for a, b, r, x, bsh in series:
        if a not in pos:
            continue
        i, j = pos[a], pos[b]
        if i == j:          # a closed switch joins its two ends (``shorted``): its capacitance stays
            y[:, i, i] += 1j * hs * bsh
            continue
        ys = 1.0 / (r * sq + 1j * hs * x)
        y[:, i, i] += ys + 0.5j * hs * bsh
        y[:, j, j] += ys + 0.5j * hs * bsh
        y[:, i, j] -= ys
        y[:, j, i] -= ys
    for a, b, r, x, _ in caps:
        if a not in pos:
            continue
        i, j = pos[a], pos[b]
        if i == j:
            continue
        ys = 1.0 / (r + 1j * x / hs)                               # x = -Xc: -j Xc / h
        y[:, i, i] += ys
        y[:, j, j] += ys
        y[:, i, j] -= ys
        y[:, j, i] -= ys
    grid = 0
    for _, eg in _in_service(net.ext_grid).iterrows():
        bus = int(eg["bus"])
        if bus not in pos:
            continue
        zg = grid_c(float(net.bus.at[bus, "vn_kv"]), case) * sbase / s_sc_mva
        xg = zg / math.sqrt(1.0 + rx ** 2)
        shunt(bus, 1.0 / (rx * xg * sq + 1j * hs * xg))
        grid += 1
    if not grid:
        raise ContractError("harmonic scan: the PoC has no path to the grid")
    for i, steps in state.items():
        if not steps:
            continue
        q = float(shunts.at[i, "q_step_pu"]) * steps
        g = float(shunts.at[i, "g_step_pu"]) * steps
        # load convention: Y = (P - jQ) / V^2; a capacitor's susceptance rises with h, a reactor's falls
        shunt(int(shunts.at[i, "bus"]), g - 1j * q * (hs if q < 0 else 1.0 / hs))
    for bus, z_f in filters or ():
        shunt(int(bus), float(net.bus.at[int(bus), "vn_kv"]) ** 2 / sbase / np.asarray(z_f(hs)))
    e = np.zeros((len(hs), m, 1), dtype=complex)
    e[:, pos[poc_bus], 0] = 1.0
    z = np.linalg.solve(y, e)[:, :, 0] * float(net.bus.at[poc_bus, "vn_kv"]) ** 2 / sbase
    if read_buses is None:
        return z[:, pos[poc_bus]]
    return np.column_stack([z[:, pos[b]] if b in pos else np.full(len(hs), np.nan) for b in read_buses])


def peaks(z: np.ndarray, ratio: float = PEAK_RATIO) -> list:
    """``[(index, prominence)]`` of each local maximum of ``z`` standing at least ``ratio`` times above
    the higher of its neighbouring minima (the lowest point on each side before a higher one)."""
    out = []
    for i in range(1, len(z) - 1):
        if not (z[i] > z[i - 1] and z[i] >= z[i + 1]):
            continue
        j, lo = i - 1, z[i]
        while j >= 0 and z[j] <= z[i]:
            lo = min(lo, z[j])
            j -= 1
        k, ro = i + 1, z[i]
        while k < len(z) and z[k] <= z[i]:
            ro = min(ro, z[k])
            k += 1
        base = max(lo, ro)
        if base > 0 and z[i] / base >= ratio - TOLERANCE:
            out.append((i, float(z[i] / base)))
    return out


def nearest_order(h_r: float, spectrum_orders=(), h_max: float = H_MAX, demo: bool = False) -> tuple[int, str]:
    """``(order, which set)``: the order that counts nearest to ``h_r``, from 6k +- 1 and the units'
    spectra; the set names where that order comes from (``demo``: the spectra include a topology's
    demo default)."""
    char, spec = characteristic_orders(h_max), {int(h) for h in spectrum_orders}
    best = min(char | spec, key=lambda h: (abs(h - h_r), h))
    sets = [name for name, s in ((CHARACTERISTIC, char), (SPECTRUM_DEMO if demo else SPECTRUM, spec))
            if best in s]
    return best, " and ".join(sets)


#: The verdict of a resonance that keeps its distance.
CLEAR = "clear"


def judge(margin_h: float, limit_h: float) -> str:
    """``flag`` when the resonance is closer than ``limit_h`` to an order that counts, else ``clear``."""
    return CLEAR if margin_h >= limit_h - TOLERANCE else "flag"


def envelope(scan: pd.DataFrame, f0: float, h_max: float = H_MAX) -> pd.DataFrame:
    """Per whole order h, the bounds of R, X and |Z| over every scan row within h +- 0.5."""
    rows = []
    for h in range(1, int(h_max) + 1):
        near = scan[(scan["h"] >= h - 0.5 - TOLERANCE) & (scan["h"] <= h + 0.5 + TOLERANCE)]
        if near.empty:
            continue
        rows.append({"h": h, "f_hz": h * f0, "r_min_ohm": near["r_ohm"].min(), "r_max_ohm": near["r_ohm"].max(),
                     "x_min_ohm": near["x_ohm"].min(), "x_max_ohm": near["x_ohm"].max(),
                     "z_max_ohm": near["z_ohm"].max(), "points": len(near)})
    return pd.DataFrame(rows, columns=[c for c in ENVELOPE_COLUMNS if c not in ("note", "label")])


def series_resonances(hs: np.ndarray, mag: np.ndarray) -> list:
    """``[(index, prominence)]`` of each low-impedance (series) resonance in ``mag``: a local minimum
    whose neighbouring maxima both stand at least ``PEAK_RATIO`` times above it (``peaks`` on 1/|Z|).
    A minimum at the first or last scanned order is not reported."""
    return peaks(1.0 / np.maximum(mag, 1e-300))


def impedance_scan(net, poc_bus: int, cases: dict, *, spectrum_orders=(), spectrum_demo: bool = False,
                   limit_h: float | None = None, limit_assumed: bool = False, notes=(), h_max: float = H_MAX,
                   dh: float = DH, filters=None) -> ScanStudy:
    """The scan of ``net`` from ``poc_bus`` for each case in ``cases`` (``{case: (s_sc_mva, rx)}``) and
    each capacitor state. ``limit_h`` is the grid code's clearance; None takes ``DEFAULT_CLEARANCE_H``
    and marks every resonance row ``assumed``, as does ``limit_assumed`` (a limit that is not the
    code's). A row whose nearest order is only in a demo spectrum (``spectrum_demo``) is ``assumed``
    too. ``notes`` are carried onto the envelope and resonance rows. ``filters`` (``z_poc``'s) are in
    place in every case and capacitor state."""
    caps = SC.series_branches(net)
    f0 = float(net.f_hz)
    hs = orders(h_max, dh)
    series, line_notes = branches(net, f0, h_max)
    away, away_notes = unreached(net, poc_bus, series, caps, filters)
    shunts = switched_shunts(net)
    shunts = shunts[~shunts["bus"].isin(away)]          # without a path it is no state of this scan
    states, state_notes = cap_states(shunts)
    short = shorted(net, series)
    if short:
        line_notes = [*line_notes, f"a closed switch joins the two ends of {', '.join(short)}: "
                                   "its impedance is left out, a cable's capacitance stays"]
    notes = [*notes, *state_notes, *line_notes, *away_notes]
    note = "; ".join(notes)
    limit = DEFAULT_CLEARANCE_H if limit_h is None else float(limit_h)
    assumed = limit_h is None or limit_assumed

    near = sorted({c[4] for c in caps if c[0] in poc_component(net, poc_bus, series, caps)[0]})
    series_note = series_cap_note(near)
    frames, res = [], []
    for case, (s_sc, rx) in cases.items():
        if not (s_sc and s_sc > 0) or rx is None or rx < 0:
            raise ContractError(f"harmonic scan: case {case} needs S_sc > 0 and R/X >= 0, got {s_sc}, {rx}")
        for state in states:
            label = state_label(shunts, state)
            z = z_poc(net, poc_bus, float(s_sc), float(rx), state, shunts, hs, series, case, caps, filters)
            mag = np.abs(z)
            frames.append(pd.DataFrame({"case": case, "cap_state": label, "h": hs, "f_hz": hs * f0,
                                        "r_ohm": z.real, "x_ohm": z.imag, "z_ohm": mag, "label": LABEL}))
            found = [(i, prom, "parallel") for i, prom in peaks(mag)]
            if near:
                found += [(i, prom, "series") for i, prom in series_resonances(hs, mag)]
            for i, prom, kind in sorted(found):
                h_r = float(hs[i])
                order, which = nearest_order(h_r, spectrum_orders, h_max, spectrum_demo)
                margin = abs(h_r - order)
                res.append({"case": case, "cap_state": label, "kind": kind, "h_r": h_r, "f_hz": h_r * f0,
                            "z_peak_ohm": float(mag[i]), "prominence": prom, "nearest_order": order,
                            "order_set": which, "margin_h": margin, "limit_h": limit,
                            "verdict": judge(margin, limit), "assumed": assumed or which == SPECTRUM_DEMO,
                            "note": "; ".join(filter(None, [
                                "the grid code sets no resonance clearance; demo default" if limit_h is None
                                else "",
                                series_note if kind == "series" else "",
                                note])),
                            "label": LABEL})
    scan = pd.concat(frames, ignore_index=True).reindex(columns=list(SCAN_COLUMNS)) if frames \
        else pd.DataFrame(columns=list(SCAN_COLUMNS))
    env = envelope(scan, f0, h_max)
    env["note"], env["label"] = note, LABEL
    return ScanStudy(scan=scan, envelope=env.reindex(columns=list(ENVELOPE_COLUMNS)),
                     resonance=pd.DataFrame(res, columns=list(RESONANCE_COLUMNS)), notes=notes)


#: The scans (switch positions x capacitor states x grid cases) one study of a campus with switches
#: makes at most. A count, so that the same campus gives the same result on every machine.
MAX_SCANS = 512
#: The first column of the scan and resonance rows of a campus with switches, and its value in the
#: position the campus file states.
POSITION, NORMAL = "position", "normal"
NOT_SCANNED = "not evaluated"
#: ``position`` of the row that stands for the positions not scanned, when no other row says so.
UNSCANNED = "not scanned"
#: On a row that would read clear while positions are not scanned; the row ``UNSCANNED`` says which and why.
HELD_BACK = "Not judged: not every switch position is scanned"


def _scans(net, poc_bus: int, cases) -> int:
    """How many scans ``impedance_scan`` makes of ``net``."""
    series, _ = branches(net, float(net.f_hz))
    away, _ = unreached(net, poc_bus, series, SC.series_branches(net))
    shunts = switched_shunts(net)
    return len(cap_states(shunts[~shunts["bus"].isin(away)])[0]) * len(cases)


def _alone(net, poc_bus: int, filters=None) -> bool:
    """True when nothing of the site is connected to the PoC in ``net``: no cable, transformer,
    series capacitor, shunt or filter (``z_poc``'s). Then there is nothing to scan."""
    series, _ = branches(net, float(net.f_hz))
    pos, series, caps = poc_component(net, poc_bus, series, SC.series_branches(net))
    shunts = _in_service(net.shunt)["bus"].isin(list(pos)).any()
    return not (shunts or any(a in pos for a, *_ in series + caps) or any(int(b) in pos for b, _ in filters or ()))


def _refusal(net) -> str:
    """Why ``net`` cannot be scanned, in words for the page: the engine's own text names lists and functions."""
    def caps(names):
        return f"series capacitor{'s' if len(names) > 1 else ''} " + ", ".join(f"“{n}”" for n in names)

    out, across = SC.out_of_service(net), SC.switched_across(net)
    if out:
        return f"the {caps(out)} {'are' if len(out) > 1 else 'is'} out of service"
    if across:
        return f"a closed switch bypasses the {caps(across)}"
    return "the scan cannot be made in this switch position"


#: How many positions that were not scanned are named; the rest is counted.
NAMED = 5


def _not_scanned(labels, more, limit: bool, most: int = MAX_SCANS) -> str:
    """What stands on every row that would read clear while positions are not scanned ("" when all
    are): the positions ``labels``, ``more`` that are not listed (None: too many to count), why, what
    it means and what to do. ``limit``: one of the named ones was left out for the limit of ``most`` scans."""
    if not labels and more == 0:
        return ""
    limit = limit or more != 0
    shown = labels[:NAMED]
    rest = None if more is None else len(labels) - len(shown) + more
    many = rest is None or len(shown) + rest > 1
    if rest is None:
        names = "switch positions " + "; ".join([*shown, "and more than can be listed"])
    elif not shown:
        names = f"{rest} switch position{'s' if many else ''}"
    else:
        names = f"switch position{'s' if many else ''} " + "; ".join([*shown, *([f"and {rest} more"] if rest else [])])
    why = (f"the scan stops at {most:,} scans (switch positions x capacitor states x grid cases)" if limit
           else "the scan could not be made there (the notes say why)")
    return (f"Not scanned: {names}, because {why}, so a resonance there is "
            f"not known. Have {'them' if many else 'it'} covered by a harmonic study, or forbid "
            f"{'them' if many else 'it'} with an interlock.")


#: How many notes a scan over switch positions carries; the rest is counted.
MAX_NOTES = 60


def _capped(notes: list, keep) -> list:
    """``notes``, at most ``MAX_NOTES`` of them and every one of ``keep`` (an open question, or a list of
    them): the open questions stay, the last note counts the rest."""
    keep = [k for k in ([keep] if isinstance(keep, str) else keep) if k]
    if len(notes) <= max(MAX_NOTES, len(keep)):
        return notes
    first = [n for n in notes if n not in keep][:max(0, MAX_NOTES - 1 - len(keep))]
    left = len(notes) - len(first) - len(keep)
    return [*first, *keep, f"{left:,} more notes of this kind are left out"]


def campus_scan(campus, poc_bus: int, cases: dict, *, notes=(), should_stop=None, most=None, cap=True,
                **kw) -> ScanStudy:
    """``impedance_scan`` of a built campus. Without switches it is that scan of its net.

    With switches every position the interlocks allow is scanned, also those they allow only while
    one transformer or cable is out, with that element out (``static/switches.study_positions``).
    The rows of the scan and of the resonances get ``position`` as their first column; the envelope
    is over all positions. Above ``MAX_SCANS`` the normal position and those with one operation are
    scanned, as far as the limit goes. While a position is not scanned no resonance reads clear:
    it reads ``NOT_SCANNED``, and one more row (``position`` ``UNSCANNED``, no figures) names the
    positions, the reason and what to do. A flag stays whatever is left out. At most ``MAX_NOTES``
    notes are kept, and the envelope carries them on its first row only. ``should_stop()`` is asked
    before each position (``parallel.Stopped``, no result). ``most`` is the limit in place of
    ``MAX_SCANS``, for a caller that scans several states of the network and shares the limit among them; such a caller caps the notes itself, once (``cap`` False)."""
    if not campus.switches:
        return impedance_scan(campus.net, poc_bus, cases, notes=notes, **kw)
    most = max(1, MAX_SCANS if most is None else most)
    absent = sorted(not_there(campus))  # not built in this period: out for the interlocks already
    ways, total = study_positions(campus, max(1, most // max(1, len(cases))), absent)
    placed, room, said, over, failed = [], most, [], [], []
    def ask():
        if should_stop is not None and should_stop():
            raise Stopped("the harmonic scan was stopped")

    for position, out in ways:
        ask()
        moved = {k: p for k, p in position.items() if p != campus.switches[k]["normal_position"]}
        label = position_text(moved, out) or NORMAL
        net = in_position(campus, position, out, absent).net
        try:
            need = _scans(net, poc_bus, cases)
        except ContractError:                  # a closed switch across a series capacitor, in this position only
            said.append(f"{label[0].upper()}{label[1:]}: not scanned, because {_refusal(net)}.")
            failed.append(label)
            continue
        if _alone(net, poc_bus, kw.get("filters")):
            said.append(f"{label}: nothing of the site is connected to the PoC, so there is nothing to scan")
            continue
        if need > room:
            over.append(label)
            continue
        room -= need
        placed.append((label, net))
    open_question = _not_scanned([*over, *failed], None if total is None else total - len(ways), bool(over), most)
    studies = []
    for label, net in placed:
        ask()
        studies.append((label, impedance_scan(net, poc_bus, cases, notes=notes, **kw)))
    common = set.intersection(*(set(st.notes) for _, st in studies)) if studies else set()
    all_notes = list(dict.fromkeys(
        [n if n in common else f"{label}: {n}" for label, st in studies for n in st.notes] + said
        + ([open_question] if open_question else [])))
    if not placed and not open_question:
        open_question = "Not scanned: no switch position has anything of the site connected to the PoC."
        all_notes.append(open_question)
    if cap:
        all_notes = _capped(all_notes, open_question)
    scan = pd.concat([st.scan.assign(**{POSITION: label}) for label, st in studies] or
                     [pd.DataFrame(columns=[POSITION, *SCAN_COLUMNS])], ignore_index=True)
    res = pd.concat([st.resonance.assign(**{POSITION: label}) for label, st in studies] or
                    [pd.DataFrame(columns=[POSITION, *RESONANCE_COLUMNS])], ignore_index=True)
    if open_question:
        clear = res["verdict"] == "clear"
        res["note"] = res["note"].astype(object)
        res.loc[clear, "note"] = [f"{n}; {HELD_BACK}" if n else HELD_BACK for n in res.loc[clear, "note"]]
        res.loc[clear, "verdict"] = NOT_SCANNED
    if open_question:
        # the open question has its own row, so that no reader takes the table as complete; it says it once in full
        res = pd.concat([res, pd.DataFrame([{POSITION: UNSCANNED, "verdict": NOT_SCANNED, "note": open_question,
                                             "label": LABEL}])], ignore_index=True)
    f0 = float(campus.net.f_hz)
    env = envelope(scan.drop(columns=[POSITION], errors="ignore"), f0, kw.get("h_max", H_MAX))
    env["note"], env["label"] = "", LABEL
    if len(env):
        env.loc[env.index[0], "note"] = "; ".join(all_notes)
    return ScanStudy(scan=scan[[POSITION, *SCAN_COLUMNS]], envelope=env.reindex(columns=list(ENVELOPE_COLUMNS)),
                     resonance=res[[POSITION, *RESONANCE_COLUMNS]], notes=all_notes)


def states_scan(states: list, poc_bus: int, cases: dict, *, notes=(), should_stop=None, **kw) -> ScanStudy:
    """The scan of ``[(state of the network, its campus)]`` (``branch_years.states``) as one study.

    Without switches it is ``merge_states`` of each state's ``impedance_scan``. With switches each state
    is scanned in the switch positions of its own campus (``campus_scan``), and ``MAX_SCANS`` is shared
    among the states, at least one scan each; a state beyond that is not scanned. While a position of
    one state, or a state, is not scanned no resonance of any state reads clear, and the row that says
    so names the state, as does every note that holds for one state only. The notes are capped once, over all states, and stand on the envelope's first row."""
    f0 = float(states[0][1].net.f_hz)
    if not any(here.switches for _, here in states):
        return merge_states([(state, impedance_scan(here.net, poc_bus, cases, notes=notes, **kw))
                             for state, here in states], f0, kw.get("h_max", H_MAX))
    if len(states) == 1 and not states[0][0]:
        return campus_scan(states[0][1], poc_bus, cases, notes=notes, should_stop=should_stop, **kw)
    most = max(1, MAX_SCANS // len(states))
    studies, left_out = [], [state for state, _ in states[MAX_SCANS:]]
    for state, here in states[:MAX_SCANS]:
        studies.append((state, campus_scan(here, poc_bus, cases, notes=notes, should_stop=should_stop,
                                           most=most, cap=False, **kw)))

    def said(state, text):
        return f"{state[0].upper()}{state[1:]}: {text}"

    given = set(notes)

    scans, rows, all_notes, open_questions = [], [], [], []
    for state, st in studies:
        scan, res = st.scan.copy(), st.resonance.copy()
        for df in (scan, res):
            caps = df["cap_state"].astype(object)
            figures = caps.notna()
            df.loc[figures, "cap_state"] = [state if c == "none" else f"{state};{c}" for c in caps[figures].astype(str)]
        open_row = res[POSITION] == UNSCANNED
        res["note"] = res["note"].astype(object)
        res.loc[open_row, "note"] = [said(state, n) for n in res.loc[open_row, "note"]]
        open_questions += list(res.loc[open_row, "note"])
        # what the scan of this state says holds for this state only; the notes handed in hold for all
        all_notes += [n if n in given else said(state, n) for n in st.notes]
        scans.append(scan)
        rows.append(res)
    if left_out:
        text = (f"Not scanned: {len(left_out):,} of the {len(states):,} states of the network, because the scan "
                f"stops at {MAX_SCANS:,} scans, so a resonance there is not known. Have them covered by a "
                "harmonic study.")
        open_questions.append(text)
        rows.append(pd.DataFrame([{POSITION: UNSCANNED, "verdict": NOT_SCANNED, "note": text, "label": LABEL}]))
    scan, res = pd.concat(scans, ignore_index=True), pd.concat(rows, ignore_index=True)
    if open_questions:
        clear = res["verdict"] == "clear"
        res["note"] = res["note"].astype(object)
        res.loc[clear, "note"] = [f"{n}; {HELD_BACK}" if isinstance(n, str) and n else HELD_BACK
                                  for n in res.loc[clear, "note"]]
        res.loc[clear, "verdict"] = NOT_SCANNED
    all_notes = _capped(list(dict.fromkeys([*all_notes, *open_questions])), open_questions)
    env = envelope(scan, f0, kw.get("h_max", H_MAX))
    env["note"], env["label"] = "", LABEL
    if len(env):
        env.loc[env.index[0], "note"] = "; ".join(all_notes)
    return ScanStudy(scan=scan[[POSITION, *SCAN_COLUMNS]], envelope=env.reindex(columns=list(ENVELOPE_COLUMNS)),
                     resonance=res[[POSITION, *RESONANCE_COLUMNS]], notes=all_notes)


def merge_states(studies: list, f0: float, h_max: float = H_MAX) -> ScanStudy:
    """One study from ``[(state of the network, its ScanStudy)]``: the state stands in front of each row's
    capacitor state, and the envelope holds every state."""
    if len(studies) == 1 and not studies[0][0]:
        return studies[0][1]

    def named(df, text):
        caps = df["cap_state"].astype(str)
        return df.assign(cap_state=(f"{text};" + caps).where(caps != "none", text))

    notes = list(dict.fromkeys(x for _, s in studies for x in s.notes))
    scan = pd.concat([named(s.scan, t) for t, s in studies], ignore_index=True)
    env = envelope(scan, f0, h_max)
    env["note"], env["label"] = "; ".join(notes), LABEL
    return ScanStudy(scan=scan, envelope=env.reindex(columns=list(ENVELOPE_COLUMNS)),
                     resonance=pd.concat([named(s.resonance, t) for t, s in studies], ignore_index=True), notes=notes)


def campus_cases(campus) -> tuple[int, dict, list]:
    """``(PoC bus index, {case: (s_sc_mva, rx)}, notes)`` of a built campus: max and min from its
    grid, normal from the optional ``pcc.sk_normal_mva`` / ``rx_normal`` (not scanned without it)."""
    net = campus.net
    eg = _in_service(net.ext_grid)
    if eg.empty:
        raise ContractError("harmonic scan: the campus has no grid connection")
    eg = eg.iloc[0]
    bus = int(eg["bus"])
    cases = {"max": (float(eg["s_sc_max_mva"]), float(eg["rx_max"])),
             "min": (float(eg["s_sc_min_mva"]), float(eg["rx_min"]))}
    p = campus.params
    pcc = str(net.bus.at[bus, "name"])

    def param(name):
        row = p[(p["element"] == pcc) & (p["param"] == name)]
        return float(row["value"].iloc[0]) if len(row) else None

    sk, rx = param("sk_normal_mva"), param("rx_normal")
    if sk is None:
        return bus, cases, [NO_NORMAL]
    cases["normal"] = (sk, rx)
    return bus, {c: cases[c] for c in CASES if c in cases}, []


def clearance_from_profile(profile: dict | None) -> tuple[float | None, list]:
    """The profile's ``harmonic_resonance_clearance_h`` and where it comes from:
    ``(value or None, [{"key", "clause", "source"}])``."""
    lim = (profile or {}).get("harmonic_resonance_clearance_h")
    if not isinstance(lim, dict):
        return None, []
    return float(lim["value"]), [{"key": "harmonic_resonance_clearance_h", "clause": lim.get("clause"),
                                  "source": lim.get("source")}]
