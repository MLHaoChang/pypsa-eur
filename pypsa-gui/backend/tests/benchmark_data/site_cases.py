"""
Small sites with their exact figures, for the engines of the integrated
design. Every number in ``EXPECTED`` is hours per year, MWh per year or
outages per year unless its name says otherwise, computed by
``site_reference`` and checked by hand in ``test_independent_benchmarks.py``.
Nothing here imports backend code. The sizes and rates are round numbers made
up for the arithmetic; they describe no product.

The rules are the owner's: a battery relieves an overloaded branch only with a
stated automatic control (BATTERY-RELIEF-1), the same at the grid connection
(BATTERY-RELIEF-2), and running units are not moved to relieve an overload
(REL-NET-REDISPATCH-1). Loads are 45 or 60 % of a rating, never 50, so that an
AC load flow with its losses lands on the same side as the arithmetic.
"""

from __future__ import annotations

from tests.benchmark_data.site_reference import HOURS, Element, share_cause, supply

# ── 1. units, a shared cause and a battery: the simulation of today ────────

UNITS = (("a", 10.0, 0.10, 10.0), ("b", 10.0, 0.10, 10.0), ("c", 6.0, 0.05, 20.0))
UNIT_BETA = 0.2  # units a and b
UNIT_BATTERY = (2.0, 12.0)  # MW, MWh, lossless, full at the start
UNIT_LOAD = ([18.0] * 12 + [13.0] * 4 + [9.0] * 8) * 2  # two days, from the morning


def units_step(load=UNIT_LOAD, battery=UNIT_BATTERY):
    """A battery on one board with the units: it covers what is missing and
    charges from what is spare. ``up`` is a, b, c, the shared cause."""
    power, energy = battery

    def step(up, hour, charge):
        a, b, c, shared = up
        have = 10.0 * (a and shared) + 10.0 * (b and shared) + 6.0 * c
        missing = load[hour] - have
        if missing > 0:
            give = min(power, charge, missing)
            return missing - give, charge - give
        return 0.0, charge + min(power, -missing, energy - charge)

    return step


def unit_elements(beta=UNIT_BETA):
    a, b, c = (Element.of(name, q, mttr) for name, _, q, mttr in UNITS)
    (a, b), shared = share_cause("a and b", (a, b), beta)
    return (a, b, c, shared)


# ── 2. two transformers on one board, and a tie between two boards ─────────

RATING = 10.0  # MW, each transformer
LIGHT, HEAVY = 9.0, 12.0  # MW: 45 % and 60 % of a transformer each
TRANSFORMERS = (Element("T1", 1 / 8760, 1 / 50), Element("T2", 1 / 8760, 1 / 50))
TRANSFORMER_BETA = 0.1


def parallel_cut(load, shared_cause=False):
    """MW lost with both transformers on one board."""

    def cut(up):
        alive = sum(up[:2]) if not shared_cause or up[2] else 0
        return max(0.0, load - alive * RATING)

    return cut


def tie_cut(load, tie_closes):
    """MW lost with half the load behind each transformer and a normally open
    tie: the better of the two positions, or the open one if the tie fails."""

    def cut(up):
        left_open = sum(load / 2 for alive in up if not alive)
        closed = max(0.0, load - sum(up) * RATING)
        return min(left_open, closed) if tie_closes else left_open

    return cut


# ── 3. the same board with a genset and a battery ──────────────────────────

# Ten outages a year of 40 h, so that the cut-off board shows in the figure.
BOARD_TRANSFORMERS = (
    Element("T1", 10 / 8760, 1 / 40),
    Element("T2", 10 / 8760, 1 / 40),
)
GENSET = Element.of("G", 0.05, 20.0)
GENSET_MW = 10.0
BATTERY = (4.0, 8.0)  # MW, MWh, lossless, full at the start
WEEK = 168


def board_step(control, load=HEAVY, battery=BATTERY):
    """``up`` is T1, T2, G. One transformer left: 2 MW over its rating. The
    genset is not moved for that, and the battery only with ``control``. None
    left: the board is cut off, and both replace the missing power. Leave G
    out for the board without a genset."""
    power, energy = battery

    def step(up, hour, charge):
        t1, t2, *genset = up
        room = (t1 + t2) * RATING - load
        if room >= 0:
            return 0.0, charge + min(power, room, energy - charge)
        cut_off = not (t1 or t2)
        missing = load - GENSET_MW * sum(genset) if cut_off else -room
        give = min(power, charge, missing) if cut_off or control else 0.0
        return missing - give, charge - give

    return step


