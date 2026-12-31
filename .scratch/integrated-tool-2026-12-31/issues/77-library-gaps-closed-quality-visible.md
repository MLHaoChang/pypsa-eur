# Library: gaps closed, quality visible

Status: ready-for-agent
Blocked by: 76

Package B9 of `../plan.md`, step 3 of its order. Builder track: **Library**. Led by: planning lead. Reviewed by: GK A2, Finance, SP20.

## What

Missing entries the templates need (prices above 40 MVA, falling cost to 2050, European tariffs, load shapes, new grid codes), each with low and high value, source, year and a mark: sourced, assumed, yours. One check in CI: no value without source or mark, unit and money year. Values by year with the published points, a low, a central and a high projection and their sources; how a value between two published years and after the last one is found is stored and shown (LIBRARY-YEARS-1).

## Done when

No value a template uses is unmarked; the check fails for a new one.

## Takes in

LIBRARY-DATA-1, library-gap-implementation
