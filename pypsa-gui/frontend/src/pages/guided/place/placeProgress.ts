// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://pypsa-eur.readthedocs.io>
// SPDX-License-Identifier: MIT
import { useQuery } from '@tanstack/react-query'
import { campusApi, GRID_CODE_SETTING_KEY, type GridCodeSetting } from '../../../api/campusElectrical'
import { profilesApi, type WeatherChoice } from '../../../api/profiles'
import { siteSceneApi } from '../../../api/siteScene'
import { weatherKey } from '../../../components/series/WeatherBar'
import { SITE_ANCHOR_ROOT } from '../../../site3d/SiteAnchorField'
import { nk } from '../../../utils/queryKeys'

export const assumedWeather = (weather: WeatherChoice | undefined) => weather && weather.year_source !== 'saved' ? 1 : 0
export const assumedGridCode = (grid: GridCodeSetting | undefined) =>
  grid?.id && grid.source !== 'set' && !grid.missing ? 1 : 0

/** Observe the reads that Place already makes. The step list does not fetch them. */
export function usePlaceProgress(project: string | null) {
  const anchor = useQuery({
    queryKey: nk(project, SITE_ANCHOR_ROOT), queryFn: () => siteSceneApi.getAnchor(project!), enabled: false,
  })
  const weather = useQuery({
    queryKey: weatherKey(project), queryFn: () => profilesApi.weather(project!), enabled: false,
  })
  const grid = useQuery({
    queryKey: GRID_CODE_SETTING_KEY(project ?? ''), queryFn: () => campusApi.gridCodeSetting(project!), enabled: false,
  })
  const saved = anchor.isSuccess ? anchor.data?.anchor : undefined
  return {
    lookedAt: !!saved?.confirmed && (saved.source === 'manual' || saved.source === 'geocode'),
    assumed: (saved?.source === 'example' ? 1 : 0)
      + assumedWeather(weather.isSuccess ? weather.data : undefined)
      + assumedGridCode(grid.isSuccess ? grid.data : undefined),
  }
}
