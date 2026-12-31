# The Results card trusts the rows of a saved study

Status: needs-triage
Severity: minor, rare. It needs a damaged study, for example from an imported project
Found: follow-up of #3060, 2026-12-29. Read in the code, not reproduced. Not before 4 January

#3060 made the server's readers of a saved study safe (`services/adequacy/eh_review.py::_unmet_products`, `solve_basis.reason_text`). The card reads the saved report itself, so it does not get those cleaned rows.

In `pypsa-gui/frontend/src/pages/hubDesign/cards/ResultsCard.tsx`:

- `productShortLines` reads `sections.multi_energy.payload.unmet_products`. It checks that this is a list, not what is in it. A `null` row throws. A share that is no number reads "under 0.1 %", so an unknown shortfall looks small. A row without a name or product reads "undefined delivery not met".
- `noCostReason` hands the cost section's `note` to `plainReason`, which throws when the note is no text.

To do: take the rows by the server's rule. A row without a readable product is left out and the card says "Product delivery not known"; a share that is no number, or below 0, is not known, never 0. A note that is no text counts as no note. Tests with a `null` row, a text share, a negative share, a row without a product and a note that is no text. The words need a UX look.
