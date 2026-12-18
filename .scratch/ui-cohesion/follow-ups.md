<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# UI-COHESION-1 follow-ups

- **Header search placeholder clips** (owner: PR B header work, with #1627/#1630's Run-strip rework). At 1280 px in Expert, with the Run button reading "Run LOPF (1 out of date)", the search field shrinks to about 97 px and shows "Search con". A 150 px floor was tried in PR A and pushes the avatar off screen (42 px overflow), so something else in the header has to give way. UX 2 agreed to leave it for PR B.
- **Glyphs outside the shipped font subsets** (PR B to check next to Inter): `₂`, `₁`, `₀` and arrows (`→ ← ↑ ↓ ↔ ⇒`) fall back to the system font.
- **Save-button wording** (Goal card "Save goal" vs Solver settings "Save"), **€39.8 M vs €39.75 M precision** between Kpi surfaces, and **sidebar state dots without words**: logged from UX 36's conditions on the B1 part 2 PR, not fixed there (PR-SIZE-1).
- **Facts residuals after B1 part 2** (216 screens, `shots-b1p2/facts.jsonl`): no text under 9 px, Inter first on all 216, one mono face; h1 is 15 px on 192 screens and 16 px on the 20 canvas/map screens ("Network canvas", "Map"); some inner h2/h3 still 12/12.5/14 px (e.g. "What the Run computes", Findings, Scenario tree); 10 px and 7 px card radii remain on map chrome (`MapLegend`, `MapMiniMap`, `MapConnectDialog`, `chartTheme`). Not folded in here (PR-SIZE-1).
- **Shots without a solve**: the sandbox solve fails ("run failed" in the shot script), so Results screens show their not-run state; the other three Guided KPI tiles were therefore not seen loading. The map's one-action card was not shot in its place-all and place cases (needs a bus-less network).
