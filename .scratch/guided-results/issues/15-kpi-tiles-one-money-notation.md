# KPI tiles write money in the one notation

Status: ready-for-agent
Model: claude-sonnet-5-5
Review: UX
Blocked by: 06
Size: S
Type: task
Spec: UX-RULES-1107 ("the one money notation", `pypsa-gui/frontend/src/utils/money.ts`); owner decision TRIAGE-1201.

Left over from issue 06. After 06, Guided's sentences write money with `money()` ("€ 590 k", "€ 7.9 m"), but the
KPI tiles still go through `fmtCurrency` (`src/utils/format.ts`) and `kpiFigure` in the `Kpi` component, so the
cost tile reads "€12.4 M" directly above a sentence that reads "€ 590 k". One section never mixes two forms.

## Acceptance

- The Guided KPI tiles (cost over the plan, project NPV, design cost and any other money tile built with
  `fmtCurrency` + `kpiFigure`) write money as `money()` does: no-break space after the symbol, lower-case "k"/"m",
  two significant figures for millions.
- Where a tile has its own rounding rule that must stay exact, the issue names it and a test pins it.
- A test asserts a tile's figure equals `money(x, 'EUR')` for thousands and millions.
- Tests that spell tile money ("€12.4 M" and similar) follow the one form; the guard test added by 06
  (`src/utils/money.single.test.ts`) stays green.
- One light/dark shot pair of a Guided results card, `.small` via `scripts/coord/shots.sh`.
