# The reserve margin page names a battery that is drawn as a store

Status: done (#3413); merged 2026-12-29, checked against master 2026-12-30
Follows: #3402. Asked by UX and GK A2 in its review.

A battery drawn as a store with its own charge and discharge links gets no
credit in the planning reserve margin, as before #3402. The page does not say
so: the battery is missing from the table without a word.

## Wanted

- One sentence beside the table that names each such battery and says that it
  gets no credit in the margin, and why.
- None where the margin is not used, or no battery is drawn that way.

## With it (optional, UX)

- Where the margin can't be reached because of a battery, end with what to do:
  "State an automatic control, or add other supply."
- The release note of #3402 ends with "run them again" after "marked out of date".
