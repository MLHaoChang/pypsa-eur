// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useBrowserNotify } from '../components/runStatus/NotifyOptIn'
import { ThemeSwitch } from '../frame/ThemeSwitch'
import { useUIStore } from '../store/uiStore'
import { Button } from '../ui/Button'
import { CheckBox } from '../ui/Choice'
import { Heading } from '../ui/Heading'

/** Settings that everybody has, in the new page frame: the colours, notifications, the search and the keys. */
export function GeneralSettings() {
  const theme = useUIStore(s => s.theme)
  const notify = useBrowserNotify()
  const { setTheme, setPaletteMode, setShortcutsOpen } = useUIStore.getState()
  return (
    <section className="space-y-4 text-ui text-text">
      <Heading level={2} text="Colours" />
      <ThemeSwitch onTheme={setTheme} theme={theme} />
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
        <Button label="Find a function or a value" onClick={() => setPaletteMode('all')} />
        <Button label="Keyboard shortcuts" onClick={() => setShortcutsOpen(true)} />
      </div>
    </section>
  )
}
