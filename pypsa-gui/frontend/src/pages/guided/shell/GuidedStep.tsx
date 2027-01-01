// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useId, type ReactNode } from 'react'
import { Heading } from '../../../ui/Heading'
import { StepEnd } from '../../../ui/StepParts'
import type { Status } from '../../../ui/contracts'

interface GuidedStepProps {
  title: string
  subtitle?: string
  status?: Status
  aside?: ReactNode
  children: ReactNode
  onBack?: () => void
  backDisabled?: string
  onNext: () => void
  nextDisabled?: string
}

export function GuidedStep({ title, subtitle, status, aside, children, onBack, backDisabled, onNext, nextDisabled }: GuidedStepProps) {
  const headingId = useId()
  return (
    <section aria-labelledby={headingId}>
      <Heading id={headingId} level={1} text={title} subtitle={subtitle} status={status} aside={aside} />
      <div className="mt-6 space-y-3">{children}</div>
      <StepEnd back={onBack && { label: 'Back', onClick: onBack, disabled: backDisabled }}
        next={{ label: 'Next', onClick: onNext, disabled: nextDisabled }} />
    </section>
  )
}
