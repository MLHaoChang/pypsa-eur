"""Describe how a project plans several years.

Limits
------
The reliability and margin loop tests reach the first fleet read. They leave
loop rounds and convergence unverified.

The sizing loop solves all years together with investment-period weights.
Task 97 tracks using the chosen planning strategy.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    import pypsa


class _PlanningSettings(Protocol):
    @property
    def solve_strategy(self) -> str: ...

    @property
    def lf_aggregate_future(self) -> bool: ...


class Way(StrEnum):
    TOGETHER = "together"
    STAGES = "stages"
    LOOK_AHEAD = "look_ahead"


def way_of(config: _PlanningSettings) -> Way | None:
    """Rolling divides the hours of one year and has no multi-year way."""
    if config.solve_strategy == "rolling":
        return None
    if config.solve_strategy == "full":
        return Way.TOGETHER
    if config.solve_strategy == "myopic":
        return Way.LOOK_AHEAD if config.lf_aggregate_future else Way.STAGES
    raise ValueError(f"Unknown solve strategy {config.solve_strategy}")


def settings_for(way: Way | str) -> dict[str, str | bool]:
    """Patch just the two choices, preserving how later years are sampled."""
    way = Way(way)
    return {
        "solve_strategy": "full" if way == Way.TOGETHER else "myopic",
        "lf_aggregate_future": way == Way.LOOK_AHEAD,
    }


def applies(network: pypsa.Network) -> bool:
    return len(network.investment_periods) > 1


@dataclass(frozen=True)
class Cell:
    status: Literal["works", "refuses", "not needed"]
    message: str


def _row(
    together: Cell, stages: Cell | None = None, ahead: Cell | None = None
) -> dict[Way, Cell]:
    return {
        Way.TOGETHER: together,
        Way.STAGES: stages or together,
        Way.LOOK_AHEAD: ahead or stages or together,
    }


def _full_only(subject: str) -> dict[Way, Cell]:
    return _row(
        Cell("works", f"The plan includes {subject}."),
        Cell("refuses", f"To include {subject}, plan all years together."),
    )


def _annual(subject: str) -> dict[Way, Cell]:
    return _row(
        Cell("works", f"The plan applies {subject} separately in each year."),
        ahead=Cell(
            "works",
            f"The plan applies {subject} in the current year and estimates later years from samples.",
        ),
    )


_GRID = Cell(
    "refuses", "The grid changes between years. Check outages one stage at a time."
)
_CURRENT = Cell("works", "Outages are checked on each stage’s own grid.")
_FLOW = Cell("refuses", "Load flow needs a project with one planning period.")
_CHECK = Cell("not needed", "This check uses the design for each year.")
_BRANCH_CHECK = Cell(
    "not needed",
    "Choose the period when transformers or cables have build years.",
)


# Separate rows where another setting, or the network itself, changes the answer.
MATRIX = {
    "plan": _row(
        Cell("works", "The plan chooses sizes and operation for all years together."),
        Cell("works", "The plan fixes each stage’s sizes before moving to the next."),
        Cell(
            "works",
            "Each stage considers samples of later years.",
        ),
    ),
    "security": _row(
        Cell(
            "works",
            "Outages are checked even after sizing ends.",
        )
    ),
    "changing_grid_horizon": _row(_GRID, _CURRENT, _GRID),
    "changing_grid_current_period": _row(
        _GRID,
        _CURRENT,
        Cell(
            "works",
            "Checking this stage alone drops the look ahead.",
        ),
    ),
    "flow_after": _row(_FLOW),
    "flow_alone": _row(_FLOW),
    "reliability_loop": _row(
        Cell("works", "The reliability loop can start with all years together."),
        Cell("refuses", "To include the reliability loop, plan all years together."),
    ),
    "ens": _full_only("a limit on energy not supplied"),
    "sizing": _row(
        Cell(
            "works",
            "With a full year, the sizing loop solves all years together. "
            "The app starts with a reduced year and refuses staged sites.",
        ),
        Cell(
            "works",
            "With a full year, the sizing loop solves all years together even for a staged plan. "
            "The app starts with a reduced year and refuses staged sites.",
        ),
    ),
    "linked_days": _row(
        Cell("refuses", "Linked sample days in the sizing loop need a single stage."),
        Cell("refuses", "Linked sample days need a single stage and a full solve."),
    ),
    "reduced_year": _row(
        Cell("refuses", "Reducing the year in the sizing loop requires a single stage.")
    ),
    "margin_loop": _row(
        Cell("works", "The margin loop can start with this planning method.")
    ),
    "reserve_margin": _row(
        Cell("works", "The plan checks and reports the reserve margin in every stage."),
        Cell(
            "works",
            "The plan checks every stage but reports only the final stage’s reserve margin.",
        ),
    ),
    "integrated_design": _row(
        Cell("refuses", "Integrated design needs a project with one planning period.")
    ),
    "imports": _full_only("an annual import limit"),
    "renewables": _full_only("a minimum renewable share"),
    "carbon_free": _full_only("a carbon-free energy target"),
    "firm_power": _full_only("the firm power rule"),
    "island": _full_only("operation without the grid in the plan"),
    "islanding_study": _row(
        Cell("refuses", "The islanding study needs a single stage.")
    ),
    "outages": _row(Cell("refuses", "Outage scenarios need a single stage.")),
    "fee": _full_only("a grid connection fee per MW"),
    "fixed": _full_only("operation with fixed sizes"),
    "converters": _row(
        Cell("works", "The plan sizes converters and reactive power compensation."),
        ahead=Cell(
            "refuses",
            "To size converters and reactive power compensation, switch off the look ahead.",
        ),
    ),
    "first_stage": _row(
        Cell("works", "The first stage can size a unit for later demand."),
        Cell("works", "A unit offered only in the first stage cannot grow later."),
    ),
    "study_cost": _row(
        Cell("works", "The plan’s total covers all years."),
        Cell(
            "works",
            "Use the cost breakdown for the whole study. The plan’s own total covers the last stage only.",
        ),
    ),
    "energy_cost": _row(
        Cell("works", "The site report can show the cost per unit of electricity."),
        Cell(
            "refuses",
            "The site report cannot give a cost per unit of electricity for this plan.",
        ),
    ),
    "reliability": _row(_CHECK),
    "short_circuit": _row(_BRANCH_CHECK),
    "grid_code": _row(_CHECK),
    "campus": _row(_BRANCH_CHECK),
    "co2": _annual("the carbon dioxide limit"),
    "investment": _annual("the investment budget"),
}
