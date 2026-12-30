import type { ProjectInfo } from '../api/types'

export const DETAILS_UNREADABLE = 'Its details cannot be read'

/** What a row of the project list says about its project: `counts`, or that they are not known. */
export function detailsText(project: ProjectInfo, counts: string): string {
  return project.details_unreadable ? DETAILS_UNREADABLE : counts
}
