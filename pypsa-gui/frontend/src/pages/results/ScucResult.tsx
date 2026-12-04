// ── Cover the loss of a unit (DC study chain 22, PR B) ──────────────────────
// The generator-contingency SCUC result of the last solve, read from
// `/results/scuc`. Shown on Results › Summary, in both modes, only when that
// solve covered the loss of a unit: off renders nothing, and so does a solve
// in flight (no card from an earlier run).
//
// It names the losses the commitment covered, the response time, and the
// runtime of every build (one per rolling window), so the cost of the extra
// rows is visible. The words are the reliability settings' own ("Losses to
// cover", "Response time"); the engine's name for the method is never shown.
import { useQuery } from '@tanstack/react-query'
import { scucApi, type ScucPayload, type ScucWindow } from '../../api/scuc'
import { simulationApi } from '../../api/simulation'
import { useUIStore } from '../../store/uiStore'
import { nk } from '../../utils/queryKeys'

/** Seconds in words: "0.42 s", "12.3 s", "—" when the build's solve never ended. */
export function seconds(s: number | null | undefined): string {
  if (s == null || !Number.isFinite(s)) return '—'
  return `${s < 10 ? s.toFixed(2) : s.toFixed(1)} s`
}

function windowName(w: ScucWindow): string {
  return w.window == null ? 'Full horizon' : `Window ${w.window + 1}`
}

export default function ScucResult() {
  const project = useUIStore(s => s.currentProject)
  const { data: status } = useQuery({ queryKey: nk(project, 'simulationStatus'), queryFn: simulationApi.getStatus })
  const { data, isFetching } = useQuery({
    queryKey: nk(project, 'results', 'scuc'),
    queryFn: scucApi.get,
    retry: false,
    refetchOnWindowFocus: false,
  })
  if (!data || isFetching || status?.running || !data.on) return null
  return <ScucCard payload={data} />
}

export function ScucCard({ payload }: { payload: ScucPayload }) {
  const losses = payload.losses ?? []
  const windows = payload.windows ?? []
  return (
    <section data-testid="summary-scuc"
      className="rounded-card border border-border bg-bg-2 px-4 py-3 flex flex-col gap-2 min-w-0">
      <h3 className="text-h3 font-semibold text-muted">{payload.title}</h3>
      <p className="text-[11px] text-muted" data-testid="scuc-lead">
        Enough units stayed online that the rest of the fleet makes up the loss of any one of these
        within {payload.response_min} min.
      </p>
      {losses.length ? (
        <ul className="text-[11px] flex flex-wrap gap-x-3 gap-y-0.5" data-testid="scuc-losses"
          aria-label="Losses to cover">
          {losses.map(l => (
            <li key={`${l.kind}:${l.name}`}>
              <span className="text-muted">{l.kind}</span> <span className="text-text">{l.name}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-[11px] text-muted" data-testid="scuc-no-losses">
          This network has no unit, battery or grid link whose loss needed covering.
        </p>
      )}
      <p className="text-[11px] text-muted" data-testid="scuc-runtime">
        Runtime: {seconds(payload.build_s)} adding {payload.rows ?? 0} rows, {seconds(payload.solve_s)} solving
        {windows.length > 1 ? `, over ${windows.length} windows` : ''}.
      </p>
      {windows.length > 1 && (
        <details className="text-[10.5px] text-muted" data-testid="scuc-windows">
          <summary className="cursor-pointer">Runtime per window</summary>
          <table className="w-full mt-1 text-[11px]">
            <thead>
              <tr className="text-[9.5px] text-muted text-left">
                <th className="font-normal">Window</th>
                <th className="font-normal text-right">Snapshots</th>
                <th className="font-normal text-right">Rows</th>
                <th className="font-normal text-right">Adding rows</th>
                <th className="font-normal text-right">Solving</th>
              </tr>
            </thead>
            <tbody>
              {windows.map((w, i) => (
                <tr key={i} data-testid={`scuc-window-${i}`}>
                  <td className="py-0.5 pr-2 text-text">{windowName(w)}</td>
                  <td className="text-right tabular-nums">{w.snapshots}</td>
                  <td className="text-right tabular-nums">{w.rows}</td>
                  <td className="text-right tabular-nums">{seconds(w.build_s)}</td>
                  <td className="text-right tabular-nums">{seconds(w.solve_s)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </section>
  )
}
