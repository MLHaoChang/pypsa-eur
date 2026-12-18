import { afterEach, describe, expect, it } from 'vitest'
import { focusFieldControl } from './AssetFields'

afterEach(() => { document.body.innerHTML = '' })

describe('focusFieldControl', () => {
  it('lands on the first part\'s Overnight cost when the asset has a parts table', () => {
    document.body.innerHTML = `<div data-field="power_overnight"><table><tr><td>
      <input type="number" data-part-field="power_overnight" /></td></tr></table></div>`
    // jsdom has no scrollIntoView.
    HTMLElement.prototype.scrollIntoView = () => {}
    expect(focusFieldControl('overnight_cost')).toBe(true)
    expect(document.activeElement?.getAttribute('data-part-field')).toBe('power_overnight')
  })

  it('finds nothing when the field is not on the form', () => {
    expect(focusFieldControl('overnight_cost')).toBe(false)
  })
})
