# The project's own name in the header and export file

Status: needs-triage; partly done, checked 2026-12-30; left: The header uses the project name, but exported network files are still called network. whatever the project.
Size: S
Changes an owner decision: No.

## What was seen

The header reads "Projects / Unnamed Network" for a named project, and Exports suggests `unnamed_network`.

## What it should do

- [ ] The header and the export file name use the project's name.
- [ ] A network with a different internal name shows it only in details.

## Notes

`TopBar.tsx` prints `meta.name`; StatusBar already avoids it.

## Shots

![09-export-name](../shots/09-export-name.small.png)
