// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
export const placeFields = {
  lat: { label: 'Latitude', unit: '°', id: 'place-latitude' },
  lng: { label: 'Longitude', unit: '°', id: 'place-longitude' },
  gridCode: { id: 'place-grid-code', label: 'Grid code' },
  weatherSource: { id: 'place-weather-source', label: 'Weather source' },
  weatherYear: { id: 'place-weather-year', label: 'Weather year' },
} as const
