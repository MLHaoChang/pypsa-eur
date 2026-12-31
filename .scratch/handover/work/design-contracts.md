# The contracts of the new design's shared parts

State 31 December 2026, 09:52Z.

- Branch: `claude/design-shared-parts`
- Head to branch from: `3b9ee8098ab45ae3649457a914554073356ca140`
- File: `pypsa-gui/frontend/src/ui/contracts.ts` (types only; on master 20b89ef806e219aab608e0b5f63d857996340b6e)
- Owner: the foundation session (`session_01G7qCumSMiqpaxtQz9F9YXk`). Nobody else changes the file; a missing prop is BLOCKED with the change you want.

Rules:
- The props in the file win over the props in an offer. The FOLDERS in an offer win over the file names in the comments of the contracts file (`ui/table/**`, `ui/charts/frame/**`, `years/**`, `time/**`).
- `disabled` is always the reason as text, never `true`.
- Guided and Expert sizes come from one attribute on the frame (`data-size`), never from a prop.
- Parts compute nothing: values, counts and verdicts come in as props.
- The foundation also builds: Switch, Chips, Tabs, CheckBox, SelectBox, Why, Dialog, ListRow and the step parts (needed line, Expert values, step end, ask links). Don't build your own.
- Not there yet: the parts themselves. Type against the contracts and use small stand-ins in your tests only; hand over after the parts are pushed (this file then names the new head).
