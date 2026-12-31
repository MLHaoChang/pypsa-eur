import type { ProjectInfo } from '../api/types'
import { canChange } from '../pages/projectsHome/ProjectCardMenu'
import { buildScenarioForest, collectSubtree, scopeToProjectTree } from '../pages/ScenariosPanel'

type Range = [start: number, end: number]
type Field = 'name' | 'description' | 'type' | 'owner'

export type Hit = {
  project: ProjectInfo
  score: number
  matched: { field: Field; ranges: Range[] }[]
  /** Name of the visible root within the project's owner namespace. */
  base: string | null
}

export type SearchOptions = {
  filter?: { access?: 'edit' | 'view'; kind?: string; type?: string; finished?: boolean; hideMissing?: boolean }
  sort?: 'relevance' | 'name' | 'newest'
}

type Group = { base: ProjectInfo; hits: Hit[]; baseMatched: boolean }
type Folded = { text: string; original?: Range[] }

const fields = [
  { field: 'name', key: 'name', weight: 8 },
  { field: 'description', key: 'scenario_description', weight: 4 },
  { field: 'type', key: 'scenario_type', weight: 3 },
  { field: 'owner', key: 'owner_email', weight: 2 },
] as const

const accent = /\p{M}/gu
const clusters = /\P{M}\p{M}*|\p{M}+/gu
const wordCharacter = /[\p{L}\p{N}]/u
const names = new Intl.Collator('en', { sensitivity: 'base' })
const queryLimit = 200

function folded(value: string): Folded {
  if (/^[\x00-\x7f]*$/.test(value)) return { text: value.toLowerCase() }
  let text = ''
  const original: Range[] = []
  // Fold complete base characters with their accents. Every UTF-16 code unit
  // in the folded spelling still points to the whole original cluster.
  for (const cluster of value.matchAll(clusters)) {
    const lower = cluster[0].normalize('NFD').toLowerCase().replace(accent, '').replace(/ς/g, 'σ')
    const range: Range = [cluster.index, cluster.index + cluster[0].length]
    for (let i = 0; i < lower.length; i++) original.push(range)
    text += lower
  }
  return { text, original }
}

function queryWords(query: string): string[] {
  let clipped = query
  if (query.length > queryLimit) {
    // At most 200 Unicode characters without splitting a surrogate pair.
    clipped = ''
    let count = 0
    for (const character of query) {
      if (count++ === queryLimit) break
      clipped += character
    }
  }
  return [...new Set(folded(clipped).text.split(/\s+/u).filter(Boolean))]
}

function isWordStart(text: string, offset: number): boolean {
  if (!offset) return true
  const previous = text.charCodeAt(offset - 1)
  if (previous < 128) {
    return !((previous >= 48 && previous <= 57) || (previous >= 97 && previous <= 122))
  }
  const units = previous >= 0xdc00 && previous <= 0xdfff ? 2 : 1
  return !wordCharacter.test(text.slice(Math.max(0, offset - units), offset))
}

function unify(ranges: Range[]): Range[] {
  if (ranges.length < 2) return ranges
  ranges.sort(([a, endA], [b, endB]) => a - b || endA - endB)
  const result: Range[] = []
  for (const [start, end] of ranges) {
    const last = result[result.length - 1]
    if (last && start < last[1]) last[1] = Math.max(last[1], end)
    else result.push([start, end])
  }
  return result
}

function match(project: ProjectInfo, words: readonly string[]): Hit | undefined {
  if (!words.length) return { project, score: 0, matched: [], base: null }
  const searchable: { field: Field; weight: number; value: Folded; ranges: Range[] }[] = []
  for (const { field, key, weight } of fields) {
    const text = project[key]
    if (text) searchable.push({ field, weight, value: folded(text), ranges: [] })
  }
  let score = 0
  for (const word of words) {
    let best = 0
    for (const { value, weight, ranges } of searchable) {
      let start = value.text.indexOf(word)
      while (start !== -1) {
        const end = start + word.length
        best = Math.max(best, weight + (isWordStart(value.text, start) ? 2 : 0))
        ranges.push(value.original ? [value.original[start][0], value.original[end - 1][1]] : [start, end])
        start = value.text.indexOf(word, end)
      }
    }
    if (!best) return undefined
    score += best
  }
  const matched: Hit['matched'] = []
  for (const { field, ranges } of searchable) if (ranges.length) matched.push({ field, ranges: unify(ranges) })
  return { project, score, matched, base: null }
}

function matchesFilter(project: ProjectInfo, filter: SearchOptions['filter']): boolean {
  if (!filter) return true
  return (filter.access === undefined || filter.access === (canChange(project) ? 'edit' : 'view'))
    && (filter.kind === undefined || project.project_kind === filter.kind)
    && (filter.type === undefined || project.scenario_type === filter.type)
    && (filter.finished === undefined || Boolean(project.study_finished) === filter.finished)
    && (!filter.hideMissing || !project.missing)
}

