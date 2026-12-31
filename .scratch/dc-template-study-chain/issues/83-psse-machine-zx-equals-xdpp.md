<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 83 PSS/E: a machine's ZX equals the X''d of its .dyr record

Status: done (#3128); merged 2026-12-25, checked against master 2026-12-30
Review: GK A
Blocked by: 47 PR 2 (#3062)
Blocks: 47 PR 3
Size: S
Source: GK A (69) ruling R5 on #3062
Confidentiality: SAGC-1. Public grid codes and generic engineering only.

## What

`write_raw` writes ZR = 0, ZX = 0.15 pu for every machine, whatever X''d its `.dyr` record has. PSS/E users' guidance
is that the two must be equal, so a run with a genset can start from a wrong state. Set ZX = X''d for every machine with
a `.dyr` record, in the test battery's scripts as well as the system cases', since both read the same kind of RAW.
#3062 only lists the 0.15 as assumed (`psse_system_cases.not_held`).

## Acceptance

- Each synchronous machine's ZX is its own X''d, on its own MBASE; a test compares the two files machine by machine.
- Golden bytes that move are recomputed on master and on the branch.
- The "assumed" ZR, ZX entries of those machines go.

Public source for the rule: Southwest Power Pool, Model Development Procedure Manual v9.0 (published 2025-06-10),
XSOURCE Table: "In accordance with PTI PSS®E requirements, the XSOURCE value in the steady-state generator data record
must match data contained in dynamic model records". For a synchronous machine with a subtransient model the table asks
for the unsaturated X''d.
<https://www.spp.org/documents/74089/spp%20model%20development%20procedure%20manual%20v9.0.pdf>

## Comments

GK A (70) plan GO with Z1-Z7, 2026-12-22, recorded verbatim:

> DC 47 issue 83 (a genset's ZX = X''d) plan GO, with conditions Z1-Z7. Record this verbatim under ## Comments in issue 83 before review.
>
> Q1: yes, case39 in bundle.py is in scope. Q2: yes, as you recommend: the RAW equals the .dyr, the README says the value is the campus's xd_pp and that the campus does not state its saturation, and splitting it into two inputs is filed as its own issue.
>
> Z1 (ZR stays listed). ZR = 0 is still a value the campus does not give, while the pack's .seq carries R = rx_sc x X''d for the same machine. So for a machine whose ZX is set, the `not_held` entry becomes "ZR", assumed 0, naming the .seq's R. Only the ZX part goes.
> Z2 (compare what is printed). The RAW prints ZX with 7.5f and the .dyr prints X''d with 10.5f. The test compares the two printed numbers for equality, and the refusal of "not > 0" applies to the printed value, so a tiny X''d never reaches the RAW as 0.00000.
> Z3 (every synchronous record). The map covers every GENROU and GENSAL record in the .dyr actually written. A synchronous machine model added to DYR_CONS later without X''d in the map must fail a test, not fall back to 0.15 silently. GENCLS is the one named exception.
> Z4 (no silent caller). Each caller that writes a .dyr beside a RAW passes the map. A test goes through the real entry point of each: campus bundle v33, PSS/E pack RAW, each dispatch-point RAW, and the case39 bundle. year_study.py and planning.py stay as they are, with a test that their bytes equal master's.
> Z5 (read-back). A pack written by master (ZX 0.15) is still accepted. The RAW importer (`source_x_pu`) reads back each genset's X''d from a new RAW.
> Z6 (stale texts). Update the comment on ZX_PU ("one value for all"), the `_source_impedance` words and the README sentence in psse_pack. Then grep for any other text that says every machine has 0.15.
> Z7 (source). Cite only the SPP manual, which you read. Leave the ERCOT draft out unless you open the file yourself.
>
> Goldens and mutants as you planned; add the mutant "map keyed by bus only", which your two gensets on one bus should kill. After #3062 merges, a second pass is needed; no security review.

GK A (70) on Z4, 2026-12-22, recorded verbatim:

> GK A (70), clarifying my own condition Z4 for issue 83: (b), plus the one-off comparison from (a). Not (c): a pin on solver results can move with the platform.
>
> - Commit one test that writes a fixed network, no solver, through write_raw without the new map, with the other arguments that year_study.py and planning.py each use, and pins master's bytes. If a committed golden already pins write_raw's bytes with those arguments and without the map, name it in the PR body and add no new test.
> - Keep the two committed ZR 0 / ZX 0.15 assertions through the real entry points: they show that neither caller passes the map.
> - Repeat the whole-file comparison of both callers' RAWs with master on the final head, both sides on the same machine, and record it in the PR body.
