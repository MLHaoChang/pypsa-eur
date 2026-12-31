// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { AssistantSign } from '../ui/AssistantSign'
import { Switch } from '../ui/Choice'
import { TextLink } from '../ui/Button'
import { LogoMark } from '../ui/LogoMark'
import type { HeaderProps, Mode, Option } from '../ui/contracts'
import { UI_MODE_TITLES } from '../utils/uiMode'

const MODES: readonly Option<Mode>[] = [
  { id: 'guided', label: 'Guided', about: UI_MODE_TITLES.guided },
  { id: 'expert', label: 'Expert', about: UI_MODE_TITLES.expert },
]

/** The top line of every page. It has one size in Guided and Expert, so nothing moves when the mode changes. */
export function Header({ project, onHome, onOpenProject, saved, onSearch, onLibrary, onSettings, assistant, mode, onMode, onModeAgain }: HeaderProps) {
  return (
    <header className="flex flex-none flex-wrap items-center gap-x-4.5 gap-y-1 border-b border-line bg-bg px-7 py-2.5 text-text" data-size="guided">
      <button className="ui-focus relative flex min-h-ui-control cursor-pointer items-center gap-2 rounded-ui" onClick={onHome} type="button">
        <LogoMark />
        <span className="text-ui-main font-semibold">GridSpine<span className="sr-only">, your projects</span></span>
      </button>
      {project && <>
        <span aria-hidden className="h-ui-control border-l border-line" />
        <button className="ui-focus relative flex min-h-ui-control max-w-ui-input min-w-0 cursor-pointer flex-col items-start justify-center rounded-ui text-left" onClick={onOpenProject} type="button">
          <span className="max-w-full truncate text-ui-table font-semibold" title={project.name}>{project.name}</span>
          <span className="sr-only">, project and scenarios</span>
          {project.id && <span className="max-w-full truncate text-ui-small text-ink-600 underline underline-offset-3" title={project.scenario?.name}>{project.scenario?.name ?? 'Scenarios'}</span>}
        </button>
        {saved}
        <div className="ml-auto flex flex-wrap items-center gap-x-4.5 gap-y-1">
          <TextLink label="Search" onClick={onSearch} />
          <TextLink label="Library" onClick={onLibrary} />
          {onSettings && <TextLink label="Settings" onClick={onSettings} />}
          {assistant && (
            <button className="ui-focus flex min-h-ui-control cursor-pointer items-center gap-2 rounded-ui border border-control bg-bg px-ui-control-x text-ui font-semibold" onClick={assistant.onClick} type="button">
              <AssistantSign />
              {assistant.label}
            </button>
          )}
          <Switch label="Mode" onAgain={onModeAgain} onChange={onMode} options={MODES} value={mode} />
        </div>
      </>}
    </header>
  )
}
