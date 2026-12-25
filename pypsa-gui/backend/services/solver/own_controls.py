"""PyPSA marks one generator of each island as its slack, in the generators' own ``control`` column, whenever it works
out the topology: in a solve, a flow or a check. That is the user's input, so it comes back afterwards."""

from collections.abc import Iterator
from contextlib import contextmanager

import pandas as pd


def put_back(n, controls: pd.Series) -> None:
    """Give the generators that are still there the ``controls`` they had."""
    static = n.c.generators.static
    here = static.index.intersection(controls.index)
    static.loc[here, "control"] = controls[here]


@contextmanager
def kept(n) -> Iterator[None]:
    """The generators' controls after the block are those from before it."""
    controls = n.c.generators.static["control"].copy()
    try:
        yield
    finally:
        put_back(n, controls)
