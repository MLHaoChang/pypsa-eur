"""Markdown rows from the harness's result files: ``python table.py <folder> [filter]``."""

from __future__ import annotations

import json
import pathlib
import sys


def _sizes(sizes: dict | None) -> str:
    if not sizes:
        return "-"
    return ", ".join(f"{k.split(':')[1]} {v:g}" for k, v in sizes.items())


def main(folder: str, only: str = "") -> None:
    print(
        "| File | Hours | Starts in the plan | Status | Plan s | Check s | Peak GB | Cost | Lost MWh | Check | Built |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for path in sorted(pathlib.Path(folder).glob("*.json")):
        if only not in path.name:
            continue
        r = json.loads(path.read_text())
        p = r.get("plan") or {}
        check = p.get("check") or {}
        wall = check.get("wall_time_s")
        total = p.get("total_s")
        plan_s = round(total - (wall or 0), 1) if total is not None else None
        status = p.get("status", "no plan yet")
        if status == "error":
            status = "refused: " + str(p.get("condition"))[:90]
        flag = (
            "-"
            if not check
            else ("flagged" if check.get("flagged") else check.get("status", "?"))
        )
        cost = p.get("objective")
        print(
            f"| {path.stem} | {r.get('periods')} x {(r.get('hours') or 0) // (r.get('periods') or 1)} | {r.get('uc_mode') or '-'} "
            f"| {status} | {plan_s} | {round(wall, 1) if wall else '-'} | {max(p.get('rss_gb') or 0, r.get('peak_gb_sampled') or 0)} "
            f"| {format(cost, ',.0f') if cost is not None else '-'} | {p.get('lost_load_mwh')} | {flag} | {_sizes(p.get('sizes'))} |"
        )


if __name__ == "__main__":
    main(*sys.argv[1:3])
