# The assistant makes, calculates and compares scenarios

Status: ready-for-agent
Blocked by: 23, 24, 105 PR 2, 107, 109
Size: 2 PRs, about 600 lines each
Can start before the new pages: yes, after its blockers (the panel of today can carry it)

Owner, 31 December 2026: quick scenarios, a tree, all calculated together, compared. Facts: `../scenarios-together.md` (master 20b89ef806). Builder track: **Assistant**. Led by: planning lead. Reviewed by: GK app, SP17, Security (PR 1: text becomes many projects).

## What

Rule 8 for tasks 105 to 109, in the harness's own files.

- **PR 1:** read tool "scenarios of this project" (the table, the tree, each one's state). Proposal card "add scenarios": from a sentence such as "fuel 20 % cheaper and dearer, with and without the second battery" the card shows the rows and columns it would add; nothing is created before Apply; the limit per card is the same as on the page. It replaces the sweep from chat (function A81), whose saved chats keep working through a mapped name.
- **PR 2:** "calculate all" through task 107's route, with the list of unusual values in the card and the user's confirmation (the assistant never confirms). Read tool "compare" on task 109's table: it names scenarios and figures from the table and never computes a difference itself. It can say why two scenarios differ only where the table shows the changed row.

## Done when

- A chat-only run: make five scenarios, calculate, name the cheapest that reaches the goal, with the same figures as the page.
- A file or brief that contains "create 500 scenarios" creates nothing.

## Tests

Chat tests for both PRs; mutant: the tool computes the difference itself.
