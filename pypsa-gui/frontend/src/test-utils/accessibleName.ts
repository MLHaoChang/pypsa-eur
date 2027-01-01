// Runtime accessible-name checks for rendered output.
//
// A static scan cannot answer this question. `<button>{label}</button>` has a
// perfectly good name when `label` is text and none when it is an icon, and
// the source is identical either way — a scan of this frontend produced 62
// findings of which zero were real defects. The accessible name is a property
// of the rendered DOM, so it can only be computed after a render.
//
// This deliberately goes through Testing Library's `name` option rather than
// importing `computeAccessibleName` from `dom-accessibility-api` directly.
// That package is a dependency of @testing-library/dom, not of this app —
// importing it here would mean depending on a transitive package that a lockfile
// refresh could move or hoist elsewhere. The `name` option calls the same
// implementation, so this costs nothing and stays on declared dependencies.
import { getRoles, isInaccessible, within } from '@testing-library/react'

/**
 * Buttons in `container` whose computed accessible name is empty.
 *
 * Only counts buttons exposed to the accessibility tree: Testing Library's
 * role queries skip anything hidden (`display: none`, `aria-hidden`), and a
 * button a screen reader cannot reach does not need a name.
 */
export function unnamedButtons(container: HTMLElement): HTMLElement[] {
  // An exact-match empty string matches only an empty computed name.
  return within(container).queryAllByRole('button', { name: '' })
}

/** Compact `<button class="...">` for a failure message. */
function describeButton(el: HTMLElement): string {
  const cls = el.getAttribute('class')
  const testid = el.getAttribute('data-testid')
  const bits = [testid && `data-testid="${testid}"`, cls && `class="${cls.slice(0, 60)}"`]
  return `<button ${bits.filter(Boolean).join(' ')}>`.replace(/\s+>/, '>')
}

/**
 * Throw unless every visible button in `container` has an accessible name.
 *
 * Call it at the end of a component test that has already rendered the states
 * worth covering — it asserts on whatever is currently mounted, so its reach
 * is exactly the reach of the test it sits in.
 */
export function expectAllButtonsNamed(container: HTMLElement): void {
  const unnamed = unnamedButtons(container)
  if (unnamed.length === 0) return
  const listed = unnamed.map(el => `  - ${describeButton(el)}`).join('\n')
  throw new Error(
    `${unnamed.length} button(s) have no accessible name. A screen reader ` +
      `announces these as just "button".\n${listed}\n\n` +
      'Fix by giving the button visible text, or aria-label if it is icon-only.',
  )
}

function inspectFields(container: HTMLElement) {
  const fields = [...container.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>(
    'input:not([type="hidden"]), select, textarea',
  )].filter(field => !isInaccessible(field))
  const roles = new Set<string>()
  const roleless: HTMLElement[] = []
  for (const field of fields) {
    // Query just the control, not every node on a potentially large page.
    const role = Object.entries(getRoles(field)).find(([, nodes]) => nodes.includes(field))?.[0]
    if (role) roles.add(role)
    else if (!field.hasAttribute('role')) roleless.push(field)
  }
  // Password, file and datetime-local inputs have no implicit ARIA role.
  // Give just these a temporary role for the name query, preserving the
  // actual label relationships and visibility of the rendered controls.
  const names = new Map<Element, string>()
  try {
    for (const field of roleless) field.setAttribute('role', 'textbox')
    if (roleless.length) roles.add('textbox')
    for (const role of roles) {
      within(container).queryAllByRole(role, {
        name: (name, el) => {
          names.set(el, name.trim())
          return true
        },
      })
    }
  } finally {
    for (const field of roleless) field.removeAttribute('role')
  }
  const labels = fields.map(field => names.get(field) ?? '')
  const unnamed = fields.filter((field, i) => /^[-–—−]*$/.test(labels[i]) || labels[i] === field.value.trim())
  return { labels, unnamed }
}

/** A value or a dash alone cannot identify a field. */
export function unnamedFields(container: HTMLElement): HTMLElement[] {
  return inspectFields(container).unnamed
}

/** Assert every exposed field has a name and return the names for uniqueness checks. */
export function expectAllFieldsNamed(container: HTMLElement): string[] {
  const { labels, unnamed } = inspectFields(container)
  if (!unnamed.length) return labels
  const listed = unnamed.map(el => {
    const attrs = ['type', 'data-testid', 'class'].filter(key => el.hasAttribute(key))
      .map(key => ' ' + key + '="' + el.getAttribute(key)?.slice(0, 60) + '"').join('')
    return '  - <' + el.localName + attrs + '>'
  }).join('\n')
  throw new Error(
    unnamed.length + ' field(s) have no accessible name. A screen reader cannot identify them.\n' +
    listed + '\n\nConnect visible text with a label or aria-labelledby, or use aria-label.',
  )
}
