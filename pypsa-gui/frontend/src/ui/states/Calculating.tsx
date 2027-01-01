// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { LoaderCircle } from 'lucide-react'
import { stateText as words } from '../../texts/parts/states'
import { Button } from '../Button'
import { Heading } from '../Heading'
import type { CalculatingProps } from '../contracts'
import { StageList } from './StageList'

export function Calculating({ stages, progress, timeLeft, mayClose, onAbort, stopping }: CalculatingProps) {
  const share = timeLeft && progress !== null && Number.isFinite(progress)
    ? Math.max(0, Math.min(1, progress)) : undefined
  return (
    <section className="grid gap-ui-field-x text-ui text-text">
      <div className="grid gap-ui-tag-y" role="status">
        <div className="flex items-center gap-2">
          <LoaderCircle aria-hidden="true" className="size-4 shrink-0 motion-safe:animate-spin" />
          <Heading level={2} text={words.calculating} />
        </div>
        <p>{timeLeft || words.timeUnknown}</p>
      </div>
      <progress aria-label={words.progress}
        className="h-ui-tag-y w-full appearance-none overflow-hidden rounded-ui bg-plain-tint [&::-moz-progress-bar]:bg-chosen [&::-webkit-progress-bar]:bg-plain-tint [&::-webkit-progress-value]:bg-chosen"
        max={1} value={share} />
      {mayClose && <p className="text-ink-700">{words.mayClose}</p>}
      {stages.length > 0 && <StageList stages={stages} />}
      {onAbort && <div className="justify-self-start">
        <Button ariaLabel={words.stopLabel} disabled={stopping ? words.stopping : undefined}
          label={words.stop} onClick={onAbort} />
      </div>}
    </section>
  )
}
