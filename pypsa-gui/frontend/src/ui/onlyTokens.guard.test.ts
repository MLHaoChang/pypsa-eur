// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
// SPDX-License-Identifier: MIT
// The new folders hold no colour, no pixel size and no font of their own: every
// one is a token in index.css, so that Guided, Expert, light and dark come from
// one place. They also never reach back into the old pages.
import { readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'
import { sources } from '../test-utils/sources'

const SRC = join(__dirname, '..')
/** Add each rebuilt page folder here. */
const FOLDERS = ['ui', 'frame', 'texts', 'views']

const RULES: [string, RegExp][] = [
  ['a colour', /#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\w-])|\b(?:rgba?|hsla?|oklch|color-mix)\(/i],
  ['a colour of Tailwind', /\b(?:text|bg|border|outline|ring|fill|stroke)-(?:white|black|(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d+)\b/],
  ['a named colour', /\b(?:fill|stroke|color|background(?:Color)?|borderColor|stopColor|stop-color)(?:=|:\s*)["'](?!none|currentColor|transparent|inherit|var\(|url\()[a-z]+/i],
  ['a number as a size', /\b(?:width|height|(?:min|max)(?:Width|Height)|padding\w*|margin\w*|gap|top|left|right|bottom|borderRadius|lineHeight):\s*-?[1-9]/],
  ['a size in px, rem or em', /\d(?:px|rem|em)\b/],
  ['a text size that is no token', /\btext-(?:xs|sm|base|lg|\d?xl|micro|small|body|lead|h[123])(?![\w-])|\bfontSize\b/],
  ['a font', /\bfontFamily\b|font-family|\bfont-(?:mono|serif)\b/],
  ['a shadow', /\bshadow-\w+/],
  ['an import from the old pages', /from '[^']*\/(?:pages|layout)\//],
]

const files = FOLDERS.flatMap(f => sources(join(SRC, f), /\.(tsx?|css)$/))

function faults(text: string): string[] {
  const code = text.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(?<!:)\/\/.*$/gm, '')
  return RULES.filter(([, rule]) => rule.test(code)).map(([name]) => name)
}

describe('the new folders use tokens only', () => {
  it.each([
    ["a = '#d0021b'", 'a colour'],
    ['className="text-red-600"', 'a colour of Tailwind'],
    ['<path fill="red" />', 'a named colour'],
    ['style={{ padding: 8 }}', 'a number as a size'],
    ['className="w-[12px]"', 'a size in px, rem or em'],
    ['className="text-sm"', 'a text size that is no token'],
    ["style={{ fontFamily: 'Arial' }}", 'a font'],
    ["import X from '../pages/X'", 'an import from the old pages'],
  ])('finds %s', (code, name) => expect(faults(code)).toEqual([name]))

  it('lets tokens and comments pass', () => {
    expect(faults('className="text-ui-h1 bg-chosen-tint min-h-ui-control" // 44px, #fff')).toEqual([])
  })

  it('no file breaks a rule', () => {
    expect(files.length).toBeGreaterThan(0)
    expect(files.flatMap(f => faults(readFileSync(f, 'utf8')).map(x => `${relative(SRC, f)}: ${x}`))).toEqual([])
  })

  it('only the main button and the logo are red', () => {
    const red = files.filter(f => /\b(?:bg|text|border)-accent\b/.test(readFileSync(f, 'utf8')))
    expect(red.map(f => relative(SRC, f))).toEqual(['ui/Button.tsx', 'ui/LogoMark.tsx'])
  })
})
