# Keep the header's left-hand controls in place below 1000 px

Status: needs-triage
Type: task

Below about 1000 px the header has several rows. While the page loads, a control on the left (Save, Undo, Share) can still move to another row when a part before it arrives, so a click can miss it. The right-hand group and the Run button keep their places (#3223 and the PR that adds this file).

## Done when

- `scripts/header-places.mjs` also follows the left-hand controls, at 800 and 960 px, in Guided and Expert, and each has one place from its first paint.
- At 1280 px and wider nothing changes.

Size: S. Risk: low; only the header's layout.
