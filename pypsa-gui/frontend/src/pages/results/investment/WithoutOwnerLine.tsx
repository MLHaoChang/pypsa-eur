import { InputsLink } from '../commercialResults'
import { withoutOwnerWords } from './financeModel'

/** The built assets no owner entry names, with the way to set one (DC study chain 61); nothing when there is none.
 *  `section` is the Investment section it stands in, which Back shows again. */
export default function WithoutOwnerLine({ flags, section, testId }:
  { flags: unknown; section: 'case' | 'business_case'; testId: string }) {
  const words = withoutOwnerWords(flags)
  if (!words) return null
  return (
    <p role="note" className="text-warn" data-testid={testId}>
      {words}{' '}
      <InputsLink block="parties" openAt="vf-d-assets" label="Asset owners ›" testId={`${testId}-link`}
                  backTo="Investment" back={{ tab: 'investment', section }} />
    </p>
  )
}
