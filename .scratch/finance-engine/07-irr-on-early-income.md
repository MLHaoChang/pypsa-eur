# 07: an IRR that hangs on the income after a very small first payment

Status: done (#3293); merged 2026-12-24, checked against master 2026-12-30
Owner decision IRR-NOTE-1 (a night decision, 23 December 2026; the owner can still reverse it). Limits set by finance the same day.

## Problem

A site that is built in stages can pay very little at first. The income in the years before its next large
investment then makes the IRR very high, though the investment as a whole earns far less. The IRR is
right by its definition and still misleads a reader who compares it with other projects.

## Rule

An IRR above 0 gets a note when both hold (`services/finance/irr_note.py`, the only place with the limits; all
three are assumed):

1. The first payment is under 10 % of all investment. It is what is paid before the first year with positive
   net cash. All stages count, replacements don't.
2. The operating cash from that year to the year before the next large investment is taken out. The IRR
   then falls by more than a quarter of itself, or none is left. Large is 10 % of all investment or more.
   With no later large investment, only the first of those years is taken out.

Each IRR is tested on its own cash: before and after tax, project and equity. For equity, the investment is what
the loan does not pay. The sign of the NPV and the discount rate play no part.

## Done when

- The note stands beside the figure wherever the app shows the IRR: results, business case, sensitivities, report,
  workbook, assistant. It gives the share and both IRRs.
- Such an IRR is never the headline figure and never ranks designs.
- Where the NPV is not established, the note does not send the reader to it.
- No figure changes, so no case is out of date. An investment or business case from before shows the note when it is
  read, from its yearly cash and capital cost. The steps of a sensitivity hold no yearly cash: they show it once
  calculated again. The note makes no written report out of date.
