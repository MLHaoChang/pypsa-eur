// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { ThemeSwitch } from '../frame/ThemeSwitch'
import { useUIStore } from '../store/uiStore'
import { Button } from '../ui/Button'
import { Heading } from '../ui/Heading'

/** Settings that everybody has, in the new page frame: the colours, the search and the keys. */
export function GeneralSettings() {
  const theme = useUIStore(s => s.theme)
  const { setTheme, setPaletteMode, setShortcutsOpen } = useUIStore.getState()
  return (
    <section className="space-y-4 text-ui text-text">
      <Heading level={2} text="Colours" />
      <ThemeSwitch onTheme={setTheme} theme={theme} />
      <Heading level={2} text="Help" />
      <div className="flex flex-wrap gap-3">
        <Button label="Find a function or a value" onClick={() => setPaletteMode('all')} />
        <Button label="Keyboard shortcuts" onClick={() => setShortcutsOpen(true)} />
      </div>
    </section>
  )
}
