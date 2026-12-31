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

## Changed names, 31 December 11:35Z

Start new work from `ui/contracts.ts` on `claude/design-frame-save` @2e4ac7927ac80033100a31690e5ebb8d56ccef33. Work already begun on 60657c0e keeps its base and takes these over before handoff:

- New: `ShownValue.missing?: 'notCalculated' | 'notEntered'`, `ExpertValuesProps.fault?`.
- `FrameProps.project` is gone; `FrameProps.fill` and `Step.oldSections` are new.
- `SaveState`: `interrupted` has `again`; new state `unknown`; `UseSave` is new.
- Coming with the header: `OpenProject.id` may be null; `HeaderProps` has no `onOpenScenarios`; `SavedStateProps.save` may be null; `EditLockProps.owner`; `OtherProjectProps` takes names and faults, no ready sentence.
- `DataTable` and the chart parts: only `missing` is new. The props asked for by Codex (unit and hours per series, unit of the sum, line or steps, out of date) are not there yet.
- `ui/oldParts.test.ts` counts today's uses of old parts: a change that adds one fails once both are on master.
