"""Seed the AC power flow when a transformer shifts phase (owner decision DGS-SEED-1).

PowerFactory Dyn-type transformers import as a pypsa ``phase_shift`` of
30° x clock number (as pandapower maps them); PSS/E and PLEXOS imports can
carry shifts too. Newton-Raphson from a flat start (every angle 0) can
diverge on such a network, while a linear power flow followed by
``pf(use_seed=True)`` converges. Networks without an active shifting
transformer keep the flat-start call exactly as the caller wrote it.

Importing this module also corrects PyPSA for a network whose islands differ in
their kinds of branches (``install``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext

import numpy as np
import pandas as pd
import pypsa
from pypsa.components.store import ComponentsStore

from services.period_utils import active_assets
from services.solver import built_rings, inactive_parts, open_branches, pf_reactive

inactive_parts.install()
open_branches.install()

#: Least shortage (MW) of a part without a generator that counts: more than a solve's rounding.
SHORT_MW = 1e-3

#: PyPSA's own ``SubNetwork.components``.
PYPSA_COMPONENTS = pypsa.SubNetwork.components
#: Its ``passive_branch_components``.
BRANCHES = frozenset({"Line", "Transformer"})


class _IslandComponents(ComponentsStore):
    """An island's components; walking them leaves out a kind of branch it has none of."""

    def __iter__(self):
        return iter(
            c
            for c in super().__iter__()
            if c.name not in BRANCHES or c.static["active"].any()
        )


def install() -> None:
    """Let ``pf`` and ``lpf`` pass over a kind of branch an island has none of.

    PyPSA 1.1.2 walks the lines and the transformers of every island and looks each
    kind up in a table of the island's own branches, so one island with lines only
    beside one with a transformer stops the whole flow with ``KeyError``. The canary
    in ``tests/test_pf_islands.py`` fails once PyPSA fixes it.
    """
    pypsa.SubNetwork.components = property(
        lambda self: _IslandComponents(PYPSA_COMPONENTS.fget(self)),
        doc=PYPSA_COMPONENTS.__doc__,
    )


install()


def phase_shift_transformers(network, snapshots=None) -> list[str]:
    """Transformers active in ``snapshots`` whose ``phase_shift % 360 != 0``.

    Activity is the solve's (`period_utils.active_assets`): ``active`` plus
    build year and lifetime per investment period on a multi-period network.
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
    active = pd.concat(
        [active_assets(network, "Transformer", p) for p in periods or [None]], axis=1
    ).any(axis=1)
    return list(t.index[shifted & active])


def run_pf(
    network,
    phase: Callable[[str], None] | None = None,
    after_solve: bool = False,
    kept: dict | None = None,
    **pf_kwargs,
):
    """``_seeded_pf`` on the network without its switched-off parts.

    ``inactive_parts.without_inactive`` says what is hidden. ``phase`` names
    the islands left without an active generator. When one of them needed its
    switched-off unit, ``refuse_unserved`` raises and the output tables are
    put back, so no caller keeps the refused flow.

    ``after_solve``: the flow of a solved dispatch, so what could carry nothing in the solve is out of the flow
    too (``_flow_by_opening``). A flow of its own reads no limits: an imported branch without a rating has size 0.

    ``kept`` (`pf_reactive.nothing_kept`): the generators keep their reactive limits, and it takes what they did.
    """
    if after_solve:
        with built_rings.as_built(network):
            return _flow_by_opening(network, phase, kept, **pf_kwargs)
    if kept is not None:
        hours = pf_kwargs.pop("snapshots", network.snapshots)
        flow, more = pf_reactive.run(
            network,
            lambda sns: run_pf(network, phase, snapshots=sns, **pf_kwargs),
            hours,
        )
        pf_reactive.add(kept, more)
        return flow
    snapshots = pf_kwargs.get("snapshots")
    with inactive_parts.without_inactive(network, snapshots) as sourceless:
        if not sourceless:
            return _seeded_pf(network, phase, **pf_kwargs)
        # Imported here: ac_pf_service imports pypsa_service.
        from services.ac_pf_service import _output_tables, _restore_result_state

        if phase is not None:
            from services.solver import pf_stages

            first = ", ".join(str(buses[0]) for buses in sourceless[:5])
            # In a flow per investment period a unit may be out because it does not stand in that period.
            out = "not in service" if pf_stages.periods(network) else "switched off"
            phase(
                f"AC PF: {len(sourceless)} island(s) have no active generator; those "
                f"{out} there give 0 MW and 0 Mvar "
                f"(bus {first}{'...' if len(sourceless) > 5 else ''})."
            )
        before = _output_tables(network, ())
        result, seeded_by = _seeded_pf(network, phase, **pf_kwargs)
        try:
            inactive_parts.refuse_unserved(
                network, sourceless, result, pf_kwargs.get("x_tol", 0.0)
            )
        except ValueError:
            _restore_result_state(network, before)
            raise
        return result, seeded_by


def _seeded_pf(network, phase: Callable[[str], None] | None = None, **pf_kwargs):
    """``network.pf(**pf_kwargs)``, seeded by ``lpf()`` when a transformer shifts phase.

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
    inactive_parts.zero_inactive_output(network, pf_kwargs.get("snapshots"))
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


def _flow_by_opening(network, phase, kept=None, **pf_kwargs):
    """``run_pf`` with every line and transformer that can carry nothing taken out in the hours it can't, as the
    solve did (`open_branches`). One flow per group of hours with the same ones out."""
    sns = pf_kwargs.pop("snapshots", network.snapshots)
    groups = open_branches.by_opening(network, sns)
    if not any(gone for _hours, gone in groups):
        return run_pf(network, phase, kept=kept, snapshots=sns, **pf_kwargs)
    say = phase or (lambda _text: None)
    names = open_branches.named(
        sorted({branch for _, gone in groups for branch in gone})
    )
    say(f"AC PF: left out in the snapshots in which they can carry nothing: {names}.")
    had = _supplied(network), _supplied(network, on=False)
    results, seeded_by, flows = [], [], []
    for hours, gone in groups:
        with open_branches.without(network, gone):
            with _stand_ins(network, *had) if gone else nullcontext({}) as parts:
                result, seeded = run_pf(
                    network, phase, kept=kept, snapshots=hours, **pf_kwargs
                )
                _mark_shortages(network, hours, parts, result, say)
                if kept is not None:
                    pf_reactive.drop(kept, hours[~pf_reactive.solved(result, hours)])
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


def _supplied(network, on: bool = True) -> pd.Index:
    """The buses of the parts that have a generator, by default one that is switched on."""
    network.determine_network_topology()
    generators, part = network.generators, network.buses.sub_network
    if on:
        generators = generators[generators.active.astype(bool)]
    return part.index[part.isin(part.reindex(generators.bus))]


@contextmanager
def _stand_ins(
    network, supplied: pd.Index, manned: pd.Index
) -> Iterator[dict[str, pd.Index]]:
    """A generator of 0 MW for the block in every part that the open branches cut off from the last one that is on,
    or from the last one at all (``supplied``, ``manned``: the buses that have one without the openings). PyPSA's
    flow needs one to take up the difference. Yields ``{its name: the buses of its part}``."""
    cut = supplied.difference(_supplied(network)).union(
        manned.difference(_supplied(network, on=False))
    )
    part = network.buses.sub_network
    added = {
        f"stand-in generator {name}": part.index[part == name]
        for name in part[cut].unique()
    }
    for name, buses in added.items():
        network.add("Generator", name, bus=buses[0], control="Slack")
    try:
        yield added
    finally:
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
