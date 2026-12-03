// The Goal card's own words for inputs other places link to, so a link names
// the input the user sees where it lands (EXPERT-GUIDED-1, template-e2e 11).
export const GOAL_CARD_TITLE = 'Goal'
export const GOAL_VOLL_LABEL = 'Price of undelivered energy'

/** The key line under the allowed-shortfall chip (template-e2e 06): which
 *  goal applies while the user has typed none, in Guided and Expert alike. */
export const GOAL_KEY_TEMPLATE = 'From the template. Type a value to set your own.'
export const GOAL_KEY_SITE_TYPE = 'Assumed for this site type. Type a value to set your own.'
export const GOAL_KEY_KEPT = 'You kept this default. Type a value to set your own.'
export const GOAL_KEY_TYPED = 'Typed by you.'

/** The carbon-free energy target (DC study chain 24): the share of the
 *  site's use met by carbon-free supply in the same hour, as the Results
 *  CFE score reports it; typed in %, stored as a fraction (`min_cfe_share`). */
export const CFE_TARGET_LABEL = 'Carbon-free energy target'
export const CFE_TARGET_UNIT = '% matched each hour'
export const CFE_TARGET_HINT = 'No target. Type the share of the site\'s use that carbon-free supply must meet in the same hour, for example 80.'
export const CFE_TARGET_ZERO = '0: no target.'
export const CFE_TARGET_ERROR = 'Carbon-free energy target must be from 0 to 100 %.'
/** The failure card's link when the target cannot be met: the Goal step in Guided, Solver settings in Expert. */
export const CFE_TARGET_LINK = {
  guided: 'Change the target in the Goal step',
  expert: 'Change the target in Solver settings',
} as const

/** The Goal card's intro on a plant with no load (template-e2e 27): no shortfall to accept, only the optimisation. */
export const NO_LOAD_INTRO = 'Set a CO₂ limit if the plant has one, then run the optimisation.'
