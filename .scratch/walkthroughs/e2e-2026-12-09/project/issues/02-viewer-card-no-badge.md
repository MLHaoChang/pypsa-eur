# 02 A viewer's card does not say it is view-only

Status: ready-for-agent

Step 8, shots/28-viewer-list. The card shows only a Root badge; the viewer learns it is read-only after opening the project (banner "Read-only"). Show a "View only" badge on the card when `my_access === 'view'`, with a tooltip naming the owner when `owner_email` is set. Test in `ProjectsHomePage.kind.test.tsx` style.

