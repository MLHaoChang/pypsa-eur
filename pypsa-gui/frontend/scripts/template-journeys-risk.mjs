/** The journeys' "biggest risk" check for the Results card text (DC COH 29).
 *
 * Every template must show a costed biggest risk ("about €N per year"). The
 * one exception is eh_site: its critical bus has two N-1 feeders, so a
 * certified site has no costed risk and the card says so in one note. For
 * eh_site that exact note, naming both critical feeders and the grid
 * connection, is accepted in place of a costed risk. Losing any of the three
 * from the note fails the check. Returns null when the text passes, else the
 * message the step asserts with. `text` is the panel text, blocks joined by
 * " | ". */
const COSTED = /Biggest risks[^|]*\|[^|]*about €\s*\d/
const NOTE = /Biggest risks[^|]*\|\s*Also checked: ([^|]*?): no shortfall, the site copes without them\./
const EH_SITE_CHECKED = ['Critical feeder', 'Critical feeder 2', 'Grid import']

export function biggestRiskProblem(templateId, text) {
  if (COSTED.test(text)) return null
  if (templateId === 'eh_site') {
    const names = (NOTE.exec(text)?.[1] ?? '').split(', ')
    if (EH_SITE_CHECKED.every(n => names.includes(n))) return null
    return 'no biggest risk with a cost, and no "Also checked: Critical feeder, Critical feeder 2, Grid import: no shortfall, the site copes without them." note'
  }
  return 'no biggest risk with a cost'
}
