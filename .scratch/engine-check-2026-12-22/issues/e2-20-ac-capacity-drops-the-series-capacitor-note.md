<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E2-20 The AC connection capacity drops the note on series capacitors

Status: ready-for-agent
Rank: B
Size: S

**What.** A series capacitor has no rating in the campus or grid input, so its loading is not watched when a connection capacity is searched. The DC estimate says so in its row: "series capacitor(s) ... unrated: loading not monitored". When a user computes the AC capacity of the same bus, that row replaces the estimate, and the note is gone. The AC search does not watch the capacitor either.

**Who sees it.** Results of GridSpine > Connection capacity, on a grid with a series capacitor. The MW are right for all rated branches; the reader is not told that one element is left out. Found by the reviewer of #3140.

**Line.** `gridspine/static/capacity.py` (`capacity_ac`: its `not_evaluated` names outages only; the note is built at `:370` for the DC rows).

**Test.** The grid of `test_capacity.py` with one series capacitor: the DC and the AC row both name it.
