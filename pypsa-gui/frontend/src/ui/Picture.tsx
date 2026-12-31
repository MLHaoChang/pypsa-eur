// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
import { useState } from 'react'
import type { PictureProps } from './contracts'

/** Every picture in `ui/pictures/`, by file name without its ending. */
const FILES = Object.fromEntries(
  Object.entries(import.meta.glob<string>('./pictures/*.{webp,svg}', { eager: true, query: '?url', import: 'default' }))
    .map(([path, url]) => [path.replace(/^.*\/|\.\w+$/g, ''), url]),
)

/** One of our own pictures, always 3 : 2. When it is missing its words stand there instead. */
export function Picture({ name, alt, badge, caption, fallback }: PictureProps) {
  const [broken, setBroken] = useState<string | null>(null)
  const url = FILES[name]
  return (
    <span className="block text-ui-small text-ink-600">
      <span className="relative block aspect-3/2 overflow-hidden bg-panel">
        {url && broken !== url
          ? <img alt={alt} className="size-full object-cover" onError={() => setBroken(url)} src={url} />
          : <span className="flex size-full items-center justify-center p-3 text-center">{fallback ?? alt}</span>}
        {badge && <span className="absolute top-2 right-2 rounded-ui border border-line bg-bg px-ui-tag-x py-ui-tag-y font-semibold text-text">{badge}</span>}
      </span>
      {caption && <span className="mt-1 block">{caption}</span>}
    </span>
  )
}
