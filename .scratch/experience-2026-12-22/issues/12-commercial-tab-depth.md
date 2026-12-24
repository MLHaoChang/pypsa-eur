# Commercial & finance: one row of tabs

Status: needs-triage
Size: M
Changes an owner decision: Only with layout 3 below (RES-CARDS). DCBC-SCOPE-1 keeps the business case as its own view.

## What was seen

"Bill" and "Investment case" are each a tab, and appear again as tabs inside Investment case. The content runs to the panel's edge with no padding.

## What it should do

- [ ] Each view has one entry point.
- [ ] The layout follows the owner's choice below.
- [ ] The page uses the same padding as the other results pages.

## Question for the owner

There are five views, and RES-CARDS allows a card four tabs. Which layout?

1. **Four tabs: Bill, Contracts & revenue, Participants, Investment case; Business case is a switch inside Investment case (Recommended).** One tab row, inside the limit. Business case stays its own view (DCBC-SCOPE-1), one click deeper than the rest.
2. **Three tabs as today, with the second "Bill" removed from the inner row.** The smallest change. The inner row stays, so Participants and Business case stay hard to find.
3. **Five tabs in one row.** Every view is one click away. It lifts the four-tab limit for this card, which changes RES-CARDS.

## Notes

Before removing the inner "Bill", check that the first-level Bill shows everything it does.


Currency on the amounts is finance walk 12; labels are guided-results 10.

## Shots

![12-commercial-tabs](../shots/12-commercial-tabs.small.png)
