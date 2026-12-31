# Assistant: what page you are on; step and page list

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `frontend/src/utils/uiContext.ts` (116 lines: panel, canvas view, selected component, results tab and source, Guided step, workflow, 3D site; names only), its tests `uiContext.test.ts`, `uiContext.uiMode.test.ts`, `components/ChatPanel.deixis.test.tsx`; server: `chat_service._format_ui_context` (the allow list), `routers/chat.py` (`ui_context` in the request), `harness/navigation.py`, `navigation_join.py`, `harness/catalogue_tools/ui_control.py`, `services/chat_dispatchers/ui_control.py` (the assistant opens panels, tabs, compare), `harness/workflows` and `harness/prompts` (texts that name panels and tabs).

**New**

| Part | Holds | Replaces, deleted in the same slice |
|---|---|---|
| `frame/steps.ts` (from task 14), extended | for each step and page: id, name, mode, the read tools and change cards that belong to it, its suggestions, the old panel name it answers to | the panel and tab lists inside `ui_control.py`, `navigation.py` and the prompts |
| one generated file of that list for the server, with a test that it is current | the same ids on both sides | hand-kept copies of panel names in the harness |
| `uiContext.ts`, rewritten | mode, step or area, view (Diagram, Map, Site plan, 3D), unit (kind and name), year, scenario, result state (none, current, out of date, partly finished) as names only | today's keys (`panel`, `canvas_view`, `results_tab`, `guided_step`, `site_scene`); old keys are still read for saved chats and mapped |
| `_format_ui_context`, rewritten | the same allow list; any key or value outside it fails closed; the server reads unit, year, scenario and result again through the shapes (tasks 04, 05, 11, 12) | - |
| `ui_control` tools | open a step or page by id from the list, select a unit, set the year, switch the view; "Opened" only when that step, unit and year are really on screen | open-panel, open-tab and compare tools by old names (kept as mapped names for outside agents, listed in the release note) |

**States:** no project open; a page still on the old design (the list says so, the assistant can open it); unit or scenario that no longer exists (said, nothing opened); result out of date (the assistant says so before it quotes a figure); view-only member; phone (context sent, no change tools offered).

**Tests** (`../tests-replaced.md` A3): change unit, year or scenario, and the next answer uses the new one, without a figure in the request; a context with a number or an unknown key is refused by the server; every step and page of the list can be opened by the assistant and acknowledges only what is mounted; a late action never overrides the user's newer move; saved chats with old panel names still open the right page; the generated list equals `steps.ts`; write tools refresh the page, read tools nothing. One chat test with a second provider.

**Pictures:** none of its own; the assistant marking the unit it speaks of comes with task 24.

**Slices:** (1) `steps.ts` extended, generated file, new `uiContext.ts` and server allow list with the mapping of old keys, about 1,100; (2) `ui_control` tools on the list, prompts and workflows reading names from it, old names mapped, about 1,300. Security reads both (a request field and tools change).

**Waits for:** task 14 slice 1 (`steps.ts`), task 04 (unit by name). Year and scenario are added when tasks 05 and 11 are on master; until then the keys are absent.

**Depends on the owner's approval of the redrawn pages:** only the names and order of steps and pages in the list. Keys, allow list and tools do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** every Guided step shows two question links under its heading (for example "What does the place change?"); these are the step's suggestions and open the panel with the question asked. The list of steps carries them, with the library pages of order 79.
