import { useMemo } from 'react'
import { useHubTemplate } from '../pages/hubDesign/useHubData'
import { withLedgerWords, type FieldWord } from '../catalogue/fieldWords'

/** Field words for the open project: the catalogue's plain names, plus the template
 *  ledger's label for a field the catalogue does not hold. */
export function useFieldWord(): FieldWord {
  const { template } = useHubTemplate()
  return useMemo(() => withLedgerWords(template?.ledger), [template])
}
