// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { Switch } from '../ui/Choice'
import type { ThemeSwitchProps } from '../ui/contracts'

export function ThemeSwitch({ theme, onTheme }: ThemeSwitchProps) {
  return <Switch label="Colours" onChange={onTheme} options={[{ id: 'light', label: 'Light' }, { id: 'dark', label: 'Dark' }]} value={theme} />
}
