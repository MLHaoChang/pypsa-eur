// The two rates' words on screen, one copy for Guided and Expert (UX 43 on #2489,
// item 5, option A): RatesForm, FinanceInputsEditor and section 7's key values all
// read these. The Parameter catalogue holds neither yet; issue
// `.scratch/site-commercial-ux/issues/10-rate-labels-in-catalogue.md` moves them
// there and switches the three call sites to `fieldWord`.
export const RATE_WORDS = {
  /** `SolverConfig.discount_rate`: annualises each asset's cost in the optimisation. */
  lp: 'Discount rate for the optimisation (annuity)',
  /** `FinanceInputs.wacc_nominal`: discounts the investment case's cashflows. */
  wacc: 'WACC for the investment case',
  /** `SolverConfig.inflation_rate`: turns the nominal optimisation rate into a real one. */
  inflationLp: 'Inflation for the optimisation',
  /** `FinanceInputs.inflation`: escalates the investment case's cashflows. */
  inflationCase: 'Inflation for the investment case',
} as const
