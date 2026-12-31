// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT

/** The red buttons in a rendered page. Every page's test asserts at most one. */
export function mainButtons(page: ParentNode): Element[] {
  return [...page.querySelectorAll('[data-main-button]')]
}
