import type { AuthUser } from '../api/auth'

/** What the pre-React gate in spa.html learned: its verdict and the answers it already has. */
export interface BootAnswers {
  state: string
  health?: { auth_enabled?: boolean }
  me?: AuthUser
}

/** As long as the API client waits; spa.html's gate uses the same number. */
export const START_UP_TIMEOUT_MS = 30000

let kept: Partial<BootAnswers> = {}

export function keepBootAnswers(answers: BootAnswers | undefined): void {
  kept = { ...answers }
}

/** Each answer is used once, for the first check after a page load. Every later check asks the server. */
export function takeBootAnswer<K extends 'health' | 'me'>(key: K): BootAnswers[K] | undefined {
  const answer = kept[key]
  delete kept[key]
  return answer
}

/** The wait after a number of failed start-up checks: 2, 4, 8, then every 15 seconds. */
export function retryDelayMs(failures: number): number {
  return Math.min(1000 * 2 ** failures, 15000)
}
