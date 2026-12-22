# The cost-reference apply drawer still writes "EUR"

Status: needs-triage
Type: gap
Found in: the money-notation PR (UX-RULES-1107, "one money notation per section"), 2026-12-22.

The Library's cost references read "€ 556.22/kW (2025 prices)". The apply drawer keeps "556.22 EUR/kW (2025 EUR)"
throughout, because its confirmation sentence, notes and edit-card rows are written by the backend
(`services/library/reference_apply.py`, `harness/edit_card.py`) and UX rule (ca) forbids rewriting them by
pattern. Move the drawer to "€" and "prices" together with those texts.

Constraints found while looking:

- The card rows carry the sentence, so they are in the card digest: a card open across the deploy refuses
  (`edit_preview_stale`).
- `money_disclosure` also feeds the equipment-table and document import cards, and the chat shows the same
  reference card: a change of words must cover those surfaces or stay out of them.
- UX 2's route: the backend returns bare facts beside the unchanged message, and the drawer words them.
