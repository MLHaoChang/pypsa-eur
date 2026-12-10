# The TRGC (SAGC) compliance chain shows on a Berlin site whose scorecard applies EU RfG/DCC

Status: done (#2479, #2491, #2497)
Severity: major
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

Expert > Grid study shows 'Grid compliance (TRGC)', 25 deliverables, on a data-centre project at 52.5 N, 13.4 E. The scorecard and the results tab name EU RfG (2016/631) and DCC (2016/1388), Continental Europe. The tracker is the same chain whichever code applies. The same chain shows on the off-grid island (microgrid walk 07) and a US-coordinate site was already filed (DC walk, DC-07).

## Why it matters

The chain is the public SAGC/TRGC submission process. On an EU or US site it asks for deliverables of a code that does not apply, and the TSO named in it is not the site's.

## Suggested fix

Owner call: show the tracker only when the SAGC/TRGC profile is the code in force, or label it 'SAGC/TRGC process' with a line saying which code the scorecard uses. Needs the profile to be a project setting first (DC-07).

## Comments

Owner decision GRID-04 (2026-12-09): make the grid-code profile a project setting; show the TRGC chain only where SAGC/TRGC is in force. Builder session_01G7qCujCJovnGHYifAW3jTo. Also covers dc/07 and microgrid/07 (TRGC half).

GK A (48) plan GO for S1, conditions verbatim:

- G4-1 Migration of the gate goes to the owner, together with your sagc_assumed question. Today the chain is ungated. With no stored profile, every project resolves to eu_rfg_dcc_ce, so every project with tracker data loses its writes on upgrade, and shipping sagc_assumed alone doesn't fix that. Send the coordinator both questions as options. My recommendation: (a) ship sagc_assumed, AND a project that already holds tracker data, with no stored profile, keeps applies=true until the user sets a profile; the state carries source "legacy_tracker" and a ledger line says so. (b) Gate everything, keep the data hidden, and show the one line. Don't build the gate until the owner answers. The resolver and the route can go first.
- G4-2 A stored id that no longer resolves (a published profile deleted, or a shipped one renamed) never falls back silently to last-run or default. The resolver returns it with `missing: true`. Readers report it by name (grid readiness "profile <id> not found", not evaluated), tracker writes refuse, and PUT can set it again. Test it.
- G4-3 Staleness. Changing the stored profile makes every result that used the profile stale: the campus study (via _grid_code_changed or the same pin), grid readiness, and DC 12b's control-strategy proposal. Assert each stale state after a PUT. A PUT of the same id changes nothing and writes nothing.
- G4-4 Basis. basis.py's FREQUENCY_PROFILE uses the resolver only when source == "set", and keeps the constant otherwise, as you plan. Pin both, and note in the code that its fallback differs from the other readers (default, not last-run) on purpose, for byte-identity.
- G4-5 Byte identity. A project with no grid_code.json gives byte-identical output to master: the scorecard payload, campus settings/run inputs and the report chapter, as sha256 literals taken on master (the new tracker keys `applies`/`grid_code` excepted, and asserted separately). Prove nothing writes grid_code.json on read paths: after GET-only traffic the file doesn't exist.
- G4-6 The profile `process` key. Optional, enum {"trgc"}. Any other value, or a non-string, is refused by validate and names the profile and key. The same goes for a published profile, at publish time. Test unknown value, wrong type and absent.
- G4-7 Gate placement. `gc_not_in_force` is checked at write time inside each write route's existing lock or transaction, from the resolver, never from a cached state. Reads stay open, and stored data is never deleted (test that data written under trgc is still readable after a switch away and back).
- G4-8 Area split (PR-SIZE-1, one reviewer area per PR). The chat dispatcher, catalogue tool and error-kind fragments are GK B's area. Either put them in their own slice (S1b, GK B), or keep them in S1 and ask GK B to review those files too. Say which in the PR body.
- Before OK: mp-code-review against the issue, and mutants on the resolver, the gate and grid_codes validate, with survivors in the body.

UX (42) plan GO for S2, conditions: (1) one select in Guided Connection and Expert "Grid code and PCC", field label "Grid code", options are profile titles never ids; (2) source line "Set for this project" / "Taken from the last study run" / "Default: <title>", sentence case, muted; (3) switching away from SAGC/TRGC with tracker records says inline at the select "N deliverables recorded are kept; they show again if you switch back."; (4) a grid-code change that makes the last study/run out of date shows the existing "Out of date" band and pill (as in #2409), else the PR says it does not affect results; (5) hidden-chain line link text "Change the grid code ›" to the Connection select with a real return ("Back to Grid study"); (6) light/dark .small shots: both selects with the same value and source line, tracker under EU (line, and "kept" variant), tracker under SAGC, and the link's result.

Owner answers (coordinator, 2026-12-09 16:40Z), recorded as GRID-04a and GRID-04b:
- GRID-04a: ship an "SAGC (limits assumed)" profile, and let a published SAGC upload also declare the TRGC process. Limits are tagged "assumed" until the code is uploaded. GK A reviews the new engine data.
- GRID-04b: a project that already holds tracker records and has no stored grid code keeps the chain, labelled "kept from before the grid code was a project setting", until the user sets a grid code. Setting the grid code ends the exception.
- Default note accepted: no stored value means last study run, else EU RfG/DCC, results byte-identical; no site inference.
