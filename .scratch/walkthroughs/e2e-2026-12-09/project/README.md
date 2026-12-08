# Walkthrough: Project setup and management (2026-12-09)

Real app (backend :8000, Vite :5173), signed in as the dev admin, desktop 1440×900, light and dark. Not walked end to end: DGS import (no sample file at hand), revisions/undo, Expert-mode project panels, and a real two-user edit-lock conflict (two logins of one account only). Template tiles built with `project_templates/_build.py` first (see 03).

## Steps walked

| # | Step | Intended | What happened |
|---|------|----------|---------------|
| 1 | Sign in | Email and password, no self sign-up | Works; clear page, shots/… none needed. Empty list says "Start a new project". |
| 2 | Project list, empty and filled, light and dark | Cards with bus and snapshot chips | Clear. Dark theme fine (shots/30-list-dark). |
| 3 | Create blank, rename inline, Duplicate | Blank project opens; rename in place; copy with a new name | Works. Button says "Clone project" on the Duplicate tab (05). |
| 4 | From template (3-Bus, IEEE 14, Island Microgrid, Mining Concentrator) | Click a tile, project opens | Works once built; before that 3-Bus 404s with an honest toast (03). |
| 5 | Import PSS/E `.raw` | Preview first, nothing created until Create | Preview lists what it holds and 26 assumptions; created project opens (shots/17, 18). Name and list are verbose (08). |
| 6 | Import Excel workbook | Preview then Import; round-trip of an exported workbook | Empty template rejected with "no nodes"; an exported IEEE 14 workbook previews 14 nodes, 20 lines and lists what a workbook does not carry (shots/19). |
| 7 | Admin invites a user | Link shown once when email is off | Honest message, copy/revoke link (works). Set-password page: short and mismatched passwords refused. |
| 8 | Share with viewer role, sign in as viewer | Read-only banner, edits blocked | Banner and disabled controls work; backend answers 403 `project_view_only`. Card menu still offers edits (01), no badge (02), tour runs (06). |
| 9 | Fork (`/scenarios`), edit lock | Fork copies; lock held by one editor | Fork API works (PIO 06 covers kind). Second session of one account also gets the lock (07). |
| 10 | Delete | Confirmation naming the project | Names the project and says files are removed. |

## Findings

| id | step | severity | what is wrong | action |
|----|------|----------|---------------|--------|
| 01 | 8 | major | Viewer's card menu offers Rename/Duplicate/Delete; `my_role` is read, backend sends `my_access` | fix small |
| 02 | 8 | minor | Viewer's card has no "View only" badge | fix small |
| 03 | 4 | minor | Classic templates list as available but are not built in a dev checkout | file (GK B) |
| 04 | 5,6 | minor | Imported grid opens in Hub design with a raw `nyears=0.000` banner; for UX/UI general | file |
| 05 | 3 | polish | "Duplicate" tab ends in "Clone project" | fix small |
| 06 | 8 | minor | Guided tour runs for a read-only viewer | file |
| 07 | 9 | minor | Two sessions of one account both hold the edit lock | file (GK B) |
| 08 | 5 | polish | PSS/E: sentence as default name; 26 identical assumption lines | file |

Counts: 1 major, 4 minor, 2 polish, 1 minor-file (07 counted above). Blockers: none. Fork findings: none new; PIO 06 owns the kind rule.

Shots (`shots/`): 03-projects, 04-blank, 12-tpl, 15-tpl-click, 17-imp-raw, 18-psse-opened, 19-wb, 26-share, 28-viewer-list, 29-viewer-open, 30-list-dark.
