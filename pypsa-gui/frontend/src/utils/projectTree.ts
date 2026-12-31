import type { ProjectInfo } from '../api/types'

/** The project at the top of the chain of parents; the name itself when it has none. Safe on a loop. */
export function projectRoot(projects: readonly ProjectInfo[], name: string): string {
  const byName = new Map(projects.map(p => [p.name, p]))
  const seen = new Set<string>()
  let root = name
  while (!seen.has(root)) {
    seen.add(root)
    const parent = byName.get(root)?.parent_project
    if (!parent || !byName.has(parent)) break
    root = parent
  }
  return root
}
