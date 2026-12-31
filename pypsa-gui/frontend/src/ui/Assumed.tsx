// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
/** "9 assumed", in the colour of an assumed value. Nothing for 0. */
export function Assumed({ count }: { count?: number }) {
  if (!count) return null
  return <span className="text-ui-small font-semibold whitespace-nowrap text-attention">{count} assumed</span>
}
