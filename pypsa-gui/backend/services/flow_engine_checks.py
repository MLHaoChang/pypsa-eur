# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Adapt the engines' own pre-run checks to the project flow's findings."""

from __future__ import annotations

import re

from services import flow_sections


def _finding(
    code: str,
    message: str,
    source: str,
    run_kind: str,
    *,
    blocking: bool,
    where: dict | None = None,
) -> dict:
    # The collector will call the adapters from flow_service in the next slice.
    from services.flow_service import _item

    section = flow_sections.section_for_code(code)
    if section is None or section == flow_sections.BY_COMPONENT:
        section = "readiness"
    item = _item(
        code,
        "error" if blocking else "warning",
        message,
        source,
        section,
        blocking=blocking,
        fld=where["id"] if where else "",
    )
    item["run_kind"] = run_kind
    if where is not None:
        item["target"]["where"] = dict(where)
    return item


def design_items(check: dict) -> list[dict]:
    """Keep each visible reason and account for reasons beyond the native cap."""
    kind = "integrated_design"
    items = []
    for reason in check["reasons"]:
        slug = re.sub(r"[^a-z0-9]+", "_", reason["input"].lower()).strip("_") or "input"
        items.append(
            _finding(
                f"{kind}_{slug}",
                reason["why"],
                kind,
                kind,
                blocking=reason["blocks"],
                where=reason.get("where"),
            )
        )
    if (more := check["more"]) > 0:
        # The native verdict includes hidden reasons. Its blocker must still
        # reach flow when the visible reasons are all advisory.
        hidden_blocker = check.get("ready") is False and not any(
            item["blocking"] for item in items
        )
        items.append(
            _finding(
                f"{kind}_more", f"And {more} more.", kind, kind, blocking=hidden_blocker
            )
        )
    return items


def design_check_items(name: str, *, project_dir, project_key: str) -> list[dict]:
    """Read the saved project's native design check once."""
    from services.integrated_design import run

    try:
        check = run.can_run(name, project_dir=project_dir, project_key=project_key)
    except run.StartError as exc:
        return [
            _finding(
                "integrated_design_not_checked",
                f"Could not check the integrated design. {exc}",
                "integrated_design",
                "integrated_design",
                blocking=False,
            )
        ]
    return design_items(check)


def sizing_loop_items(config, network=None) -> list[dict]:
    """Expose the loop's refusals and its non-blocking differences in basis."""
    from services.adequacy import sizing_loop_runner

    kind = "sizing_loop"
    return [
        *(
            _finding(f"{kind}_refusal", line, kind, kind, blocking=True)
            for line in sizing_loop_runner.refusals(config)
        ),
        *(
            _finding(f"{kind}_basis", line, kind, kind, blocking=False)
            for line in sizing_loop_runner.basis_lines(config, network)
        ),
    ]


def island_items(*, solve_strategy: str, sclopf: bool, years) -> list[dict]:
    """Convert the staged-study and solve-path island refusals."""
    from services.solver import island

    years = list(years)
    items = []
    if years:
        items.append(
            _finding(
                island.IslandMultiPeriodRefusal.error_kind,
                island.multi_period_reason(years),
                "island",
                "control_checks",
                blocking=True,
            )
        )
    if why := island.strategy_refusal(solve_strategy=solve_strategy, sclopf=sclopf):
        items.append(
            _finding(
                "island_constraints_strategy_unsupported",
                why,
                "island",
                "control_checks",
                blocking=True,
            )
        )
    return items


ENGINES = (
    ("integrated_design", design_check_items),
    ("sizing_loop", sizing_loop_items),
    ("control_checks", island_items),
)
