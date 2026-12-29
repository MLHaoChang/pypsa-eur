"""
Roy Billinton Test System (RBTS): the network AS DATA. Units and the hourly
load are in ``rbts_units.csv`` and ``rbts_load.py``.

SOURCE, opened and read on 2026-12-22 as a PDF:
  R. Billinton, W. Li, "Reliability Assessment of Electric Power Systems Using
  Monte Carlo Methods", Plenum Press, 1994, Appendix A.2 (pp. 309-314), free
  back matter of the publisher:
  https://link.springer.com/content/pdf/bbm:978-1-4899-1346-3/1.pdf
  It reprints the system of R. Billinton et al., "A reliability test system
  for educational purposes - basic data", IEEE Transactions on Power Systems,
  Vol. 4, No. 3, 1989 (its reference 9). The 1989 paper itself was not opened.

  Table A.14 units (equal to rbts_units.csv), A.17 unit locations, A.19 bus
  loads, A.20 outage rates and durations, A.21 common right-of-way,
  A.22 reactance and rating. Resistance and charging are left out: every
  figure below is from a linear load flow.

PUBLISHED FIGURES, constant 185 MW, units and lines, every state enumerated:
  - arXiv 2510.09420, Table III: probability of load loss 0.9475169361176 %;
    Table II: line 9 alone contributes 0.1141553 %.
  - arXiv 2506.23649, Table I: 0.94739 % and 0.11676 (read as MW).

WHAT THEY PROVE, AND WHAT NOT. Neither paper states its line ratings or how a
rate becomes an unavailability. Both figures follow from the tables above
WITHOUT line limits, to 1 part in 100,000: the first with rate x duration /
8760, the second with rate x duration / (8760 + rate x duration). With the
ratings of Table A.22 the figure is 0.97634 %, 3 % higher, and neither paper
lists "both lines 1-3 out" as a failed state, which those ratings make one. So
the published figures check unit and line outages. They cannot check line
limits; 0.97634 % is this module's own calculation, not a published value.

Six values change no figure: the ratings of lines 4, 5, 8 and 9 and the
reactances of lines 5 and 9. Only the comparison with the book protects them.
"""

PEAK_MW = 185.0

# Table A.17: bus -> unit sizes in MW. The thermal units stand at bus 1.
UNITS_AT_BUS = {1: (40, 40, 10, 20), 2: (5, 5, 40, 20, 20, 20, 20)}

# Tables A.14 and A.17: (bus, MW, forced outage rate).
UNITS = (
    (1, 40.0, 0.030),
    (1, 40.0, 0.030),
    (1, 10.0, 0.020),
    (1, 20.0, 0.025),
    (2, 5.0, 0.010),
    (2, 5.0, 0.010),
    (2, 40.0, 0.020),
    (2, 20.0, 0.015),
    (2, 20.0, 0.015),
    (2, 20.0, 0.015),
    (2, 20.0, 0.015),
)

# Table A.19: bus -> MW at the system peak.
LOAD_AT_BUS = {2: 20.0, 3: 85.0, 4: 40.0, 5: 20.0, 6: 20.0}

# Tables A.20 and A.22, 100 MVA base:
# (line, from, to, permanent outages per year, hours, reactance p.u., MW).
LINES = (
    (1, 1, 3, 1.5, 10.0, 0.180, 85.0),
    (2, 2, 4, 5.0, 10.0, 0.600, 71.0),
    (3, 1, 2, 4.0, 10.0, 0.480, 71.0),
    (4, 3, 4, 1.0, 10.0, 0.120, 71.0),
    (5, 3, 5, 1.0, 10.0, 0.120, 71.0),
    (6, 1, 3, 1.5, 10.0, 0.180, 85.0),
    (7, 2, 4, 5.0, 10.0, 0.600, 71.0),
    (8, 4, 5, 1.0, 10.0, 0.120, 71.0),
    (9, 5, 6, 1.0, 10.0, 0.120, 71.0),
)

# Table A.21: (lines, outages of the pair per year, hours).
COMMON_RIGHT_OF_WAY = (((1, 6), 0.15, 16.0), ((2, 7), 0.50, 16.0))

PUBLISHED_LOSS_PCT = 0.9475169361176  # arXiv 2510.09420, Table III
PUBLISHED_LINE_9_PCT = 0.1141553  # the same, Table II
PUBLISHED_LOSS_PCT_2 = 0.94739  # arXiv 2506.23649, Table I
PUBLISHED_CUT_MW_2 = 0.11676  # the same

# This module's own figures, for the package that builds branch outages.
CALCULATED_LOSS_PCT_WITH_RATINGS = 0.976336
