"""
The chain feedback driver's callables on a project network (DC 32; spec §2.4): the plan, the RAM check and the
dispatch check that ``feedback.run_feedback`` drives. Every solve and every check runs on a copy; the network
handed in is never changed (GK A F9).

* **Plan**: ``sizing_loop_runner.run_sizing`` on a copy of the network with the round's derates applied
  (``ram_exchange.apply_derates``), reading the project's sidecars from ``storage_dir`` when given, its sizing cuts seeded (``initial_cuts``) and its firm floor carried as the
  RAM row ``run_sizing`` already takes (``SizingInputs.ram_rows``, which raises ``firm_power_k``). The plan's
  cost is the inner loop's ``final`` row LP cost (the full-year row when a full-year pass ran; GK A F7). Its
  capacities are read from the last solved copy the inner loop made: every asset the project leaves free.
* **RAM check**: ``ram_exchange.constraints_out`` on the reliability diagram of a copy with the planned
  capacities fixed (``n_fixed``). It passes when the diagram meets the availability target, and hands on the
  N-k firm floor and the per-generator derates. The exchange is analytic (no random draws), so two runs on the
  same inputs give the same rounds (GK A F10).
* **Dispatch check**: the sizing loop's forward checks (transformer, PQ, ESCR, smoothing, Pst and the optional
  ones) as its final row read them on the plan's own solve, which commits units as the project does when
  ``SizingInputs.uc_inner`` says so (issue 25). A failing check's cut comes back as a cut. A campus check skipped
  for want of a campus model is named as not run only when the project's folder holds no campus file; every
  other skipped check blocks converged.
"""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Mapping

from services.adequacy import ram_exchange as X
from services.adequacy import sizing_loop_runner as slr
from services.adequacy.sizing_loop import merge_cuts
from services.study_chain import record as R

#: Components whose extendable capacity the plan sets, and the column it lives in.
_CAPACITY = (
    ("generators", "p_nom"),
    ("storage_units", "p_nom"),
    ("links", "p_nom"),
    ("stores", "e_nom"),
    ("lines", "s_nom"),
    ("transformers", "s_nom"),
)


def capacities(solved, base) -> dict:
    """``{(component, name): capacity in ``solved``}`` of every asset that is extendable in ``base``, the project's
    own network. The sizing loop's solve can hold one at a fixed size (the grid transformer, in a full-year pass or
    once it is frozen); that is a size the plan chose too (E8-25). Raises ``ValueError`` naming an asset that only
    one of the two networks has."""
    out, missing, added = {}, [], []
    for comp, col in _CAPACITY:
        df, own = getattr(solved, comp), getattr(base, comp)
        # Every component frame carries its `*_extendable` column, empty or not.
        free = f"{col}_extendable"
        for name in own.index[own[free].astype(bool)]:
            if name in df.index:
                out[(comp, str(name))] = slr._nominal(df, col, name)
            else:
                missing.append(str(name))
        added += map(str, df.index[df[free].astype(bool)].difference(own.index))
    said = []
    if missing:
        said.append(f"{', '.join(missing)}: in the project, not in the solve")
    if added:
        said.append(f"{', '.join(added)}: sized by the solve, not in the project")
    if said:
        raise ValueError(f"the planned sizes cannot be read ({'; '.join(said)})")
    return out


def fixed(n, caps: Mapping) -> object:
    """A copy of ``n`` with each planned capacity fixed (``n_fixed``). The solved size goes with it: readers take
    ``*_opt`` first, and there the project's last solve left another one (E8-25)."""
    m = n.copy()
    for (comp, name), value in caps.items():
        col = dict(_CAPACITY)[comp]
        df = getattr(m, comp)
        df.at[name, col] = df.at[name, f"{col}_opt"] = value
        df.at[name, f"{col}_extendable"] = False
    return m


def firm_row(firm: Mapping | None, run: str) -> tuple:
    """The firm floor as the RAM row ``run_sizing`` takes, or none."""
    if not firm:
        return ()
    row = {
        "key": R.FIRM_FLOOR,
        "direction": R.FIRM_FLOOR_DIRECTION,
        "value": float(firm["value"]),
        "source": f"chain feedback {run}",
        "run": run,
    }
    if firm.get("k") is not None:
        row["k"] = firm["k"]
    if firm.get("by_period"):
        row["by_period"] = firm["by_period"]
    return (row,)


