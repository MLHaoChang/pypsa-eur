// Usage: node scripts/unnamed-fields.mjs [srcRoot]
// A review list, not a gate. Only a render can establish a computed name.
import { relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

const root = resolve(process.argv[2] ?? fileURLToPath(new URL('../src', import.meta.url)))
const options = {
  jsx: ts.JsxEmit.Preserve, allowJs: true, noEmit: true, noLib: true, types: [],
  module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.Bundler,
  paths: { '@/*': [resolve(root, '*')] },
}
const program = ts.createProgram([resolve(root, 'main.tsx')], options, ts.createCompilerHost(options, true))

function attr(node, key) {
  const value = node.attributes.properties.find(p => ts.isJsxAttribute(p) && p.name.text === key)?.initializer
  if (!value) return ''
  if (ts.isStringLiteral(value)) return value.text.trim()
  if (!value.expression || ['null', 'undefined', 'false'].includes(value.expression.getText())) return ''
  return ts.isStringLiteral(value.expression) ? value.expression.text.trim() : value.expression.getText()
}

const byPath = new Map()
for (const source of program.getSourceFiles()) {
  const path = relative(root, source.fileName).split(sep).join('/')
  if (source.isDeclarationFile || path.startsWith('../') || path.includes('node_modules/')) continue
  const labels = new Set()
  const fields = []
  function visit(node) {
    if (ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) {
      const tag = node.tagName.getText(source)
      if (tag === 'label' && attr(node, 'htmlFor')) labels.add(attr(node, 'htmlFor'))
      if (['input', 'select', 'textarea'].includes(tag) && attr(node, 'type') !== 'hidden') fields.push(node)
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  for (const field of fields) {
    let manual = field.attributes.properties.some(ts.isJsxSpreadAttribute)
    let named = labels.has(attr(field, 'id')) ||
      ['aria-label', 'aria-labelledby', 'title'].some(key => !/^[-–—−]*$/.test(attr(field, key)))
    for (let parent = field.parent; parent; parent = parent.parent) {
      if (!ts.isJsxElement(parent)) continue
      const tag = parent.openingElement.tagName.getText(source)
      if (tag === 'label') named = true
      if (/^[A-Z].*(Label|Field)|^(Label|Field)/.test(tag)) manual = true
    }
    if (named && !manual) continue
    const { line } = source.getLineAndCharacterOfPosition(field.getStart(source))
    if (!byPath.has(path)) byPath.set(path, [])
    byPath.get(path).push(path + ':' + (line + 1) + ' ' + field.tagName.getText(source) +
      (manual ? ' (check by hand)' : ''))
  }
}
for (const path of [...byPath.keys()].sort()) {
  for (const row of byPath.get(path)) console.log(row)
}
