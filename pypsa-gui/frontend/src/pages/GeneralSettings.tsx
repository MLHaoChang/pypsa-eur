// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useBrowserNotify } from '../components/runStatus/NotifyOptIn'
import { ThemeSwitch } from '../frame/ThemeSwitch'
import { useUIStore, type Density } from '../store/uiStore'
import { Button } from '../ui/Button'
import { CheckBox, Switch } from '../ui/Choice'
import { Heading } from '../ui/Heading'
import type { Option } from '../ui/contracts'

const SPACINGS: readonly Option<Density>[] = [{ id: 'comfortable', label: 'Comfortable' }, { id: 'compact', label: 'Compact' }]

/** Settings that everybody has, in the new page frame: the colours, the spacing, notifications, the search and the keys. */
export function GeneralSettings() {
  const theme = useUIStore(s => s.theme)
  const density = useUIStore(s => s.density)
  const notify = useBrowserNotify()
  const { setTheme, setDensity, setPaletteMode, setShortcutsOpen } = useUIStore.getState()
  return (
    <section className="space-y-4 text-ui text-text">
      <Heading level={2} text="Colours" />
      <ThemeSwitch onTheme={setTheme} theme={theme} />
      <Heading level={2} text="Spacing" />
      <Switch label="Spacing" onChange={setDensity} options={SPACINGS} value={density} />
      <p className="text-ui-small text-ink-600">Changes the rows of the tables under the diagram, in Expert.</p>
      {notify && (
        <>
          <Heading level={2} text="Notifications" />
          <CheckBox
            checked={notify.enabled}
            detail={notify.blocked ? undefined : notify.note}
            disabled={notify.blocked ? notify.note : undefined}
            label="Tell me when a calculation is done"
            onChange={notify.toggle}
          />
        </>
      )}
      <Heading level={2} text="Help" />
      <div className="flex flex-wrap gap-3">
        <Button label="Search" onClick={() => setPaletteMode('all')} />
        <Button label="Keyboard shortcuts" onClick={() => setShortcutsOpen(true)} />
      </div>
    </section>
  )
}