# ── 4. four buses, three units, four lines ─────────────────────────────────

# (line, from, to, reactance p.u., MW); outages per year and hours beside it.
FOUR_BUS_LINES = (
    (1, 1, 3, 0.20, 40.0),
    (2, 2, 3, 0.20, 40.0),
    (3, 1, 2, 0.20, 40.0),
    (4, 3, 4, 0.10, 40.0),
)
FOUR_BUS_LINE_OUTAGES = ((2.0, 20.0), (2.0, 20.0), (2.0, 20.0), (0.5, 20.0))
FOUR_BUS_LOAD = {3: 35.0, 4: 15.0}
FOUR_BUS_UNITS = {1: ((30.0, 0.05), (30.0, 0.05)), 2: ((30.0, 0.04),)}

# ── 5. every set of candidates ─────────────────────────────────────────────

SITE_LOAD = 6.0  # MW behind one transformer that is always there
SITE_TRANSFORMER = Element("T", 1 / 8760, 1 / 200)
SMALL_MW, LARGE_MW, UNIT_Q = 3.0, 6.0, 0.05
SMALL_KA, LARGE_KA = 1.2, 1.6  # what a running genset adds to the fault level
GRID_KA, SWITCHGEAR_KA = 8.0, 11.5
# (small gensets, large gensets, second transformers)
SETS = [(s, g, t) for s in range(5) for g in range(3) for t in range(2)]


def site_hours(chosen):
    """Hours per year short: every transformer out and too few gensets up."""
    small, large, second = chosen
    q = SITE_TRANSFORMER.q
    have = supply([(SMALL_MW, UNIT_Q)] * small + [(LARGE_MW, UNIT_Q)] * large)
    short = sum(p for mw, p in have.items() if mw < SITE_LOAD - 1e-9)
    return HOURS * q ** (1 + second) * short


def fault_level_holds(chosen):
    return GRID_KA + SMALL_KA * chosen[0] + LARGE_KA * chosen[1] <= SWITCHGEAR_KA


def cheapest(prices, goal_h, allowed=lambda chosen: True):
    """The cheapest of all 30 sets that meets the goal, by trying them all.
    ``prices``: a small genset, a large one, a second transformer."""
    held = [s for s in SETS if site_hours(s) <= goal_h and allowed(s)]
    return min(held, key=lambda s: (sum(n * p for n, p in zip(s, prices)), s))


# (prices, goal in hours per year, fault level checked) -> best set
BEST_SETS = (
    ((2.0, 5.0, 3.0), 20.0, False, (0, 0, 1)),  # the transformer
    ((2.0, 5.0, 4.5), 20.0, False, (2, 0, 0)),  # 1.5 dearer: two gensets
    ((2.0, 3.5, 9.0), 5.0, False, (3, 0, 0)),
    ((2.0, 3.5, 9.0), 5.0, True, (0, 2, 0)),  # a third genset breaks the check
)

EXPECTED = {
    # 1. over the two days: hours, MWh, shortfalls that begin
    "units": (2.52907494, 13.26687734, 0.40521161),
    "units, no battery": (4.93533491, 19.75675353, 0.59511339),
    "units, no shared cause": (1.91590842, 7.42884483, 0.39168126),
    # 2. per year: hours, MWh, outages
    "parallel, light": (0.28215795, 2.53942159, 0.01128632),
    "parallel, light, shared cause": (5.22582481, 47.03242325, 0.10908743),
    "parallel, heavy": (99.15030516, 201.12218985, 1.97736294),
    "tie closes, light": (0.28215795, 2.53942159, 0.01128632),
    "tie fails, light": (99.15030516, 447.44608400, 1.97736294),
    "tie closes, heavy": (99.15030516, 201.12218985, 1.97736294),
    "tie fails, heavy": (99.15030516, 596.59477866, 1.97736294),
    # 3. over the week: hours, MWh, shortfalls that begin
    "board, battery held": (14.29219769, 28.73760426, 0.36434166),
    "board, stated control": (12.69371414, 25.54646526, 0.38485289),
    "board, no battery": (14.35212906, 28.86443813, 0.34850713),
    # the same without the genset
    "bare board, battery held": (14.35212906, 31.77452567, 0.34850713),
    "bare board, stated control": (12.70411292, 28.58983711, 0.38318828),
    "bare board, no battery": (14.35212906, 31.90785836, 0.34850713),
    # 4. per year: hours, MWh with the least cut
    "four buses": (145.40121839, 2091.20940324),
    "four buses, no limits": (65.48855826, 1292.0828019),
    "four buses, no line outages": (55.188, 1130.04),
}
