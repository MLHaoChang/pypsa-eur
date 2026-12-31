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

/** Like unnamedButtons, but a value or a dash alone cannot identify a field. */
export function unnamedFields(container: HTMLElement): HTMLElement[] {
  const fields = [...container.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>(
    'input:not([type="hidden"]), select, textarea',
  )]
  const roles = new Set<string>()
  const roleless = new Set<HTMLElement>(fields.filter(field => !isInaccessible(field)))
  for (const [role, elements] of Object.entries(getRoles(container))) {
    for (const element of elements) {
      if (roleless.delete(element)) roles.add(role)
    }
  }
  // Password, file and datetime-local inputs have no implicit ARIA role.
  // Give just these a temporary role for the name query, preserving the
  // actual label relationships and visibility of the rendered controls.
  const unnamed = new Set<Element>()
  try {
    for (const field of roleless) field.setAttribute('role', 'textbox')
    if (roleless.size) roles.add('textbox')
    for (const role of roles) {
      const matches = within(container).queryAllByRole(role, {
        name: (name, el) => /^[-–—−]*$/.test(name.trim()) ||
          ('value' in el && name.trim() === String(el.value).trim()),
      })
      for (const el of matches) unnamed.add(el)
    }
  } finally {
    for (const field of roleless) field.removeAttribute('role')
  }
  return fields.filter(field => unnamed.has(field))
}

export function expectAllFieldsNamed(container: HTMLElement): void {
  const unnamed = unnamedFields(container)
  if (!unnamed.length) return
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
