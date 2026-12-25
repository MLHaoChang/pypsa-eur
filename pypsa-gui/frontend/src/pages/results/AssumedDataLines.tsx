import type { EhAssumedRanges } from '../../api/simulation'

/** What a reliability result leaves out about assumed failure data, and the supply without any (`range_text` on the server). */
export function AssumedDataLines({ said, noData, testId }: {
  said?: Pick<EhAssumedRanges, 'notes'> | null; noData?: string | null; testId: string
}) {
  if (!said?.notes?.length && !noData) return null
  return (
    <div className="flex flex-col gap-0.5 text-[11px]" data-testid={testId}>
      {noData && <p className="text-warn" data-testid={`${testId}-none`}>{noData}</p>}
      {said?.notes?.map(x => <p key={x} className="text-muted">{x}</p>)}
    </div>
  )
}
