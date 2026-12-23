/** The refusal of a change to a project that was replaced on the server
 *  (`services/context_use.py`). */
export const PROJECT_REPLACED = 'project_context_replaced'

/** The save state while the banner stands: neither saved nor unsaved is known. */
export const RELOAD_NEEDED = 'Reload needed'

export function replacedSentence(project: string): string {
  return `“${project}” was replaced while it was open here. Reload to continue, `
    + 'then check your last change: it may not have been kept.'
}
