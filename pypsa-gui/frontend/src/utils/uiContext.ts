/**
 * What the user is looking at, for the model.
 *
 * The app→model half of the deixis channel (spec:
 * docs/superpowers/specs/2026-08-05-assistant-presence-and-deixis-design.md).
 * The agent→UI half has been complete for a while — twelve panels, canvas
 * views, Results sub-tabs, the compare rail, all reachable from tools. Nothing
 * travelled the other way, so the phrasing people actually use with an
 * assistant had no referent: "why is THIS so high?", "compare it to THE OTHER
 * ONE", "explain THIS".
 *
 * ── Identifiers only ───────────────────────────────────────────────────────
 *
 * No values, no chart data, no screenshot. The model reads live state through
 * the tool surface, which runs the same code paths the UI does. Pasting values
 * here creates a second source for the same fact, and this copy is the stale
 * one: captured at send time, blind to an edit landing mid-turn and to changes
 * the model itself just made — with nothing to make the model prefer the tool
 * over the text in front of it.
 *
 * Context says WHAT YOU ARE LOOKING AT. Tools say WHAT IS TRUE.
 *
 * That boundary is also what stops this payload growing every time a panel is
 * added. `chat_service._format_ui_context` enforces the same allowlist
 * server-side, so a client that starts attaching numbers fails closed rather
 * than quietly succeeding — this file is the layer someone will edit in a
 * hurry.
 *
 * ── Its own module ────────────────────────────────────────────────────────
 *
 * Not inlined in ChatPanel.tsx, where it would be a handful of lines in a
 * 2,200-line component: untestable in isolation, and invisible to whoever
 * adds the next panel and needs to decide whether it belongs here.
 */
import { useChatStore } from '../store/chatStore'
import { useUIStore } from '../store/uiStore'
import { useHubDesignStore, type HubStep } from '../pages/hubDesign/hubDesignStore'
import type { SitePart } from '../api/flow'
import { displayedResultsSource, type ResultsSourceBinding } from './resultsSource'

export interface UiContext {
  panel?: string
  canvas_view?: string
  selected_component?: { class: string; name: string }
  compare_rail_open?: boolean
  snapshot_index?: number
  results_tab?: string
  results_source?: ResultsSourceBinding
  // Guided-mode spec §6.2 — present ONLY in Guided (review B9): an Expert
  // context carries neither key, so its request body is unchanged.
  ui_mode?: 'guided'
  guided_step?: HubStep
  // Chat harness issue 06 — only while a workflow is active: lets the
  // backend rebind a session that lost its state. Absent otherwise, so a
  // context without a workflow is byte-identical to before.
  workflow?: { id: string; step: string }
  // SC-07 S2 — only while Site 3D shows a Site: which Site and part are
  // open. Names only; the server re-reads the scene for the [site 3d] block.
  site_scene?: { site_id: string; part: SitePart }
  // project-io 05 S3 — only while the import dialog's "Ask the assistant" is on:
  // the preview's sha256, nothing else. The server re-reads the rows by it.
  model_import_preview?: string
}

export function buildUiContext(): UiContext | null {
  const s = useUIStore.getState()
  const ctx: UiContext = {}

  if (s.activeSlidePanel) ctx.panel = s.activeSlidePanel
  if (s.activeSlidePanel === 'results') {
    const tab = document.querySelector<HTMLElement>('[data-active-results-tab]')?.dataset.activeResultsTab
    if (tab) {
      ctx.results_tab = tab
      const source = displayedResultsSource(tab)
      // Identifiers/window positions only. Never send numerical result rows.
      if (source?.project_name === s.currentProject) ctx.results_source = source
    }
  }

  // A half-built selection is a real state — `selectedComponent` is written
  // from several canvas call sites. `{class: 'Generator'}` with no name names
  // nothing, and handing it over invites the model to guess which generator.
  const sel = s.selectedComponent
  if (sel && sel.type && sel.name) {
    ctx.selected_component = { class: sel.type, name: sel.name }
  }

  // Only when true / non-zero. The payload rides on every turn, so a key
  // saying "the rail is closed" is tokens spent to report a non-event.
  if (s.compareRailOpen) ctx.compare_rail_open = true
  if (s.resultsSnapshotIdx > 0) ctx.snapshot_index = s.resultsSnapshotIdx

  // The canvas view is always SOMETHING, so on its own at the default it says
  // nothing worth sending — but alongside anything else it is the difference
  // between "looking at the schematic" and "looking at the satellite map",
  // which changes what a question about "this bus" is likely to mean.
  const interesting = Object.keys(ctx).length > 0
  if (interesting || s.canvasView !== 'blank') ctx.canvas_view = s.canvasView

  // After the canvas rule, so being in Guided does not by itself make the
  // default canvas worth reporting. The backend adds the Guided rules for
  // the turn from this key (chat_service._format_ui_context).
  if (s.uiMode === 'guided') {
    ctx.ui_mode = 'guided'
    if (s.activeSlidePanel === 'hubDesign') ctx.guided_step = useHubDesignStore.getState().step
  }

  if (s.canvasView === 'site' && s.activeSiteId) ctx.site_scene = { site_id: s.activeSiteId, part: s.sitePart }

  if (s.modelImportAskSha && /^[0-9a-f]{64}$/.test(s.modelImportAskSha)) ctx.model_import_preview = s.modelImportAskSha

  const wf = useChatStore.getState().workflow
  if (wf) ctx.workflow = { id: wf.id, step: wf.step }

  return Object.keys(ctx).length > 0 ? ctx : null
}
