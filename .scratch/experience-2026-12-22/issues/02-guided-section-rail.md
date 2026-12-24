# The ten Guided sections, named, in the sidebar

Status: needs-triage
Size: M
Changes an owner decision: Yes, a small one: guided-mode spec §3.5 says the Guided sidebar shows only the project. It follows design.md §3.4 (each section shows its state and a one-line summary).

## What was seen

Below 1600 px wide the Guided rail shows numbers only ("3 ●"), so on a 1440 px laptop the user hovers to learn what step 7 is. The sidebar beside it is mostly empty, with a "Quick actions" heading and nothing under it.

## What it should do

- [ ] The sidebar lists all ten sections with name, state mark and open count ("7 to check").
- [ ] The numbered rail above the card goes; Improve keeps a way in from Results.
- [ ] Blocked reasons, scope chips, the running state and the tour anchors move with it.
- [ ] The collapsed sidebar keeps numbers and marks.
- [ ] The empty "Quick actions" heading goes.

## Notes

The prototype omits blocked reasons, Improve, the tour anchors and the collapsed sidebar.

## Shots

![02-rail-before](../shots/02-rail-before.small.png)
![02-rail-after](../shots/02-rail-after.small.png)
