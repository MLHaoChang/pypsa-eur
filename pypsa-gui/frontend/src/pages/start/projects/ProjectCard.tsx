// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { Layers } from 'lucide-react'
import { Link } from 'react-router-dom'
import { getPostLoginPath } from '../../../auth/resume'
import type { ProjectInfo } from '../../../api/types'
import { projectsText as words } from '../../../texts/pages/startProjects'
import { Band } from '../../../ui/Band'
import { Picture } from '../../../ui/Picture'
import { StatusWord } from '../../../ui/StatusWord'
import type { PictureProps, Status } from '../../../ui/contracts'
import type { CardAction } from '../../projectsHome/ProjectCardMenu'
import { CardMenu } from './CardMenu'
import { RenameProject } from './ProjectEdits'
import type { ProjectCardRow } from './projectCards'

export interface CardDetails { kind?: string; place?: string; chip?: Status }

function HighlightedName({ name, marks }: { name: string; marks: ProjectCardRow['nameMarks'] }) {
  let end = 0
  return (
    <>
      {marks.map(([start, next]) => {
        const before = name.slice(end, start)
        end = next
        return <span key={start}>{before}<mark className="bg-chosen-tint text-text">{name.slice(start, next)}</mark></span>
      })}
      {name.slice(end)}
    </>
  )
}

export function ProjectCard({ row, details, picture, ownerLabel, renaming, projects, onDoneRenaming, onAction, downloadError }: {
  row: ProjectCardRow
  details?: CardDetails
  picture?: PictureProps
  ownerLabel?: string
  renaming: boolean
  projects: readonly ProjectInfo[]
  onDoneRenaming: (name?: string) => void
  onAction: (action: Exclude<CardAction, 'open'> | 'download') => void
  downloadError?: string
}) {
  const { project, nameMarks, scenarios } = row
  const href = getPostLoginPath(project.id ?? project.name)
  return (
    <article className="relative flex h-full flex-col rounded-ui-card border border-line bg-bg text-text">
      <div className="overflow-hidden rounded-t-ui-card">
        <Picture {...picture ?? { name: '', alt: '', fallback: <Layers className="size-ui-control" aria-hidden /> }} />
      </div>
      <div className="grid grow gap-ui-tag-y p-ui-field-x">
        {renaming ? <RenameProject project={project} projects={projects} onDone={onDoneRenaming} />
          : <h2 className="text-ui-h3 font-semibold wrap-anywhere">
            {project.missing ? <HighlightedName name={project.name} marks={nameMarks} />
              : <Link to={href} data-project-open aria-label={words.openProject(project.name, ownerLabel)}
                className="ui-focus rounded-ui after:absolute after:inset-0 after:rounded-ui-card">
                <HighlightedName name={project.name} marks={nameMarks} />
              </Link>}
          </h2>}
        {(details?.kind || details?.place) && <p className="text-ui-small text-ink-600">
          {[details.kind, details.place].filter(Boolean).join(', ')}
        </p>}
        {ownerLabel && <p className="text-ui-small text-ink-600 wrap-anywhere">{ownerLabel}</p>}
        {project.my_access === 'view' && <Band kind="viewOnly" text={words.viewOnly} />}
        {project.missing ? <p className="text-ui-small text-ink-600">{words.filesMissing}</p>
          : project.details_unreadable && <p className="text-ui-small text-ink-600">{words.detailsUnreadable}</p>}
        {project.has_orphan_tmp && <StatusWord kind="attention" word={words.interruptedSave} />}
        {downloadError && <p role="alert" className="text-ui-small text-failed">{downloadError}</p>}
        <div className="mt-auto flex flex-wrap items-center gap-x-ui-field-x">
          {details?.chip && !project.missing && <StatusWord {...details.chip} />}
          {scenarios > 0 && <span className="text-ui-small text-ink-600">{words.scenarios(scenarios)}</span>}
          <div className="ml-auto"><CardMenu project={project} href={href} onAction={onAction} /></div>
        </div>
      </div>
    </article>
  )
}