def _assumed(models: Mapping) -> str:
    """The ``(assumed <param>)`` note for a RAM result that rests on assumed values (GK A F10), or "".

    ``models`` is an ``rbd.period_rbds``. Every period counts, not only the
    worst: the floor and the derates can come from another one, so a unit
    assumed failed is named with its periods."""
    from services.reports.evidence import _and

    failed: dict[str, list[str]] = {}
    library = False
    for period, model in models.items():
        a = getattr(model, "assumptions", None) or {}
        for name in a.get("assumed_failed") or []:
            failed.setdefault(name, []).append(str(period))
        library = library or bool(a.get("balance_of_plant"))
    params = [
        f"{name} failed{'' if periods == ['ALL'] else f' in {_and(periods)}'}"
        " for want of outage data"
        for name, periods in failed.items()
    ]
    if library:
        params.append("balance-of-plant and protection library values")
    return f" (assumed {'; '.join(params)})" if params else ""


def _periods(ex: Mapping) -> str:
    """A staged network's worst period, every period's availability and the
    period each handed-on value came from, or ""."""
    from services.adequacy.ram_exchange import by_period

    check, got = ex["check"], by_period(ex)
    if got is None:
        return ""
    each = ", ".join(
        f"{p['period']} {p.get('reason') or format(p['availability'], '.4%')}"
        for p in check["periods"]
    )
    said = [f"worst period {check['period']}", f"availability {each}"]
    if got["cover_period"] is not None:
        said.append(f"firm cover from {got['cover_period']}")
        said.append(f"units assumed out from {got['k_period']}")
    if got["derate_periods"]:
        rows = ", ".join(f"{g} {p}" for g, p in got["derate_periods"].items())
        said.append(f"derates from {rows}")
    if got["not_derated"]:
        said.append(f"no derate for {', '.join(got['not_derated'])}")
    return " · " + " · ".join(said)


def _skip_reason(check: Mapping) -> str:
    skipped = check.get("skipped")
    return (
        check.get("note")
        or (skipped if isinstance(skipped, str) else None)
        or check.get("verdict")
        or "not evaluated"
    )


