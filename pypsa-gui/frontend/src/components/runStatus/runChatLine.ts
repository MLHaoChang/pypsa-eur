import { useEffect } from 'react'
import { useChatStore } from '../../store/chatStore'
import { useUIStore } from '../../store/uiStore'
import * as speechOut from '../../utils/speechOut'
import { useRunNotices, type RunNotice } from './runNoticeStore'

/**
 * The finish line in chat and voice (run progress slice 6, PR B). When a run
 * of mine ends, the tab that claimed its notice appends one local, muted
 * `system` line with the toast's own words: no model turn, no SSE frame, no
 * action (the toast holds "Open results", UX review rule (aq)). When speech
 * output is on and a voice session is active, the line is also spoken, once.
 */

/** The chat line's words: exactly the toast's (UX one source). None for the away summary. */
export function runChatLine(notice: RunNotice): string | null {
  return notice.kind === 'away' ? null : notice.text
}

/** The line as spoken: "·" is a sentence break, not a word, and "min" is said in full. */
export function spokenRunLine(text: string): string {
  const t = text
    .replace(/\s*·\s*/g, '. ')
    .replace(/\b(\d+) min\b/g, (_, n: string) => `${n} ${n === '1' ? 'minute' : 'minutes'}`)
  return speechOut.plainTextForSpeech(t)
}

/** A spoken line older than this is news no longer; it is dropped unspoken. */
export const SPOKEN_LINE_MAX_WAIT_MS = 120_000
const RETRY_MS = 500

interface Pending { text: string; live: boolean; at: number }

let liveVoice = false
let queue: Pending[] = []
let retry: ReturnType<typeof setTimeout> | null = null
const announced = new Set<string>()

/** AssistantDock: whether Live speech is on (its state is not `off`). */
export function setLiveVoiceOn(on: boolean): void {
  liveVoice = on
  if (!on) queue = queue.filter(p => !p.live)
}

/** For tests: forget the voice state, the queue and which runs were announced. */
export function resetRunChatLine(): void {
  liveVoice = false
  queue = []
  if (retry) clearTimeout(retry)
  retry = null
  announced.clear()
}

/**
 * Speak the queued lines, one at a time, while nothing else is: never over a
 * reply being spoken or a turn streaming. A line whose voice session ended
 * first (speech turned off, or Live speech stopped) is dropped.
 */
function flush(): void {
  retry = null
  const now = Date.now()
  const speakOn = useUIStore.getState().assistantSpeakEnabled
  queue = queue.filter(p => speakOn && (!p.live || liveVoice) && now - p.at <= SPOKEN_LINE_MAX_WAIT_MS)
  if (queue.length === 0) return
  if (useChatStore.getState().streaming || speechOut.isSpeaking()) {
    retry = setTimeout(flush, RETRY_MS)
    return
  }
  speechOut.speak(queue.shift()!.text)
  if (queue.length > 0) retry = setTimeout(flush, RETRY_MS)
}

/**
 * Append the chat line for `notice`, and queue its spoken form when a voice
 * session is active (`voiceTurn`: the current turn was dictated). Once per
 * run, whatever calls it again.
 */
export function announceRunEnd(notice: RunNotice, voiceTurn: boolean): void {
  const text = runChatLine(notice)
  if (!text || announced.has(notice.id)) return
  announced.add(notice.id)
  useChatStore.getState().appendMessage({ role: 'system', content: text })
  if (!useUIStore.getState().assistantSpeakEnabled || !(liveVoice || voiceTurn)) return
  queue.push({ text: spokenRunLine(text), live: liveVoice, at: Date.now() })
  if (!retry) flush()
}

/**
 * ChatPanel: announce each notice pushed while it is mounted. The store's
 * `push` comes after the one-tab claim (useRunNotifications), so a second tab
 * never gets one; a notice already on screen at mount is not replayed.
 */
export function useRunChatLine(voiceTurn: () => boolean): void {
  useEffect(() => useRunNotices.subscribe((state, prev) => {
    const before = new Set(prev.notices.map(n => n.id))
    // `push` puts the newest first; announce in the order they ended.
    for (const n of [...state.notices].reverse()) {
      if (!before.has(n.id)) announceRunEnd(n, voiceTurn())
    }
  }), [voiceTurn])
}
