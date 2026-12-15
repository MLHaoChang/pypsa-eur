import { useQuery } from '@tanstack/react-query'
import { campusApi, type DcLoadInput } from '../../../api/campusElectrical'
import { nk } from '../../../utils/queryKeys'

/** GET .../dc-load: the inputs with their source (DC COH 05a). Null on a project without a data-centre load. */
export function useDcLoadInputs(project: string | null | undefined) {
  const q = useQuery({
    queryKey: nk(project ?? '', 'dc-load', 'inputs'),
    queryFn: () => campusApi.getDcLoad(project as string),
    enabled: !!project, retry: false,
  })
  const byKey = (k: string): DcLoadInput | undefined => q.data?.inputs.find(i => i.key === k)
  return { ...q, byKey }
}