class Template:
    """The three callables for one run on ``network`` (left untouched). ``target_availability`` is the RAM
    check's target (the study basis's, read by the caller)."""

    def __init__(
        self,
        network,
        config,
        inp: slr.SizingInputs,
        *,
        run_id: str,
        target_availability: float,
        stop_event=None,
        solver_name: str = "highs",
        solver_options: dict | None = None,
        max_inner_rounds: int = slr.sl.MAX_ROUNDS,
        sizing=None,
        storage_dir=None,
    ):
        self.network, self.config, self.inp = network, config, inp
        self.run_id, self.target = run_id, float(target_availability)
        self.stop_event, self.solver_name, self.solver_options = (
            stop_event,
            solver_name,
            solver_options,
        )
        self.max_inner_rounds = max_inner_rounds
        self.sizing = sizing or slr.run_sizing
        self.storage_dir = storage_dir
        self.caps: dict = {}
        self.inner: dict = {}

    @property
    def derate_targets(self) -> frozenset:
        return frozenset(map(str, self.network.generators.index))

    # ── plan ────────────────────────────────────────────────────────────────

    def plan(self, state: Mapping) -> dict:
        k = state["round"]
        n = self.network.copy()
        derates = state.get("derates")
        if derates:
            X.apply_derates(
                n,
                [
                    {"key": R.DERATE, "direction": R.DERATE, "target": t, "value": v}
                    for t, v in sorted(derates.items())
                ],
            )
        last: dict = {}

        def solve(base, config, inp, st, **kw):
            res = slr.solve_once(base, config, inp, st, **kw)
            if res.get("network") is not None:
                try:
                    last["caps"] = capacities(res["network"], self.network)
                except ValueError as exc:
                    return {
                        "status": "error",
                        "condition": str(exc),
                        "info": res.get("info") or {},
                    }
            return res

        inp = dataclasses.replace(
            self.inp, ram_rows=firm_row(state.get("firm"), f"{self.run_id}/r{k}")
        )
        out = self.sizing(
            n,
            self.config,
            inp,
            max_rounds=self.max_inner_rounds,
            stop_event=self.stop_event,
            solver_name=self.solver_name,
            solver_options=self.solver_options,
            solve=solve,
            storage_dir=self.storage_dir,
            initial_cuts=state.get("cuts") or {},
        )
        self.caps, self.inner = dict(last.get("caps") or {}), out
        final = out.get("final") or {}
        return {
            "status": out["status"],
            "verdict": out.get("verdict"),
            "cost_eur": final.get("cost_eur"),
            "library_in_cost": final.get("library_in_cost") is not False,
            "sizes": {f"{c}:{name}": v for (c, name), v in sorted(self.caps.items())},
            "cuts": dict(out.get("cuts") or {}),
            "run_id": f"{self.run_id}/r{k}/plan",
        }

    # ── checks ──────────────────────────────────────────────────────────────

    def ram(self, plan: Mapping, state: Mapping) -> dict:
        from services.adequacy import unit_sizes
        from services.adequacy.rbd import one_unit_rbds, period_rbds

        n_fixed = fixed(self.network, self.caps)
        run = f"{self.run_id}/r{state['round']}/ram"
        try:
            units = unit_sizes.sources(self.config, self.storage_dir)
            models = period_rbds(n_fixed, units=units)
            as_one = one_unit_rbds(n_fixed, models)
        except ValueError as exc:
            return {
                "ok": False,
                "evaluated": 0,
                "skipped": f"no reliability diagram ({exc})",
                "source": run,
            }
        ex = X.constraints_out_by_period(
            n_fixed,
            models,
            self.target,
            run,
            pairs=X.transformers(n_fixed),
            planned=True,
            as_one=as_one,
        )
        check = ex["check"]
        why = check.get("undecided")
        out = {
            # Not decided is not a failure; ``not_evaluated`` keeps it from converging.
            "ok": bool(why or check.get("meets_target")),
            "evaluated": 1,
            "source": f"RAM run {run}{_periods(ex)}{_assumed(models)}",
            "derates": {
                r["target"]: r["value"] for r in ex["rows"] if r["key"] == R.DERATE
            },
            "value": check.get("availability"),
            "limit": self.target,
            "reason": ex["need_text"],
        }
        floor = X.floor_row(ex["rows"])
        if floor is not None:
            out["firm"] = {
                x: floor[x] for x in ("value", "k", "by_period") if x in floor
            }
        elif ex["floor"].get("refused"):
            out["not_evaluated"] = [f"firm floor ({ex['floor']['refused']})"]
        if why:
            out.setdefault("not_evaluated", []).append(f"the availability goal ({why})")
        return out

    def dispatch(self, plan: Mapping, state: Mapping) -> dict:
        final = self.inner.get("final") or {}
        every = final.get("checks") or []
        checks = [c for c in every if not c.get("skipped")]
        skipped = [c for c in every if c.get("skipped")]
        no_model = self._has_no_campus_model()

        def not_applicable(c) -> bool:
            return no_model and c.get("note") == slr.NO_CAMPUS_MODEL

        failing = [c for c in checks if not c.get("ok")]
        cuts: dict = {}
        for c in failing:
            cuts, _ = merge_cuts(cuts, c.get("cut") or {})
        basis = self.inner.get("committed_basis") or self.inp.uc_inner
        return {
            "ok": not failing,
            "evaluated": len(checks),
            "cuts": cuts,
            # A campus check the project has no campus model for is not applicable and is named; any other
            # skipped check (torsional without bands, a BESS check that could not run, a campus check on a
            # project that has a campus file) did not judge, so blocks converged (GK A F3, G1).
            "not_run": [c["name"] for c in skipped if not_applicable(c)],
            "not_evaluated": [
                f"{c['name']} ({_skip_reason(c)})"
                for c in skipped
                if not not_applicable(c)
            ],
            "source": f"sizing-loop forward checks on the plan's {basis} dispatch",
        }

    def _has_no_campus_model(self) -> bool:
        """True only when the project's folder (or its sidecar snapshot) is known and holds no
        ``campus_electrical/campus_input.yaml`` (GK A G1). A file there, readable or not, or no folder given,
        means the campus checks were due and did not run."""
        if self.storage_dir is None:
            return False
        # Where the campus service keeps it, and where solve_capture.sidecars() snapshots it.
        from services.campus_electrical_service import CAMPUS_FILE, SUBDIR

        return not os.path.lexists(os.path.join(self.storage_dir, SUBDIR, CAMPUS_FILE))

    def checks(self) -> list:
        return [("ram", self.ram), ("dispatch", self.dispatch)]
