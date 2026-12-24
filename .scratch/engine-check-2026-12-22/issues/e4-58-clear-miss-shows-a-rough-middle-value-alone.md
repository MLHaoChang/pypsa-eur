<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E4-58 On a clear miss, a plan with one period shows a rough middle value without its range

Status: ready-for-agent, on top of E4-32 (branch claude/studies-draw-until-decided)
Rank: B proposed
Found by: the builder of the interruption count, 2026-12-24 (read in the code)

A study stops drawing as soon as a goal is clearly missed, so its middle value is rough: the staged data centre read 26.7 h in one run and 15.2 h in the next. With E4-32 a clear miss has only a lower end. `certificationHeadline` draws a range only when both ends are there, so a plan with one period would show 19.3 h alone. Plans with several periods show each range (#3164), but don't say that the drawing stopped early.

**Do:** beside the middle value show the lower end ("at least 18.1 h a year") and one sentence: the study stopped once the goal was clearly missed, so the middle value is rough. For plans with several periods the same sentence. Report and workbook carry the same words. UX checks the words.

**Test:** a clear miss with one period and with several; a decided pass and an undecided study read as before.
