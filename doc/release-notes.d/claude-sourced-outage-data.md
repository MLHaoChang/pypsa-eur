* Change(pypsa-gui): Two templates now use published failure data for the link that supplies the critical load. The Data Center Energy Hub's site transformer (single-year and staged) fails once in 65 years and takes 1,178.5 h to repair, with no spare on site: 18.1 h/yr, before 43.8. The Island Microgrid's hospital feeder (single-year and staged) is 1 km of buried cable with two terminations, the length being an assumption: 1.95 h/yr, before 87.6. The microgrid now meets its 3 h/yr goal; the data centre still does not. The values are survey averages as reported in M.H.J. Bollen, TU Eindhoven report 93-E-276 (1993).

* Change(pypsa-gui): Every template with a grid connection now says that the connection's failure data (0.2 % of the time, 12 h to repair) are assumed and have no source. The values are unchanged.

* Change(pypsa-gui): Outage rates in the assumptions table and the "to check" list show three significant figures. The stored values keep all their digits.

* Change(pypsa-gui): Projects created before this release keep their old values. To use the new ones, open the site transformer or the hospital feeder under Assets and set its forced-outage rate and mean time to repair: 0.002065 and 1,178.5 h for the transformer, 0.000222 and 93.45 h for the feeder.
