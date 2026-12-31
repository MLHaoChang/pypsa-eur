// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { stateText as words } from '../../texts/parts/states'
import { StatusWord } from '../StatusWord'
import type { Stage, StatusKind } from '../contracts'

const TONE: Record<Stage['state'], StatusKind> = {
  done: 'passed',
  running: 'neutral',
  waiting: 'neutral',
  stopped: 'failed',
  skipped: 'neutral',
}

export function StageList({ stages }: { stages: readonly Stage[] }) {
  return (
    <ol aria-label={words.stages} className="divide-y divide-line text-ui">
      {stages.map(stage => (
        <li className="flex min-h-ui-row items-center justify-between gap-ui-field-x py-ui-tag-y" key={stage.id}>
          <div className="min-w-0 wrap-anywhere">
            <p className="font-semibold">{stage.text}</p>
            {stage.detail && <p className="text-ui-small text-ink-700">{stage.detail}</p>}
          </div>
          <StatusWord kind={TONE[stage.state]} word={words.stage[stage.state]} />
        </li>
      ))}
    </ol>
  )
}
