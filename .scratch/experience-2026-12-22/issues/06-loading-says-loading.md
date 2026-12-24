# Loading says loading

Status: needs-triage
Size: S
Changes an owner decision: No. Applies the existing skeleton rule (#1335).

## What was seen

Expert Summary took 3.3 to 4.7 s to settle in two runs on a dev server. Until then the page is blank and the header says "not run yet" for a project that has run.

## What it should do

- [ ] A skeleton of the page's shape appears after about 200 ms.
- [ ] "Not run yet" shows only once the source is known.

## Notes

Timings come from Vite and one local API with other pages open; check a production build before tuning.

## Shots

![06-summary-loading](../shots/06-summary-loading.small.png)
