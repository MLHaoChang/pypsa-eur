// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import type { ProjectInfo } from '../../../api/types'
import { groupByBase, search, type Hit } from '../../../utils/projectSearch'
import { countScenarios, isRootProject, sortProjectsByRecency } from '../../projectsHome'

const separateLetters: Record<string, string> = { ø: 'o', Ø: 'O', ł: 'l', Ł: 'L', ß: 'ss', ẞ: 'SS' }
const separate = /[øØłŁßẞ]/g
const clusters = /\P{M}\p{M}*|\p{M}+/gu
const fold = (text: string) => text.replace(separate, char => separateLetters[char])
const fields = {
  name: 'name', description: 'scenario_description', type: 'scenario_type', owner: 'owner_email',
} as const
type MatchRange = [start: number, end: number]

function projectText(value: string) {
  const positions: MatchRange[] = []
  let text = ''
  for (const cluster of value.matchAll(clusters)) {
    const replacement = fold(cluster[0])
    for (let codeUnit = 0; codeUnit < replacement.length; codeUnit++) {
      positions.push([cluster.index, cluster.index + cluster[0].length])
    }
    text += replacement
  }
  return { text, positions }
}

function originalRanges(ranges: MatchRange[], positions: MatchRange[]) {
  const result: MatchRange[] = []
  for (const [a, b] of ranges) {
    const start = positions[a][0]
    const end = positions[b - 1][1]
    const previous = result.at(-1)
    if (previous && start < previous[1]) previous[1] = Math.max(previous[1], end)
    else result.push([start, end])
  }
  return result
}

/** Searches projected spelling with the shared scorer and returns original rows and highlight spans. */
function findProjects(projects: readonly ProjectInfo[], text: string): Hit[] {
  const originals = new Map<ProjectInfo, { project: ProjectInfo; offsets: Map<keyof typeof fields, MatchRange[]> }>()
  const candidates = projects.map(project => {
    const projected = { ...project, parent_project: null }
    const offsets = new Map<keyof typeof fields, MatchRange[]>()
    for (const field of Object.keys(fields) as (keyof typeof fields)[]) {
      const key = fields[field]
      const value = project[key]
      if (!value) continue
      const mapped = projectText(value)
      projected[key] = mapped.text
      offsets.set(field, mapped.positions)
    }
    originals.set(projected, { project, offsets })
    return projected
  })
  return search(candidates, fold(text)).map(hit => {
    const original = originals.get(hit.project)!
    return { ...hit, project: original.project, matched: hit.matched.map(match => ({
      ...match, ranges: originalRanges(match.ranges, original.offsets.get(match.field)!),
    })) }
  })
}

export const ownerKey = (project: ProjectInfo) => project.owner_email?.trim().toLowerCase() ?? ''
export const cardKey = (project: ProjectInfo) => project.id ?? JSON.stringify([ownerKey(project), project.name])

export interface ProjectCardRow {
  project: ProjectInfo
  nameMarks: MatchRange[]
  scenarios: number
}

export function projectCards(projects: readonly ProjectInfo[], term: string, recentId: string | null): ProjectCardRow[] {
  const recentMatches = projects.filter(project => project.id === recentId || project.name === recentId)
  const recent = recentMatches.find(project => project.id === recentId)
    ?? (recentMatches.length === 1 ? recentMatches[0] : undefined)
  const recentRoot = recent && (isRootProject(recent) ? recent : groupByBase([
    { project: recent, matched: [], score: 0, base: null },
  ], projects)[0]?.base)
  const owners = new Map<string, ProjectInfo[]>()
  for (const project of projects) {
    const key = ownerKey(project)
    const sameOwner = owners.get(key)
    if (sameOwner) sameOwner.push(project)
    else owners.set(key, [project])
  }
  const rows = term.trim()
    ? groupByBase(findProjects(projects, term), projects).filter(group => isRootProject(group.base)).map(group => ({
      project: group.base,
      nameMarks: group.hits.find(hit => hit.project === group.base)?.matched.find(match => match.field === 'name')?.ranges ?? [],
    }))
    : sortProjectsByRecency(projects.filter(isRootProject)).map(project => ({ project, nameMarks: [] }))
  const first = recentRoot ? rows.findIndex(row => row.project === recentRoot) : -1
  if (first > 0) rows.unshift(...rows.splice(first, 1))
  return rows.map(row => ({
    ...row, scenarios: countScenarios(owners.get(ownerKey(row.project)) ?? [], row.project.name),
  }))
}

export function takenName(project: ProjectInfo, projects: readonly ProjectInfo[], wanted: string) {
  // The project list is scoped to one organization, where names are unique across owners.
  return projects.some(other => cardKey(other) !== cardKey(project) && other.name === wanted)
}
