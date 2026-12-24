"""
Compare HiGHS with SCIP on random plants of on/off units (E1-39). Run it before the HiGHS version is raised.

HiGHS 1.14.0 reported a wrong optimum, or "infeasible", for 18 of 10,200 of these solves, and 1.16.1 "infeasible" for
3 of 10,700. The second solve caught them all. From
pypsa-gui/backend, with that folder and the repository on PYTHONPATH, in the pixi environment (it has SCIP):

    python scripts/compare_highs_scip.py                    # 510 plants, 20 seeds each; the 5 known ones, 100 each
    python scripts/compare_highs_scip.py --plants 0         # the known ones only

Every solve is at gap 0 and is checked by ``gridspine.second_solve`` too. Prints each wrong answer and the largest
difference between answers that should be equal, which ``second_solve.REL_TOL`` has to cover. Ends with 1 if one was wrong.
"""

from __future__ import annotations

import argparse
import gzip
import logging
import math
import random
import sys
import tempfile
import time
import warnings
from pathlib import Path

import highspy

BACKEND = Path(__file__).resolve().parents[1]
KNOWN = BACKEND / "tests" / "data" / "whole_numbers"


def plant(i: int):
    """Random plant ``i``: one on/off unit or a few modules of it beside bought power, at times with a battery."""
    from tests.test_ramp_start_stop import P, _net

    r = random.Random(i)
    hours, modules = r.choice([6, 6, 8, 12, 24]), r.choice([0, 1, 2, 2, 3])
    unit = {
        "p_min_pu": r.choice([0.2, 0.3, 0.4, 0.5]),
        "ramp_limit_up": r.choice([None, 0.1, 0.2, 0.3, 0.5]),
        "ramp_limit_down": r.choice([None, 0.1, 0.2, 0.3, 0.5]),
        "ramp_limit_start_up": r.choice([0.4, 0.6, 0.8, 1.0]),
        "ramp_limit_shut_down": r.choice([0.4, 0.6, 1.0]),
        "start_up_cost": r.choice([0.0, 10.0, 30.0, 200.0]),
        "shut_down_cost": r.choice([0, 0, 15.0]),
        "stand_by_cost": r.choice([0, 0, 3.0]),
        "min_up_time": r.choice([0, 0, 2, 3]),
        "min_down_time": r.choice([0, 0, 2, 3]),
        "marginal_cost": r.choice([1.0, 20.0]),
    }
    unit = {k: v for k, v in unit.items() if v is not None}
    if modules:
        unit["capital_cost"] = r.choice([0.0, 5.0, 100.0])
    most = 1.2 * P * max(modules, 1)
    levels = [0, 4, 8, 10, 12, 14, 16, 18, 20, 24, 28]
    load = [min(float(r.choice(levels)), most) for _ in range(hours)]
    kind = r.choice(["Generator", "Generator", "Link"])
    n = _net(load, modules=modules, kind=kind, **unit)
    if r.random() < 0.4:
        size = r.choice([2.0, 5.0])
        n.add(
            "StorageUnit",
            "bat",
            bus="b",
            p_nom=size,
            max_hours=2,
            efficiency_store=0.95,
            efficiency_dispatch=0.95,
        )
    return n


def written(folder: Path, plants: int):
    """The models as files, the known ones first."""
    from services.solver import committable_ramp

    for f in sorted(KNOWN.glob("*.mps.gz")):
        out = folder / f.name.removesuffix(".gz")
        out.write_bytes(gzip.decompress(f.read_bytes()))
        yield out, True
    for i in range(plants):
        n = plant(i)
        model = n.optimize.create_model()
        committable_ramp.wrap_lp(n, None)(n, n.snapshots)
        out = folder / f"plant_{i:04d}.mps"
        model.to_file(out, progress=False)
        yield out, False


def by_scip(path: Path) -> float | None:
    """The lowest cost, None if there is no plan."""
    from pyscipopt import Model

    m = Model()
    m.hideOutput()
    m.readProblem(str(path))
    m.setParam("limits/gap", 0.0)
    m.optimize()
    if m.getStatus() not in ("optimal", "infeasible"):
        raise RuntimeError(f"{path.name}: SCIP ended with {m.getStatus()}")
    return m.getObjVal() if m.getStatus() == "optimal" else None


def by_highs(path: Path, seed: int):
    h = highspy.Highs()
    for key, value in {
        "output_flag": False,
        "random_seed": seed,
        "mip_rel_gap": 0.0,
        "mip_abs_gap": 1e-6,
        "threads": 1,
    }.items():
        if h.setOptionValue(key, value) != highspy.HighsStatus.kOk:
            raise RuntimeError(f"HiGHS did not take {key}")
    h.readModel(str(path))
    h.run()
    return h


def main() -> int:
    warnings.filterwarnings("ignore")
    logging.disable(logging.ERROR)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--plants", type=int, default=510)
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--known-seeds", type=int, default=100)
    args = parser.parse_args()

    from gridspine import second_solve

    solves = wrong = missed = false_alarms = 0
    largest = 0.0
    took = {"first": 0.0, "second": 0.0}
    with tempfile.TemporaryDirectory() as folder:
        for path, known in written(Path(folder), args.plants):
            want, here = by_scip(path), 0
            seeds = args.known_seeds if known else args.seeds
            for seed in range(seeds):
                began = time.perf_counter()
                h = by_highs(path, seed)
                ran = time.perf_counter()
                first = second_solve._answer(h)
                same = (first.cost is None) == (
                    want is None
                ) and first.finished | first.none
                if same and want is not None:
                    same = math.isclose(first.cost, want, rel_tol=1e-5, abs_tol=1e-3)
                try:
                    check = second_solve.check(h)
                    stopped = False
                    costs = (first.cost, check.second.cost, want)
                    if same and None not in costs:
                        largest = max(
                            largest, (max(costs) - min(costs)) / max(1.0, abs(want))
                        )
                except second_solve.SolvesContradict:
                    stopped = True
                took["first"] += ran - began
                took["second"] += time.perf_counter() - ran
                solves += 1
                here += not same
                missed += not same and not stopped
                false_alarms += same and stopped
                if not same:
                    print(
                        f"{path.stem} seed {seed}: HiGHS {first}, SCIP {want}, stopped: {stopped}",
                        flush=True,
                    )
            wrong += here
            if known:
                print(
                    f"{path.stem}: {here} of {seeds} seeds wrong, SCIP {want}",
                    flush=True,
                )
    print(
        f"HiGHS {highspy.Highs().version()}: {wrong} of {solves} answers wrong, {missed} of them missed by the second "
        f"solve, {false_alarms} false alarms. Largest difference between equal answers: {largest:.2g} of the cost. "
        f"First solves {took['first']:.0f} s, second ones {took['second']:.0f} s."
    )
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
