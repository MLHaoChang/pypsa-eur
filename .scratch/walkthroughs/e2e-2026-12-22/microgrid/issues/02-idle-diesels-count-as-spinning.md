# Island checks count idle diesels as online; six hours fail without them

Status: done (#3124); merged 2026-12-24, checked against master 2026-12-30
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`gridspine/static/frequency.py:1247`, `gridspine/static/island_hours.py:135`. E2, E3 and E5 give a 0 MW diesel full inertia and droop. `repro/island/test_7_idle.py`: E2 failing hours 0 with, 6 without (44, 45, 68, 140, 163, 164: no grid-forming headroom). Hour 6: -0.741 against -0.819 Hz/s, both pass. The report does not say so. The islanding short-circuit case also drops DIESEL_3, which runs at 1.62 MW.
Owner choice: (a) say it in the report (~5 lines); (b) with the tie open, judge on running units (~25 lines).
