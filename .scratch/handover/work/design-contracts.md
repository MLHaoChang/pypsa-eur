# The contracts of the new design's shared parts

State 31 December 2026, 10:24Z.

- Branch: `claude/design-shared-parts-2` (PR #3658, stacked on #3654)
- Head to branch from: `60657c0e39b9f9ae5920c849ee968aab372ab64d`
- Next head, soon: only adds the props asked for CX-048, 049, 050 and 057. Nothing is renamed or removed, so work on this head stays valid.
- File: `pypsa-gui/frontend/src/ui/contracts.ts` (types only; on master 20b89ef806e219aab608e0b5f63d857996340b6e)
- Owner: the foundation session (`session_01G7qCumSMiqpaxtQz9F9YXk`). Nobody else changes the file; a missing prop is BLOCKED with the change you want.

Rules:
- The props in the file win over the props in an offer. The FOLDERS in an offer win over the file names in the comments of the contracts file (`ui/table/**`, `ui/charts/frame/**`, `years/**`, `time/**`).
- `disabled` is always the reason as text, never `true`.
- Guided and Expert sizes come from one attribute on the frame (`data-size`), never from a prop.
- Parts compute nothing: values, counts and verdicts come in as props.
- The foundation also builds: Switch, Chips, Tabs, CheckBox, SelectBox, Why, Dialog, ListRow and the step parts (needed line, Expert values, step end, ask links). Don't build your own.
- The basic parts exist now in `ui/` (Button, Field, Choice, ChoiceCard, ClosedRow, Dialog, FigureRow, Heading, ListRow, Picture, SourceMark, StatusWord, StepParts, ValueList, Why). Use them; the gallery (`ui/Gallery.tsx`) shows them. Not there yet: the page frame (task 14), tables, charts, states.
