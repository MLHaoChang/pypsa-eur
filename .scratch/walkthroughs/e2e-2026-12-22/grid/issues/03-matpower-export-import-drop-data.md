# MATPOWER export leaves out every transformer; import ignores status, taps and shunts

Status: ready-for-agent; partly done (#3162, #3316), checked 2026-12-30; left: Importing a MATPOWER case still ignores the generators' output values in the file.
Severity: major
Review: GK B
Area: grid (e2e walkthrough 2026-12-22)

## Evidence

walk, live app; import details from the subagent (`repro/imports/mat.py`)

## What is wrong

Export (`routers/io.py::_matpower_text`): case14 goes out with 17 lines and 0 of 3 transformers, answers 200 and says nothing; re-imported, |V| is up to 0.27 pu off. Inactive parts are written in service, shunts are dropped, Pg is p_nom/2. Import (`_parse_matpower`): status 0 becomes active, rateA=0 (unlimited) becomes s_nom=0, ratio and shift are lost, Gs/Bs, Pg, Qg, Vg and the slack bus are lost.

## Fix

Planned for this PR: write and read transformers, status, ratio, angle, Gs/Bs, Pg/Qg/Vg and bus type; case14 round trip as the test.

## Comments

GK B's conditions (GO, W1-W10) are in issue 01.
