# E2E walkthrough: Data-centre template (`dc`), 2026-12-09

Walked `eh_datacenter` and `eh_datacenter_staged` in the real app (Vite + uvicorn, dev admin, Playwright, desktop 1440×900, light for the single hub and dark for the staged one). Intended behaviour read from the four issue folders (dc-template-review, dc-template-study-chain, datacenter-grid-readiness, dc-business-case); issues 09–19 cited only generically.

## Steps walked

1. Sign in → Projects → New project → From template. Both DC tiles open the same setup form (IT load, PUE, backup mode, power architecture, workload, optional compute, site location, ambient). Defaults are the example's own, as stated. Validation: IT load 0, PUE < 1, latitude 99, longitude −200 each show a named alert and Create is disabled. Works as intended.
2. Create (location set) → Hub design opens at Start with the example named; a duplicate name is refused with 'Open the existing project / Create … 2'. Good.
3. Sections 1–9 in Guided: loads (it_load, cooling, offices), assets (4 gensets, PV, UPS/BESS, three 'sized by the study' candidates), Readiness (17 to check, 'Ready to run').
4. Run study: finished in about 30 s; verdict 'Not decided … a second feeder or a more reliable one would settle it', 0.6 h/yr vs goal 3 h/yr, sized genset 36.67 MW, biggest risk the site transformer. Reads well.
5. Investment case: needed a second run (the dispatch solve), then showed NPV −€18 m. See DC-01 to DC-03.
6. Expert: sidebar sections, Results summary, Issues (grid-readiness screening with 'After battery/UPS' lines) works; see DC-02, DC-07.
7. Staged template (dark): phases 12 → 24 → 36 MW shown read-only, Batteries refused with a clear 422 sentence, Hybrid creates. See DC-08.

Not reached in this pass (time/context): Control tab (UPS/BESS duties), DC Backup/Architecture sections on the DC card, the study-chain stages and chat tools, expert catalogue. These are the next pass for this area; no finding is implied.

## Findings

| id | step | severity | what | disposition |
|---|---|---|---|---|
| DC-01 | Results → Investment case | major | Investment case asks for 'A solved project — Run the solve' right after Run study says 'Solved' | file (held files / owner call) |
| DC-02 | Results → after the LP solve | major | After the LP solve the reliability result turns 'Out of date', and Expert Summary says 'No reliability result yet' | file (held files / owner call) |
| DC-03 | Results → Investment case | minor | 'Run the investment case' button keeps its first-run label after a result is shown | file (held files / owner call) |
| DC-04 | Results → LCOE card | minor | LCOE card says 'Checked figures are off on this installation; an administrator can turn them on' | file (held files / owner call) |
| DC-05 | Loads & demand | minor | Loads card shows it_load peak 40.51 MW after the form said IT load 36 MW | file (held files / owner call) |
| DC-06 | Create → first open | minor | A project just created from the template says 'Unsaved changes' / '1 unsaved change' with undo count 1 | file (held files / owner call) |
| DC-07 | Issues (grid readiness) | minor | Grid-code screening reads 'EU RfG / DCC, Continental Europe' for a site at US coordinates | file (held files / owner call) |
| DC-08 | Create form (staged) | polish | Staged form lets the user pick Batteries, notes it will be refused, then refuses on Create | file (held files / owner call) |
| DC-09 | Whole app | polish | Normal navigation logs HTTP 409/404 in the console | file (held files / owner call) |
| DC-10 | New project wizard | polish | Escape closes the DC setup form and drops everything typed — for Project setup | file (held files / owner call) |
| DC-11 | Layout at 1440 px | polish | Assistant dock takes about 40% of the width with no API key set — for UX/UI general | file (held files / owner call) |

| DC-12 | Results → Summary (Expert) | major | Results Summary says 'No control results yet' / 'No reliability result yet' although both exist | file (held files / owner call) |
| DC-13 | Grid study (Expert) | polish | Two sections are titled 'Power architecture' one under the other | file (held files / owner call) |
| DC-14 | Grid study → Intent comparison | polish | Intents are named 'diesel' but the template's gensets burn gas | file (held files / owner call) |
| DC-15 | Stress & FMEA, Island | polish | Raw ids and field names appear in user tables | file (held files / owner call) |
| DC-16 | Grid study → Backup → Assess | polish | Assess caveats are engine jargon | file (held files / owner call) |

No blocker found. 3 major, 5 minor, 8 polish. None of the findings could be fixed here without touching files held by open PRs (#2409, #2413, GR 11) or without an owner/engine decision, so all are `needs-triage`; no fix PR was opened (WALK-FIX-1: not built, filed).

## Shots (small only)

`shots/04-dc-form.small.png` form · `06-after-create` landing after create · `10-loads`, `10-assets`, `10-readiness` Guided sections · `12-after-run` verdict · `13-invest`, `16-invest-done` investment case · `20-expert`, `32-results` Expert · `33-grid-readiness` Issues · `40/41/42` staged form and result (dark) · `43-validation`, `44-batteries-refused`.