const ownerKey = (project: ProjectInfo) => project.owner_email?.trim().toLowerCase() ?? ''

function ownerProjects(projects: readonly ProjectInfo[]): Map<string, ProjectInfo[]> {
  const owners = new Map<string, ProjectInfo[]>()
  for (const project of projects) {
    const key = ownerKey(project)
    const existing = owners.get(key)
    if (existing) existing.push(project)
    else owners.set(key, [project])
  }
  return owners
}

function uniqueNames(projects: readonly ProjectInfo[]): Map<string, ProjectInfo | null> {
  const names = new Map<string, ProjectInfo | null>()
  for (const project of projects) names.set(project.name, names.has(project.name) ? null : project)
  return names
}

function indexTree(projects: ProjectInfo[], current?: ProjectInfo): Map<ProjectInfo, ProjectInfo> {
  const roots = new Map<ProjectInfo, ProjectInfo>()
  const originals = uniqueNames(projects)
  const collisions = originals.size !== projects.length
  // The panel's forest accepts name-based pointers. Give every row a distinct
  // name if an owner has collisions, and leave ambiguous parent names unresolved.
  const aliases = collisions ? new Map(projects.map((project, index) => [project, String(index)])) : undefined
  const working = projects.map((project, index) => {
    if (!aliases) return project.bundle_owned ? { ...project, bundle_owned: false } : project
    const parent = project.parent_project ? originals.get(project.parent_project) : null
    return { ...project, name: String(index), parent_project: parent ? aliases.get(parent) : null, bundle_owned: false }
  })
  const resolve = (name: string) => collisions ? projects[Number(name)] : originals.get(name)!
  const scoped = current ? scopeToProjectTree(working, aliases ? aliases.get(current) : current.name) : working
  for (const node of buildScenarioForest(scoped)) {
    const base = resolve(node.project.name)
    for (const member of collectSubtree(node)) roots.set(resolve(member.name), base)
  }
  return roots
}

function compareProjects(a: ProjectInfo, b: ProjectInfo) {
  return names.compare(a.name, b.name)
    || (a.id ?? '').localeCompare(b.id ?? '')
    || a.name.localeCompare(b.name)
    || ownerKey(a).localeCompare(ownerKey(b))
}

function timestamp(value: string): number {
  const date = Date.parse(value)
  return Number.isFinite(date) ? date : -Infinity
}

export function search(projects: readonly ProjectInfo[], query: string, options: SearchOptions = {}): Hit[] {
  const words = queryWords(query)
  const hits: Hit[] = []
  for (const project of projects) {
    if (!matchesFilter(project, options.filter)) continue
    const result = match(project, words)
    if (result) hits.push(result)
  }
  if (hits.some(hit => hit.project.parent_project)) {
    const owners = ownerProjects(projects)
    const roots = new Map<string, Map<ProjectInfo, ProjectInfo>>()
    for (const hit of hits) {
      if (!hit.project.parent_project) continue
      const owner = ownerKey(hit.project)
      let indexed = roots.get(owner)
      if (!indexed) {
        indexed = indexTree(owners.get(owner) ?? [])
        roots.set(owner, indexed)
      }
      const base = indexed.get(hit.project)
      if (base && base !== hit.project) hit.base = base.name
    }
  }

  const ordering = options.sort ?? 'relevance'
  return hits.sort((a, b) => {
    const order = ordering === 'relevance' ? b.score - a.score
      : ordering === 'newest' ? timestamp(b.project.created_at) - timestamp(a.project.created_at) : 0
    return order || compareProjects(a.project, b.project)
  })
}

export function groupByBase(hits: readonly Hit[], all: readonly ProjectInfo[]): Group[] {
  const owners = ownerProjects(all)
  const byHit = ownerProjects(hits.map(hit => hit.project))
  const canonical = new Map<ProjectInfo, ProjectInfo>()
  const roots = new Map<ProjectInfo, ProjectInfo>()
  for (const [owner, matches] of byHit) {
    const available = owners.get(owner) ?? []
    const present = new Set(available)
    const names = uniqueNames(available)
    const ids = new Map(available.flatMap(row => row.id ? [[row.id, row] as const] : []))
    for (const hit of matches) {
      const project = present.has(hit) ? hit : (hit.id ? ids.get(hit.id) : names.get(hit.name)) ?? hit
      canonical.set(hit, project)
    }
    if (matches.some(hit => canonical.get(hit)?.parent_project)) {
      const scoped = matches.length === 1 ? canonical.get(matches[0]) : undefined
      for (const [project, base] of indexTree(available, scoped)) roots.set(project, base)
    }
  }

  const groups = new Map<ProjectInfo, Group>()
  for (const hit of hits) {
    const project = canonical.get(hit.project) ?? hit.project
    const base = roots.get(project) ?? project
    const group = groups.get(base) ?? { base, hits: [], baseMatched: false }
    group.hits.push(hit)
    group.baseMatched ||= project === base
    groups.set(base, group)
  }
  return [...groups.values()]
}
