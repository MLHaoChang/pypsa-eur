# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Engine check E2: outages of the 39-bus case against power flows written out
here in numpy. Every outage is solved again on a grid that is built without the
branch, so neither the outage factors nor pandapower's solver is trusted.
"""

import math
from itertools import combinations

import numpy as np
import pytest

from gridspine.ingest.pandapower_source import load_case39_res, registry_from_net
from gridspine.static import contingency, lodf
from gridspine.static.contingency_set import branch_contingencies
from gridspine.static.loadflow import apply_snapshot
from tests.gridspine.test_shortcircuit import _hour_tables

BASE = 100.0


def _grid():
    net = load_case39_res()
    registry = registry_from_net(net)
    dispatch, loads = _hour_tables(net, registry)
    apply_snapshot(net, dispatch, loads, 0, registry)
    return net, dispatch, loads, registry


def _branches(net):
    """(from, to, r, x, b, ratio, shift, rated current) in pu, lines first."""
    at = {b: i for i, b in enumerate(net.bus.index)}
    kv = net.bus["vn_kv"]
    out = []
    for line in net.line.itertuples():
        u = kv[line.from_bus]
        z = u**2 / BASE
        r, x = (
            line.r_ohm_per_km * line.length_km / z,
            line.x_ohm_per_km * line.length_km / z,
        )
        b = 2 * math.pi * net.f_hz * line.c_nf_per_km * 1e-9 * line.length_km * z
        rated = math.sqrt(3) * u * line.max_i_ka / BASE
        out.append((at[line.from_bus], at[line.to_bus], r, x, b, 1.0, 0.0, rated))
    for t in net.trafo.itertuples():
        z, r = t.vk_percent / t.sn_mva, t.vkr_percent / t.sn_mva
        steps = 0.0 if math.isnan(t.tap_pos) else t.tap_pos - t.tap_neutral
        tap = 1.0 + (steps * t.tap_step_percent / 100.0 if steps else 0.0)
        ratio = tap * t.vn_hv_kv / kv[t.hv_bus]
        x = math.copysign(math.sqrt(z * z - r * r), z)
        # the case carries line charging of a transformer as a negative no-load current
        b = -t.i0_percent / 100.0 * t.sn_mva / BASE
        shift = math.radians(t.shift_degree)
        out.append((at[t.hv_bus], at[t.lv_bus], r, x, b, ratio, shift, t.sn_mva / BASE))
    return out


def _injections(net):
    at = {b: i for i, b in enumerate(net.bus.index)}
    s = np.zeros(len(at), dtype=complex)
    for load in net.load.itertuples():
        s[at[load.bus]] -= complex(load.p_mw, load.q_mvar) * load.scaling / BASE
    for unit in net.sgen[net.sgen["in_service"]].itertuples():
        s[at[unit.bus]] += complex(unit.p_mw, unit.q_mvar) * unit.scaling / BASE
    held = {}
    for g in net.gen[net.gen["in_service"]].itertuples():
        s[at[g.bus]] += g.p_mw / BASE
        held[at[g.bus]] = g.vm_pu
    grid = net.ext_grid.iloc[0]
    slack = at[grid["bus"]]
    held[slack] = grid["vm_pu"]
    return s, held, slack


def _connected(n, branches):
    seen, todo = {0}, [0]
    while todo:
        k = todo.pop()
        for f, t, *_ in branches:
            for a, b in ((f, t), (t, f)):
                if a == k and b not in seen:
                    seen.add(b)
                    todo.append(b)
    return len(seen) == n


def _newton(branches, s, held, slack, v):
    n = len(s)
    y = np.zeros((n, n), dtype=complex)
    ends = []
    for f, t, r, x, b, ratio, shift, _ in branches:
        series, a = 1.0 / complex(r, x), ratio * np.exp(1j * shift)
        m = np.array(
            [
                [(series + 0.5j * b) / ratio**2, -series / np.conj(a)],
                [-series / a, series + 0.5j * b],
            ]
        )
        y[np.ix_([f, t], [f, t])] += m
        ends.append(m)
    v = np.array(
        [held.get(i, abs(v[i])) * np.exp(1j * np.angle(v[i])) for i in range(n)]
    )
    angles = [i for i in range(n) if i != slack]
    sizes = [i for i in range(n) if i not in held]
    for _ in range(30):
        i = y @ v
        miss = v * np.conj(i) - s
        f = np.r_[miss[angles].real, miss[sizes].imag]
        if abs(f).max() < 1e-11:
            break
        unit = v / abs(v)
        d_angle = 1j * np.diag(v) @ np.conj(np.diag(i) - y @ np.diag(v))
        d_size = np.diag(v) @ np.conj(y @ np.diag(unit)) + np.diag(
            np.conj(i)
        ) @ np.diag(unit)
        jac = np.block(
            [
                [
                    d_angle[np.ix_(angles, angles)].real,
                    d_size[np.ix_(angles, sizes)].real,
                ],
                [
                    d_angle[np.ix_(sizes, angles)].imag,
                    d_size[np.ix_(sizes, sizes)].imag,
                ],
            ]
        )
        step = np.linalg.solve(jac, -f)
        a, m = np.angle(v), abs(v)
        a[angles] += step[: len(angles)]
        m[sizes] += step[len(angles) :]
        v = m * np.exp(1j * a)
    else:
        raise AssertionError("the reference power flow did not converge")
    from_side = [
        abs(m[0] @ v[[b[0], b[1]]]) / b[7] * 100.0 for m, b in zip(ends, branches)
    ]
    return v, max(from_side)


def _dc_flows(branches, p, slack, out=()):
    """The flows in MW of the DC model built without the branches ``out``."""
    n = len(p)
    b, p = np.zeros((n, n)), p.copy()
    kept = [k for k in range(len(branches)) if k not in out]
    for k in kept:
        f, t, _, x, _, ratio, shift, _ = branches[k]
        y = 1.0 / x / ratio
        b[np.ix_([f, t], [f, t])] += y * np.array([[1, -1], [-1, 1]])
        p[f] += y * shift
        p[t] -= y * shift
    free = [i for i in range(n) if i != slack]
    theta = np.zeros(n)
    theta[free] = np.linalg.solve(b[np.ix_(free, free)], p[free])
    flows = np.zeros(len(branches))
    for k in kept:
        f, t, _, x, _, ratio, shift, _ = branches[k]
        flows[k] = (theta[f] - theta[t] - shift) / x / ratio * BASE
    return flows


def test_every_single_outage_is_the_power_flow_without_that_branch():
    net, dispatch, loads, registry = _grid()
    cset = branch_contingencies(net)
    rows = contingency.screen_n1(net, cset, dispatch, loads, 0, registry).set_index(
        "contingency_id"
    )
    branches = _branches(net)
    s, held, slack = _injections(net)
    v0, _ = _newton(branches, s, held, slack, np.ones(len(s), dtype=complex))
    place = {("line", i): k for k, i in enumerate(net.line.index)}
    place |= {("trafo", i): len(net.line) + k for k, i in enumerate(net.trafo.index)}
    islanded = 0
    for c in cset.itertuples():
        row = rows.loc[c.contingency_id]
        left = [
            b
            for k, b in enumerate(branches)
            if k != place[c.element_type, c.element_index]
        ]
        assert row["islanded"] == (not _connected(len(s), left)), c.contingency_id
        if row["islanded"]:
            islanded += 1
            continue
        v, loading = _newton(left, s, held, slack, v0)
        assert row["converged"], c.contingency_id
        assert row["min_vm_pu"] == pytest.approx(abs(v).min(), abs=1e-8)
        assert row["max_vm_pu"] == pytest.approx(abs(v).max(), abs=1e-8)
        assert row["max_branch_loading_pct"] == pytest.approx(loading, rel=1e-8)
    assert islanded == 11 and len(cset) == 46


def test_single_and_double_outage_factors_are_the_flows_without_those_branches():
    net, *_ = _grid()
    state = lodf.dc_base(net)
    branches = _branches(net)
    s, _, slack = _injections(net)
    n = len(s)
    assert state.flows_mw == pytest.approx(_dc_flows(branches, s.real, slack), abs=1e-6)
    pairs = islanded = 0
    for out in [(k,) for k in range(len(branches))] + list(
        combinations(range(len(branches)), 2)
    ):
        left = [b for k, b in enumerate(branches) if k not in out]
        whole = _connected(n, left)
        if len(out) == 1:
            assert state.islanding[out[0]] == (not whole)
            flows = lodf.n1_dc_flows(state, out[0]) if whole else None
        else:
            flows, cut = lodf.n2_dc_flows(state, *out)
            assert cut == (not whole), out
            pairs += 1
            islanded += cut
        if whole:
            assert flows == pytest.approx(
                _dc_flows(branches, s.real, slack, out), abs=1e-6
            ), out
    assert pairs == 1035 and islanded == 473
