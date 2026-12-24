"""Seed the AC power flow when a transformer shifts phase (owner decision DGS-SEED-1).

PowerFactory Dyn-type transformers import as a pypsa ``phase_shift`` of
30° x clock number (as pandapower maps them); PSS/E and PLEXOS imports can
carry shifts too. Newton-Raphson from a flat start (every angle 0) can
diverge on such a network, while a linear power flow followed by
``pf(use_seed=True)`` converges. Networks without an active shifting
transformer keep the flat-start call exactly as the caller wrote it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext

import numpy as np
import pandas as pd

from services.solver import open_branches

open_branches.install()

#: Least shortage (MW) of a part without a generator that counts: more than a solve's rounding.
SHORT_MW = 1e-3


def phase_shift_transformers(network, snapshots=None) -> list[str]:
    """Transformers active in ``snapshots`` whose ``phase_shift % 360 != 0``.

    Activity is PyPSA's own (``active`` plus build year and lifetime per
    investment period on a multi-period network), the same mask its
    power flow uses.
    """
    t = network.transformers
    if t.empty:
        return []
    shifted = (t["phase_shift"].fillna(0.0).astype(float) % 360.0) != 0.0
    if not shifted.any():
        return []
    periods = None
    snaps = network.snapshots if snapshots is None else snapshots
    if getattr(snaps, "nlevels", 1) > 1:
        periods = list(dict.fromkeys(snaps.get_level_values(0)))
    active = (
        network.components["Transformer"]
        .get_active_assets(investment_period=periods)
        .reindex(t.index)
        .fillna(False)
        .astype(bool)
    )
    return list(t.index[shifted & active])


def run_pf(
    network,
    phase: Callable[[str], None] | None = None,
    after_solve: bool = False,
    **pf_kwargs,
):
    """``network.pf(**pf_kwargs)``, seeded by ``lpf()`` when a transformer shifts phase.

    ``after_solve``: the flow of a solved dispatch, so what could carry nothing in the solve is out of the flow
    too (``_flow_by_opening``). A flow of its own reads no limits: an imported branch without a rating has size 0.

    Without an active shifting transformer this is exactly
    ``network.pf(**pf_kwargs)``. With one, it runs ``network.lpf()`` on the
    same snapshots and then ``pf`` with ``use_seed=True``, and says so
    through ``phase``. When ``lpf()`` raises or leaves a non-finite angle,
    it logs that and makes the caller's unseeded call instead.

    Known edge (``.scratch/dgs-seed/01-*``): a loop of a shifted and an
    unshifted parallel path was reported to converge flat but not seeded. A
    seeded ``pf`` that leaves snapshots unconverged is returned as is; there
    is no flat retry today.

    Returns ``(pf_result, seeded_by)``: ``seeded_by`` lists the transformers
    that triggered the seed, empty for a flat start
    (no shift, or the seed skipped).
    """
    if after_solve:
        return _flow_by_opening(network, phase, **pf_kwargs)
    # Both callers repair already; repeating it here keeps this solve site
    # self-contained (link-port guard, study harness #42). Idempotent: a
    # healthy network gets nothing added.
    from services.solver.link_ports import ensure_link_port_frames

    ensure_link_port_frames(network)
    shifted = phase_shift_transformers(network, pf_kwargs.get("snapshots"))
    if not shifted:
        return network.pf(**pf_kwargs), []
    lpf_kwargs = (
        {"snapshots": pf_kwargs["snapshots"]} if "snapshots" in pf_kwargs else {}
    )
    # A seed that fails or is not finite must not cost the flow its flat
    # start: fall back to the caller's own call (GK A on #1663).
    try:
        network.lpf(**lpf_kwargs)
        v_ang = network.buses_t.v_ang
        if "snapshots" in pf_kwargs:
            v_ang = v_ang.reindex(pf_kwargs["snapshots"])
        finite = np.isfinite(v_ang.to_numpy(dtype=float)).all()
        problem = None if finite else "lpf() left non-finite voltage angles"
    except Exception as exc:
        problem = f"lpf() raised {type(exc).__name__}: {exc}"
    if problem is not None:
        if phase is not None:
            phase(f"AC PF seed skipped ({problem}); flat start.")
        return network.pf(**pf_kwargs), []
    if phase is not None:
        names = ", ".join(map(str, shifted[:5])) + ("..." if len(shifted) > 5 else "")
        phase(
            f"AC PF seeded: lpf() then pf(use_seed=True), since {len(shifted)} "
            f"transformer(s) shift phase ({names})."
        )
    return network.pf(**{**pf_kwargs, "use_seed": True}), shifted


def _flow_by_opening(network, phase, **pf_kwargs):
    """``run_pf`` with every line and transformer that can carry nothing taken out in the hours it can't, as the
    solve did (`open_branches`). One flow per group of hours with the same ones out."""
    sns = pf_kwargs.pop("snapshots", network.snapshots)
    groups = open_branches.by_opening(network, sns)
    if not any(gone for _hours, gone in groups):
        return run_pf(network, phase, snapshots=sns, **pf_kwargs)
    say = phase or (lambda _text: None)
    names = open_branches.named(
        sorted({branch for _, gone in groups for branch in gone})
    )
    say(f"AC PF: left out in the snapshots in which they can carry nothing: {names}.")
    results, seeded_by, flows = [], [], []
    for hours, gone in groups:
        with open_branches.without(network, gone):
            with _stand_ins(network) if gone else nullcontext({}) as parts:
                result, seeded = run_pf(network, phase, snapshots=hours, **pf_kwargs)
                _mark_shortages(network, hours, parts, result, say)
            results.append(result)
            seeded_by += [name for name in seeded if name not in seeded_by]
            # The next flow drops the columns of the branches that are out of it.
            flows += [
                (cls, attr, network.c[cls].dynamic[attr].loc[hours].copy())
                for cls in open_branches.LINES
                for attr in ("p0", "p1", "q0", "q1")
            ]
    for cls, attr, flow in flows:
        dynamic, columns = network.c[cls].dynamic, network.c[cls].static.index
        whole = dynamic[attr].reindex(columns=columns, fill_value=0.0)
        whole.loc[flow.index] = flow.reindex(columns=columns, fill_value=0.0)
        dynamic[attr] = whole
    # A part of the network that exists in some hours only has nothing to converge in the others.
    nothing_to_do = {"n_iter": 0, "error": 0.0, "converged": True}
    merged = type(results[0])()
    for key, value in nothing_to_do.items():
        parts = list(dict.fromkeys(name for one in results for name in one[key]))
        merged[key] = pd.concat(
            [one[key].reindex(columns=parts, fill_value=value) for one in results]
        ).reindex(sns)
    return merged, seeded_by


@contextmanager
def _stand_ins(network) -> Iterator[dict[str, pd.Index]]:
    """What PyPSA's flow needs in every part, for the block. A generator of 0 MW where a part has none, to take up
    the difference; these are yielded as ``{its name: the buses of its part}``. And a branch to an empty bus where
    a part has lines only or transformers only while the network has both: PyPSA looks up both in each part."""
    network.determine_network_topology()
    generators, part = network.generators, network.buses.sub_network
    supplied = set(part.reindex(generators.bus[generators.active.astype(bool)]))
    added = {
        f"stand-in generator {name}": part.index[part == name]
        for name in network.sub_networks.index
        if name not in supplied
    }
    there = {
        cls: set(part.reindex(df.bus0[df.active.astype(bool)]))
        for cls in open_branches.LINES
        if not (df := network.c[cls].static).empty
    }
    ends = {
        f"stand-in {cls} {name}": (cls, part.index[part == name][0])
        for cls, parts in there.items()
        for name in sorted(set().union(*there.values()) - parts)
    }
    try:
        for name, buses in added.items():
            network.add("Generator", name, bus=buses[0], control="Slack")
        for name, (cls, bus) in ends.items():
            at = network.buses.loc[bus, ["v_nom", "carrier"]]
            network.add("Bus", name, **at)
            network.add(cls, name, bus0=bus, bus1=name, x=0.1, r=0.0, s_nom=1.0)
        yield added
    finally:
        for cls in open_branches.LINES:
            if names := [name for name, (of, _bus) in ends.items() if of == cls]:
                network.remove(cls, names)
                network.remove("Bus", names)
        if added:
            network.remove("Generator", list(added))


def _mark_shortages(network, hours, parts, result, say) -> None:
    """A part that an open branch leaves without a generator can't cover a shortage, so its flow counts as not
    converged there: PyPSA takes the missing power from the stand-in."""
    for buses in parts.values():
        net = pd.Series(0.0, index=hours)
        for cls in ("Load", "StorageUnit", "Store"):
            static = network.c[cls].static
            names = static.index[static.bus.isin(buses) & static.active.astype(bool)]
            out = network.c[cls].dynamic["p"].loc[hours, names]
            net += (out * static.sign[names]).sum(axis=1)
        links = network.links
        for col in [c for c in links.columns if c.startswith("bus")]:
            names = links.index[links[col].isin(buses) & links.active.astype(bool)]
            net -= network.links_t[f"p{col[3:]}"].loc[hours, names].sum(axis=1)
        short = net.index[net < -SHORT_MW]
        if len(short):
            part = network.buses.at[buses[0], "sub_network"]
            result["converged"].loc[short, part] = False
            say(
                f"AC PF: the part of the network around bus “{buses[0]}” is cut off from every generator in "
                f"{len(short)} snapshot{'s' if len(short) > 1 else ''} and lacks up to {-net.min():.4g} MW there. "
                f"{'Those snapshots count' if len(short) > 1 else 'That snapshot counts'} as not converged."
            )
