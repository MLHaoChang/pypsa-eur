# Expert > Reliability > Adequacy shows 'LOLE 0.0 h/yr' and folds the failed verdict away

Status: done (#3486); merged 2026-12-29, checked against master 2026-12-30
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

Same run: Guided 'Not certified, 87.6 h/yr'; the Expert tab's first figure is the thermal-only screening's 0.0 h/yr and the certificate sits in the closed 'Energy Hub reference design'. The Summary row is fixed on this branch. Shot `mg1-ex-adequacy`.

## Comments

UX plan GO, 2026-12-22, with these conditions: the row sits under the page's intro text, above the assumptions; one shared function gives the line here and on the Summary; the likely range per year and a next step in a muted second line; pass, fail and inconclusive get the row; "Reference design study ›" opens, scrolls to and focuses the panel; the screening's label is visible text; the no-target text does not contradict the verdict; #3085 (the Monte Carlo panel) is merged first if it has landed.

Merged with master on 2026-12-29: the shared line also names the worst period of a staged plan and assumed failure data, as the Summary does since. A study that an app update corrected says to run it again. The screening's label stays master's "screening, no storage", beside its own sentences. #3085 is not merged yet; its Monte Carlo notices do not repeat the row.
