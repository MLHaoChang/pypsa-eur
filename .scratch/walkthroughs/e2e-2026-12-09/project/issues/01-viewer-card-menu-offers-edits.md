# 01 A viewer's project card still offers Rename, Duplicate and Delete

Status: ready-for-agent

Found in the walkthrough (step 8, shots/28-viewer-list). `ProjectCardMenu.canChange` reads `my_role`, a field the backend never sends; the list rows carry `my_access: 'view'`. So a viewer sees the full card menu, and every item ends in a 403 (`project_view_only`, checked on `POST /rename`). The file's own comment says a viewer gets no menu.

Fix: gate on `my_access === 'view'` (keep `my_role` working), with a test in `ProjectCardMenu.test.tsx`. Same PR as 02 and 05.

