"""How often one cause takes several equal units of a plant at once (E4-40, E4-56).

Shares only: no rate, no time, no simulation. Units of one row and sets in rows of their own ask the same function.

Source: Idaho National Laboratory, CCF Parameter Estimations, 2020 Update, INL/EXT-21-62940 rev. 1, emergency diesel
generators (https://nrcoe.inl.gov/publicdocs/CCF/ccfparamest2020rev1.pdf): fail to start p. 381 and 382, fail to run
p. 387 and 388. For another kind of machine the figures are borrowed: the caller has to say so.
"""

from __future__ import annotations

from dataclasses import dataclass

#: ``{units in the group: {units one event takes: its share of the events}}``, as (lower 5 % end, mean,
#: upper 95 % end). The rest of the events takes one unit.
STARTS = {
    2: {2: (0.000944, 0.00828, 0.0216)},
    3: {2: (0.000457, 0.00466, 0.0125), 3: (6.69e-05, 0.00268, 0.00876)},
    4: {
        2: (0.000448, 0.00377, 0.00978),
        3: (8.84e-05, 0.00225, 0.007),
        4: (3.87e-06, 0.0012, 0.00468),
    },
    5: {
        2: (0.00065, 0.00354, 0.00832),
        3: (0.000265, 0.00246, 0.00651),
        4: (3e-05, 0.00131, 0.00433),
        5: (4.02e-10, 0.000349, 0.00179),
    },
    6: {
        2: (0.000385, 0.00255, 0.0063),
        3: (0.000236, 0.00211, 0.00555),
        4: (6.71e-05, 0.00141, 0.00426),
        5: (1.94e-06, 0.000682, 0.00268),
        6: (2.6e-11, 0.00025, 0.00133),
    },
    7: {
        2: (0.000515, 0.00248, 0.00566),
        3: (0.000299, 0.00195, 0.00479),
        4: (0.000158, 0.00152, 0.00407),
        5: (3.48e-05, 0.000959, 0.00301),
        6: (1.43e-07, 0.00038, 0.00166),
        7: (1.3e-23, 7.22e-05, 0.000412),
    },
    8: {
        2: (0.000366, 0.00201, 0.00475),
        3: (0.000169, 0.00147, 0.00384),
        4: (0.000116, 0.00128, 0.00351),
        5: (5.35e-05, 0.001, 0.00299),
        6: (4.84e-06, 0.000578, 0.0021),
        7: (2.28e-10, 0.0002, 0.00103),
        8: (9.74e-16, 0.000109, 0.000629),
    },
}
RUNNING = {
    2: {2: (0.00223, 0.0138, 0.0332)},
    3: {2: (0.0025, 0.011, 0.0243), 3: (8.93e-05, 0.00348, 0.0113)},
    4: {
        2: (0.00142, 0.00706, 0.0162),
        3: (0.00049, 0.00455, 0.012),
        4: (5e-06, 0.00154, 0.00599),
    },
    5: {
        2: (0.00131, 0.00552, 0.0121),
        3: (0.000735, 0.0042, 0.00999),
        4: (0.000114, 0.00215, 0.00642),
        5: (4.99e-10, 0.00043, 0.00221),
    },
    6: {
        2: (0.000817, 0.00401, 0.00916),
        3: (0.000581, 0.00344, 0.00824),
        4: (0.00024, 0.00243, 0.00653),
        5: (9.82e-06, 0.00107, 0.00385),
        6: (3.22e-11, 0.000308, 0.00165),
    },
    7: {
        2: (0.000903, 0.00359, 0.00773),
        3: (0.000558, 0.00284, 0.00657),
        4: (0.000363, 0.00235, 0.00578),
        5: (0.000101, 0.00148, 0.00425),
        6: (6.63e-07, 0.000539, 0.00222),
        7: (1.56e-23, 8.67e-05, 0.000495),
    },
    8: {
        2: (0.000691, 0.003, 0.00663),
        3: (0.000341, 0.00218, 0.00532),
        4: (0.00027, 0.00198, 0.00498),
        5: (0.000153, 0.0016, 0.00433),
        6: (1.89e-05, 0.000887, 0.00296),
        7: (2.07e-09, 0.000279, 0.00138),
        8: (1.18e-15, 0.000132, 0.000761),
    },
}


@dataclass(frozen=True)
class JointShares:
    """
    ``by_size[k]``, k from 1: times one unit's rate (or its chance at one start) it is the rate of the events that take
    exactly k of the ``m`` units, any k alike. A unit's own total stays: the sum of ``k * by_size[k]`` is ``m``.
    ``group``: the size whose figures these are. The source ends at eight, whose shares a larger plant gets; what takes
    all of the eight takes the whole plant there (GK A2, 24 December 2026).
    """

    by_size: dict[int, float]
    m: int
    group: int

    def of_one(self) -> tuple[tuple[int, float], ...]:
        """``(k, share)`` for k from 2: the share of ONE unit's failures that take k units, itself among them."""
        return tuple((k, k * x / self.m) for k, x in self.by_size.items() if k > 1)


def joint_shares(
    m: int, mode: str, *, high: bool = False, low: bool = False
) -> JointShares:
    """For a plant of ``m`` units. ``mode``: "start" (failed starts) or "run" (failures while running). The mean
    figures, or every joint one at its ``high`` or its ``low`` end."""
    table = {"start": STARTS, "run": RUNNING}[mode]
    if int(m) != m or m < 1:
        raise ValueError(f"a plant has at least one unit, not {m}")
    group = min(int(m), max(table))
    if high and low:
        raise ValueError("the figures are taken at one end, not at both")
    end = 2 if high else 0 if low else 1
    several = {k: x[end] for k, x in table.get(group, {}).items()}
    events = {1: 1.0 - sum(several.values()), **several}
    failures = sum(k * x for k, x in events.items())
    by_size = {k: m * x / failures for k, x in events.items()}
    if (
        group < m
    ):  # a unit is in as many events that take all, each of which takes more units
        by_size[int(m)] = by_size.pop(group) * group / m
    return JointShares(by_size, int(m), group)
