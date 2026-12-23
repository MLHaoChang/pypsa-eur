# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
IEC 60909-0's voltage factor c, in one place for every short-circuit study:
the pandapower route (``calc_sc``) and the sequence networks (``c_factor``).

Low voltage is up to and including 1 kV (IEC 60038). pandapower draws the
line below 1 kV, so ``calc_sc`` hands it a bus of exactly 1 kV as low voltage.
"""

#: c by voltage level: low voltage at the 10 % tolerance, and above 1 kV.
C_LV = {"max": 1.1, "min": 0.95}
C_HV = {"max": 1.1, "min": 1.0}
#: The highest nominal voltage that counts as low, kV.
LV_KV = 1.0

LEDGER = (
    "voltage factor c (IEC 60909-0 Table 1): 1.1 maximum; minimum 1.0 above 1 kV and 0.95 up to and including 1 kV "
    "(10 % tolerance). The edition of the standard is not verified: a later edition may give 0.90 there, which "
    "lowers the minimum current on low-voltage buses by 5 %",
)


def c_factor(vn_kv, case):
    """
    The voltage factor of a fault at a bus of ``vn_kv`` in ``case``
    (``max`` or ``min``). The maximum is the same at every
    voltage, so ``vn_kv`` may be None there; a minimum needs it.
    """
    if case == "max":
        return C_HV["max"]
    return (C_LV if vn_kv <= LV_KV else C_HV)[case]


def calc_sc(net, **kwargs):
    """
    Pandapower's ``calc_sc`` with a bus of exactly 1 kV counted as low
    voltage; ``net``'s own voltages are as before when it returns.
    """
    import pandapower.shortcircuit as sc  # ``c_factor`` alone needs no pandapower

    vn = net.bus["vn_kv"].copy()
    net.bus["vn_kv"] = vn.where(vn != LV_KV, LV_KV * (1.0 - 1e-9))
    try:
        sc.calc_sc(net, **kwargs)
    finally:
        net.bus["vn_kv"] = vn
