import type { EhAssumedRanges } from '../../api/simulation'

/** What a reliability result leaves out: whatever the verdict, about assumed failure data, the supply without any
 *  (`range_text` on the server), and the branches that loads depend on without a second way (`feeds`, E4-13). */
export function AssumedDataLines({ said, noData, notCounted, feeds, testId }: {
  said?: Pick<EhAssumedRanges, 'notes'> | null; noData?: string | null; notCounted?: string[] | null; feeds?: string | null; testId: string
}) {
  if (!said?.notes?.length && !noData && !notCounted?.length && !feeds) return null
  return (
    <div className="flex flex-col gap-0.5 text-[11px]" data-testid={testId}>
      {noData && <p className="text-warn" data-testid={`${testId}-none`}>{noData}</p>}
      {notCounted?.map(x => <p key={x} className="text-text">{x}</p>)}
      {feeds && <p className="text-text" data-testid={`${testId}-feeds`}>{feeds}</p>}
      {said?.notes?.map(x => <p key={x} className="text-muted">{x}</p>)}
    </div>
  )
}
