"""Rows that keep to the names of the assets, whatever their order (E1-54).

linopy 0.8.0 joins two expressions of the same size, or an expression and numbers, by position: it takes over the
names of the first and does not look at those of the second. PyPSA 1.1.2 builds the ramp rows from an output in the
order of the asset list and a limit in the order of the alphabet, as soon as one asset of the kind has a size to
choose. So a ramp limit could land on another generator or link. ``install`` puts the second in the order of the
first, only where both hold the same names. Anything else is left as it was: PyPSA joins an hour to the hour before
it by position on purpose.

``test_a_plan_that_breaks_a_ramp_limit_is_no_result`` fails once linopy or PyPSA does this itself.
"""

from __future__ import annotations

import functools
import sys

import linopy
import pypsa  # noqa: F401  (its modules hold their own reference to ``merge``)
from linopy import expressions
from linopy.constants import HELPER_DIMS


def _in_order_of(first, other, skip=()):
    """``other`` with each dimension in the order of ``first``, where both hold the same labels."""
    order = {}
    for dim, labels in other.indexes.items():
        want = first.indexes.get(dim)
        if dim in skip or dim in HELPER_DIMS or want is None or want.equals(labels):
            continue
        if len(want) == len(labels) and labels.is_unique and want.is_unique:
            at = labels.get_indexer(want)
            if (at >= 0).all():
                order[dim] = at
    return other.isel(order) if order else other


def install() -> None:
    """Correct linopy for every model in the process, once. Call it at import from every module that solves."""
    original = expressions.merge
    if getattr(original, "keeps_to_labels", False):
        return

    @functools.wraps(original)
    def merge(exprs, *add_exprs, dim=expressions.TERM_DIM, **kwargs):
        if isinstance(exprs, list | tuple) and exprs and kwargs.get("join") is None:
            first = getattr(exprs[0], "data", exprs[0])
            exprs = [exprs[0], *(_ordered(e, first, dim) for e in exprs[1:])]
        return original(exprs, *add_exprs, dim=dim, **kwargs)

    merge.keeps_to_labels = True
    merge.linopy_original = original
    for module in list(sys.modules.values()):
        name = getattr(module, "__name__", "")
        if name.partition(".")[0] in ("linopy", "pypsa") and (
            getattr(module, "merge", None) is original
        ):
            module.merge = merge

    align = expressions.BaseExpression._align_constant

    @functools.wraps(align)
    def _align_constant(self, other, fill_value=0, join=None):
        if join is None:
            other = _in_order_of(self.const, other)
        return align(self, other, fill_value=fill_value, join=join)

    _align_constant.linopy_original = align
    expressions.BaseExpression._align_constant = _align_constant


def _ordered(expr, first, dim):
    data = getattr(expr, "data", None)
    if data is None:
        return _in_order_of(first, expr, (dim,))
    ordered = _in_order_of(first, data, (dim,))
    if ordered is data:
        return expr
    # A variable also has a name.
    more = (expr.name,) if isinstance(expr, linopy.Variable) else ()
    return type(expr)(ordered, expr.model, *more)
