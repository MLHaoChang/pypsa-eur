<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Design check mock-up

Open index.html in Chromium. The example runs locally, uses synthetic figures, and does not modify a project. The approved frame, Guided and Expert density, status colours, and shapes for fields and buttons come from the approved design and app tokens.

| New part | Why it is here | What GridSpine needs |
| --- | --- | --- |
| Start links on Assistant, Goal and Result | Each is a plausible starting point. All lead to the same editable plan. | An assistant action that opens the existing task flow with the requested goal. |
| Editable plan and a single Start | The owner can correct the goal, allowed changes, protected equipment, and limits before granting approval. The example expresses reliability as hours without supply in a 8760 h year. A request outside the example battery and diesel scope ends as Not decided. | A task approval bound to the shown plan and checked before every effect. A wider plan needs another decision. |
| Persistent working line and detailed step view | Work and a request for more space stay visible away from the task page. The example advances manually so reviewers can inspect each state. | Update the existing task view from the same run. Closing a tab is safe; an unfinished design run is not recoverable across an app restart today. |
| Chart and checked outcomes beside the site today | The goal marker and the same-design check make the result easier to read. Unknown, failed, stopped, changed and time-limited results are separate. | Read the existing checked design page; repeat reliability for the same fixed design before any reach claim. Resolve the current engineering gaps before claiming this example can run. |
| Apply, keep and history | Analysis leaves the project alone. Using a design requires the shown changes and a separate decision. | Open the design page's existing apply and Undo path. History is visible to the task owner. |

Scenarios, project setup from files, project checking and reports share the proposed entry pattern. They remain signposts in this mock-up.
