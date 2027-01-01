// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { Link } from 'react-router-dom'
import type { ProjectInfo } from '../../../api/types'
import { projectsText as words } from '../../../texts/pages/startProjects'
import { cardActions, type CardAction } from '../../projectsHome/ProjectCardMenu'

type Action = CardAction | 'download'
const labels: Record<Action, string> = {
  open: words.open, rename: words.rename, delete: words.delete, duplicate: words.copy, download: words.download,
}

export function CardMenu({ project, href, onAction }: {
  project: ProjectInfo
  href: string
  onAction: (action: Exclude<Action, 'open'>) => void
}) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const actions: Action[] = cardActions(project)
  if (actions.includes('open')) actions.splice(actions.length - 1, 0, 'download')
  const active = open && actions.length > 0
  useEffect(() => {
    if (!active) return
    menu.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    const outside = (event: PointerEvent) => {
      const target = event.target as Node
      if (!trigger.current?.contains(target) && !menu.current?.contains(target)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [active])

  function close(focus: boolean) {
    setOpen(false)
    if (focus) trigger.current?.focus()
  }

  function onMenuKey(event: KeyboardEvent) {
    const items = [...(menu.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? [])]
    if (!items.length) return
    const current = items.indexOf(document.activeElement as HTMLElement)
    if (event.key === 'Escape') {
      event.preventDefault()
      close(true)
    } else if (event.key === 'Tab') {
      close(true)
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp' || event.key === 'Home' || event.key === 'End') {
      event.preventDefault()
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
        : (current + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
      items[next].focus()
    }
  }

  if (!actions.length) return null
  const look = 'ui-focus block w-full px-ui-field-x py-ui-tag-y text-left hover:bg-chosen-tint'
  return (
    <div className="relative z-10 shrink-0" onKeyDown={onMenuKey}>
      <button ref={trigger} type="button" data-project-more aria-label={words.moreFor(project.name, project.owner_email ?? undefined)}
        aria-haspopup="menu" aria-controls={active ? id : undefined} aria-expanded={active}
        className="ui-focus min-h-ui-control cursor-pointer rounded-ui px-ui-tag-x text-ui-small font-semibold underline"
        onClick={() => setOpen(!active)}>{words.more}</button>
      {active && (
        <div id={id} ref={menu} role="menu" aria-label={words.moreFor(project.name, project.owner_email ?? undefined)}
          className="absolute right-0 top-full z-20 min-w-ui-input rounded-ui border border-control bg-bg py-ui-tag-y text-ui">
          {actions.map(action => action === 'open'
            ? <Link className={look} key={action} to={href} role="menuitem" tabIndex={-1} onClick={() => close(false)}>
              {labels[action]}</Link>
            : <button className={look} key={action} type="button" role="menuitem" tabIndex={-1}
              onClick={() => { close(true); onAction(action) }}>{labels[action]}</button>)}
        </div>
      )}
    </div>
  )
}
