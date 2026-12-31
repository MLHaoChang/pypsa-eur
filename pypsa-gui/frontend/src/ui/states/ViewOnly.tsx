// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { stateText as words } from '../../texts/parts/states'
import { VIEWER_CAUSE, VIEWER_MUTATION_MESSAGE } from '../../utils/viewerAccess'
import { Band } from '../Band'
import type { ViewOnlyProps } from '../contracts'

export function ViewOnly({ reason, holder, onAskPermission }: ViewOnlyProps) {
  const action = reason === 'viewer' && onAskPermission
    ? { label: words.permission, onClick: onAskPermission } : undefined
  const details = {
    viewer: action ? VIEWER_CAUSE : VIEWER_MUTATION_MESSAGE,
    'locked-by-user': holder ? words.lockedBy(holder) : words.locked,
    solving: words.solving,
  }
  return (
    <div aria-label={words.viewOnly} className="wrap-anywhere" role="status">
      <Band action={action} kind="viewOnly" text={`${words.viewOnly}. ${details[reason]}`} />
    </div>
  )
}
