# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
How hot a fault leaves a cable, for the minimum short-circuit current
(IEC 60909-0 takes the resistance at the end of the fault).

The rise is adiabatic (IEC 60949), from the operating limit of XLPE to its
short-circuit limit, the span of the cable check (``campus_ratings.K_FACTOR``):

    I² t = K² S² ln((θ_end + β) / (θ_start + β))

The cross-section S follows from the cable's 20 °C resistance. The conductor's
metal is not in the campus data. At the same resistance copper ends hotter than
aluminium, so copper is taken: the resistance is at or above the real one.
"""

import math

#: XLPE: the operating limit and the short-circuit limit, °C.
THETA_START_C = 90.0
THETA_MAX_C = 250.0
#: IEC 60949 for copper: K (A s^0.5 / mm2), β (K); ohm mm2 / km at 20 °C.
K_CU = 226.0
BETA_CU = 234.5
RHO20_CU = 17.241
#: What the breaker adds to a relay's own operating time, s (assumed).
BREAKER_S = 0.1
#: How long a fault lasts where no relay time says it, s: the clearing time of
#: the cable check (``campus_ratings.CableAssumptions``, assumed).
CLEARING_S = 1.0
#: The temperatures have settled when none moves by more, K.
SETTLED_K = 0.1
MAX_ROUNDS = 40

LEDGER = (
    f"minimum fault currents: 'end of fault' takes each cable at the temperature the fault leaves it at, an adiabatic "
    f"rise from {THETA_START_C:g} degC over the clearing time, at most {THETA_MAX_C:g} degC (IEC 60949, XLPE); a copper "
    f"conductor is assumed, the hotter case at a given resistance. The clearing time of a relay is its operating time "
    f"plus {BREAKER_S:g} s for the breaker, both assumed where the relay states none; elsewhere it is {CLEARING_S:g} s "
    f"(assumed). A relay that does not see its fault does not clear it: its cables are taken at {THETA_MAX_C:g} degC",
    "an overhead line entered as a cable is heated as an XLPE cable: its own limit and material are not covered",
    f"minimum fault currents without 'end of fault' take the cables at {THETA_START_C:g} degC: grid strength, flicker "
    f"and voltage dips describe normal operation",
)


def end_temperature(i_ka, t_s, r20_ohm_per_km) -> float:
    """
    The temperature (°C) of a conductor of ``r20_ohm_per_km`` after
    ``i_ka`` for ``t_s``, at most ``THETA_MAX_C``.
    """
    if not i_ka > 0.0 or not r20_ohm_per_km > 0.0:
        return THETA_START_C
    if math.isinf(t_s):
        return THETA_MAX_C
    s_mm2 = RHO20_CU / r20_ohm_per_km
    heat = (1e3 * i_ka / (K_CU * s_mm2)) ** 2 * t_s
    top = math.log((THETA_MAX_C + BETA_CU) / (THETA_START_C + BETA_CU))
    return (
        THETA_MAX_C
        if heat >= top
        else (THETA_START_C + BETA_CU) * math.exp(heat) - BETA_CU
    )


def settle(currents, r20, t_s):
    """
    ``({line: °C}, settled)`` of the cables of ``r20`` (ohm/km per cable)
    in a fault of ``t_s``. ``currents(theta)`` gives the kA in each cable at
    the temperatures ``theta``. It starts at ``THETA_MAX_C`` and each round
    goes half way to what the currents say, as a hotter cable carries less.
    When that does not settle, the cables that carry the fault keep
    ``THETA_MAX_C``.
    """
    theta = dict.fromkeys(r20, THETA_MAX_C)
    for _ in range(MAX_ROUNDS):
        i = currents(theta)
        new = {k: end_temperature(i.get(k, 0.0), t_s, r) for k, r in r20.items()}
        if all(abs(new[k] - theta[k]) <= SETTLED_K for k in theta):
            return new, True
        theta = {
            k: new[k] if new[k] == THETA_START_C else 0.5 * (theta[k] + new[k])
            for k in theta
        }
    return {
        k: THETA_START_C if i.get(k, 0.0) == 0.0 else THETA_MAX_C for k in theta
    }, False
