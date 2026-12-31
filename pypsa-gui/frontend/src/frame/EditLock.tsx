// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { Band } from '../ui/Band'
import type { EditLockProps } from '../ui/contracts'
import { readOnlyBannerMessage } from '../utils/mutationGuard'

/** Says why nothing can be changed. A calculation says so itself, on the line with its progress. */
export function EditLock({ reason, holder, owner, onAskPermission }: EditLockProps) {
  if (reason === 'writable' || reason === 'solving') return null
  const text = reason === 'viewer'
    ? `You can look at everything, but not change it.${owner ? ` Ask ${owner} for edit access.` : ''}`
    : readOnlyBannerMessage(reason, holder, owner)
  if (!text) return null
  return <Band action={onAskPermission && { label: 'Ask for permission', onClick: onAskPermission }} kind="viewOnly" text={text} />
}
