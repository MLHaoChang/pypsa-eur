// Read-only audit of React Query cache keys and API request locations.
// Usage: node scripts/query-key-audit.mjs [srcRoot]
//       node scripts/query-key-audit.mjs --self-test
import { createRequire } from 'node:module'
import { mkdtempSync, mkdirSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { scan as scanApiBindings } from './api-bindings.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const ts = createRequire(join(here, '..', 'package.json'))('typescript')
const SKIP = ['.test.', '.spec.', '__fixtures__', 'test-utils', `${sep}test${sep}`, '.d.ts']
const QUERY_APIS = new Set(['useQuery', 'useQueries', 'useInfiniteQuery', 'prefetchQuery', 'fetchQuery'])
const HTTP_METHODS = new Set(['get', 'post', 'put', 'patch', 'delete', 'head', 'options'])
const FINDING_KINDS = [
  'url_multiple_key_roots', 'root_option_drift', 'rapid_or_unbounded_poll',
  'project_key_not_scoped', 'request_outside_react_query',
]

function walkFiles(dir, out = []) {
  for (const name of readdirSync(dir).sort()) {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) walkFiles(path, out)
    else if (/\.tsx?$/.test(name) && !SKIP.some(s => path.includes(s))) out.push(path)
  }
  return out
}

function unwrap(node) {
  while (node && (ts.isParenthesizedExpression(node) || ts.isAsExpression(node)
    || ts.isNonNullExpression(node) || ts.isSatisfiesExpression?.(node)
    || ts.isTypeAssertionExpression(node))) node = node.expression
  return node
}

function property(object, name) {
  object = unwrap(object)
  if (!object || !ts.isObjectLiteralExpression(object)) return null
  return object.properties.find(p => p.name && (p.name.getText().replaceAll(/["']/g, '') === name)) ?? null
}

function sourceValue(expr, checker, seen = new Set()) {
  expr = unwrap(expr)
  if (!expr) return { value: undefined, static: false }
  if (ts.isStringLiteral(expr) || ts.isNoSubstitutionTemplateLiteral(expr)) return { value: expr.text, static: true }
  if (ts.isNumericLiteral(expr)) return { value: Number(expr.text), static: true }
  if (expr.kind === ts.SyntaxKind.TrueKeyword || expr.kind === ts.SyntaxKind.FalseKeyword
    || expr.kind === ts.SyntaxKind.NullKeyword) return { value: expr.kind === ts.SyntaxKind.TrueKeyword ? true : expr.kind === ts.SyntaxKind.FalseKeyword ? false : null, static: true }
  if (ts.isArrayLiteralExpression(expr)) {
    const vals = expr.elements.map(e => sourceValue(e, checker, seen))
    return { value: vals.map(v => v.value), static: vals.every(v => v.static) }
  }
  if (ts.isIdentifier(expr)) {
    let sym = checker.getSymbolAtLocation(expr)
    if (sym && sym.flags & ts.SymbolFlags.Alias) sym = checker.getAliasedSymbol(sym)
    const decl = sym?.valueDeclaration ?? sym?.declarations?.[0]
    if (decl && !seen.has(decl) && ts.isVariableDeclaration(decl) && decl.initializer
      && (ts.getCombinedNodeFlags(decl) & ts.NodeFlags.Const)) {
      seen.add(decl)
      return sourceValue(decl.initializer, checker, seen)
    }
  }
  return { value: expr.getText(), static: false }
}

function expressionUrl(expr, viaClient = false) {
  expr = unwrap(expr)
  if (!expr) return null
  let raw = ''
  if (ts.isStringLiteral(expr) || ts.isNoSubstitutionTemplateLiteral(expr)) raw = expr.text
  else if (ts.isTemplateExpression(expr)) {
    raw = expr.head.text
    for (const span of expr.templateSpans) raw += '{}' + span.literal.text
  } else if (ts.isBinaryExpression(expr) && expr.operatorToken.kind === ts.SyntaxKind.PlusToken) {
    const left = expressionUrl(expr.left, false)
    const right = expressionUrl(expr.right, false) ?? (ts.isIdentifier(unwrap(expr.right)) ? '{}' : null)
    if (left === null || right === null) return null
    raw = left + right
  } else return null
  raw = raw.split('?')[0].split('#')[0]
  if (viaClient && !raw.startsWith('/api')) raw = '/api' + (raw.startsWith('/') ? raw : '/' + raw)
  return raw.replace(/\/{2,}/g, '/').replace(/\/+$/, '') || '/'
}

function requestCall(node) {
  if (!ts.isCallExpression(node)) return null
  const ex = node.expression
  if (ts.isIdentifier(ex) && ex.text === 'fetch' && node.arguments.length) return { urlArg: node.arguments[0], viaClient: false, method: 'GET' }
  if (ts.isPropertyAccessExpression(ex) && HTTP_METHODS.has(ex.name.text) && node.arguments.length) {
    return { urlArg: node.arguments[0], viaClient: true, method: ex.name.text.toUpperCase() }
  }
  return null
}

function scan(srcRoot) {
  srcRoot = resolve(srcRoot)
  const files = walkFiles(srcRoot)
  const api = scanApiBindings(srcRoot)
  const apiByFile = new Map()
  for (const binding of api.bindings) {
    const list = apiByFile.get(binding.file) ?? []
    list.push(binding)
    apiByFile.set(binding.file, list)
  }
  const program = ts.createProgram(files, {
    allowJs: false, jsx: ts.JsxEmit.Preserve, noEmit: true, skipLibCheck: true,
    target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext,
    moduleResolution: ts.ModuleResolutionKind.Bundler, lib: ['lib.es2022.d.ts', 'lib.dom.d.ts'],
  })
  const checker = program.getTypeChecker()
  const rel = sf => relative(srcRoot, sf.fileName).split(sep).join('/')
  const places = []
  const directRequests = []
  const unresolved = []
  const lineOf = (sf, n) => sf.getLineAndCharacterOfPosition(n.getStart(sf)).line + 1
  const addUnresolved = (sf, node, reason) => unresolved.push({ file: rel(sf), line: lineOf(sf, node), reason })

  function queryName(call) {
    const ex = call.expression
    const name = ts.isPropertyAccessExpression(ex) ? ex.name.text : ts.isIdentifier(ex) ? ex.text : ''
    return QUERY_APIS.has(name) ? name : null
  }
  function keyInfo(query, sf) {
    const opts = query.arguments[0]
    const keyProp = property(opts, 'queryKey')
    const expr = keyProp?.initializer
    if (!expr) return { root: null, scoped: false, expr: null }
    const e = unwrap(expr)
    if (ts.isCallExpression(e) && ts.isIdentifier(e.expression) && e.expression.text === 'nk') {
      const root = sourceValue(e.arguments[1], checker)
      return { root: root.static ? String(root.value) : null, scoped: true, expr }
    }
    const arr = ts.isArrayLiteralExpression(e) ? e : null
    const root = arr?.elements[0] ? sourceValue(arr.elements[0], checker) : { static: false }
    return { root: root.static ? String(root.value) : null, scoped: false, expr }
  }
  function requestUrlsWithin(query, sf) {
    const out = []
    const queryFn = property(query.arguments[0], 'queryFn')?.initializer
    if (!queryFn) return out
    const visitedFunctions = new Set()
    const functionValue = expr => {
      expr = unwrap(expr)
      if (expr && (ts.isArrowFunction(expr) || ts.isFunctionExpression(expr) || ts.isFunctionDeclaration(expr) || ts.isMethodDeclaration(expr))) return expr
      if (!expr || !(ts.isIdentifier(expr) || ts.isPropertyAccessExpression(expr))) return null
      const target = ts.isPropertyAccessExpression(expr) ? expr.name : expr
      let sym = checker.getSymbolAtLocation(target)
      if (sym && sym.flags & ts.SymbolFlags.Alias) sym = checker.getAliasedSymbol(sym)
      const decl = sym?.valueDeclaration ?? sym?.declarations?.[0]
      if (!decl) return null
      if (ts.isFunctionDeclaration(decl) || ts.isMethodDeclaration(decl)) return decl
      if (ts.isVariableDeclaration(decl) || ts.isPropertyAssignment(decl)) return functionValue(decl.initializer)
      return null
    }
    const walk = n => {
      if (ts.isCallExpression(n)) {
        const call = requestCall(n)
        if (call) {
          const url = expressionUrl(call.urlArg, call.viaClient)
          const candidateBindings = apiByFile.get(rel(n.getSourceFile())) ?? []
          const matches = url === null ? [] : candidateBindings.filter(b => b.url === url && b.method === call.method)
          if (matches.length) out.push(...matches.map(m => m.url))
          else addUnresolved(n.getSourceFile(), n, 'request URL not matched to a resolved API binding')
        } else {
          const fn = functionValue(n.expression)
          if (fn) walkFunction(fn)
        }
      }
      ts.forEachChild(n, walk)
    }
    const walkFunction = fn => {
      if (!fn?.body || visitedFunctions.has(fn)) return
      visitedFunctions.add(fn)
      walk(fn.body)
    }
    const expr = unwrap(queryFn)
    if (ts.isArrowFunction(expr) || ts.isFunctionExpression(expr)) walkFunction(expr)
    else {
      const fn = functionValue(expr)
      if (fn) walkFunction(fn)
      else if (ts.isCallExpression(expr)) walk(expr)
      else addUnresolved(sf, expr, 'queryFn implementation is not statically resolvable')
    }
    return [...new Set(out)].sort()
  }
  function intervalCanStop(expr) {
    expr = unwrap(expr)
    if (expr && (ts.isArrowFunction(expr) || ts.isFunctionExpression(expr))) {
      let falseReturn = false
      const visit = n => {
        if (ts.isReturnStatement(n) && n.expression?.kind === ts.SyntaxKind.FalseKeyword) falseReturn = true
        ts.forEachChild(n, visit)
      }
      visit(expr.body)
      return falseReturn
    }
    return false
  }
  function optionValue(query, name) {
    const init = property(query.arguments[0], name)?.initializer
    if (!init) return { value: '(unspecified)', expr: null }
    const v = sourceValue(init, checker)
    return { value: v.static ? JSON.stringify(v.value) : init.getText(), expr: init }
  }

  for (const sf of program.getSourceFiles()) {
    if (sf.isDeclarationFile || !files.includes(sf.fileName)) continue
    const visit = node => {
      if (ts.isCallExpression(node) && queryName(node)) {
        const key = keyInfo(node, sf)
        const urls = requestUrlsWithin(node, sf)
        const stale = optionValue(node, 'staleTime')
        const interval = optionValue(node, 'refetchInterval')
        const enabled = optionValue(node, 'enabled')
        const place = {
          file: rel(sf), line: lineOf(sf, node), api: queryName(node), keyRoot: key.root,
          keyThroughNk: key.scoped, urls, staleTime: stale.value,
          refetchInterval: interval.value, enabled: enabled.value,
        }
        places.push({ ...place, _query: node, _keyExpr: key.expr, _intervalExpr: interval.expr, _enabledExpr: enabled.expr })
        if (!key.root) addUnresolved(sf, key.expr ?? node, 'query key root is not statically resolvable')
        if (!urls.length) addUnresolved(sf, node, 'query request URL is not statically resolved')
        if (interval.expr) {
          const iv = sourceValue(interval.expr, checker)
          const low = iv.static && typeof iv.value === 'number' && iv.value < 2000
          const stopped = enabled.expr || intervalCanStop(interval.expr)
          const disabled = iv.static && iv.value === false
          if (!disabled && (low || !stopped)) places[places.length - 1]._pollFinding = true
        }
        for (const url of urls) {
          if (/\/projects?\/\{\}/.test(url) && !key.scoped) places[places.length - 1]._projectFinding = true
        }
      }
      const req = requestCall(node)
      if (req) directRequests.push({ sf, node, url: expressionUrl(req.urlArg, req.viaClient) })
      ts.forEachChild(node, visit)
    }
    visit(sf)
  }

  const findings = []
  const addFinding = (kind, groupedPlaces, reason) => {
    if (groupedPlaces.length) findings.push({ kind, reason, places: groupedPlaces.map(({ _query, _keyExpr, _intervalExpr, _enabledExpr, ...p }) => p) })
  }
  const urlGroups = new Map()
  const rootGroups = new Map()
  for (const p of places) {
    for (const url of p.urls) {
      const arr = urlGroups.get(url) ?? []
      arr.push(p); urlGroups.set(url, arr)
    }
    if (p.keyRoot !== null) {
      const arr = rootGroups.get(p.keyRoot) ?? []
      arr.push(p); rootGroups.set(p.keyRoot, arr)
    }
  }
  for (const [url, group] of [...urlGroups].sort(([a], [b]) => a.localeCompare(b))) {
    if (new Set(group.map(p => p.keyRoot)).size > 1) addFinding('url_multiple_key_roots', group, `URL pattern ${url} uses multiple query key roots`)
  }
  for (const [root, group] of [...rootGroups].sort(([a], [b]) => a.localeCompare(b))) {
    if (new Set(group.map(p => `${p.staleTime}\0${p.refetchInterval}`)).size > 1) addFinding('root_option_drift', group, `key root ${root} has differing staleTime or refetchInterval values`)
  }
  addFinding('rapid_or_unbounded_poll', places.filter(p => p._pollFinding), 'refetchInterval is below 2000 ms or has no explicit stop condition')
  addFinding('project_key_not_scoped', places.filter(p => p._projectFinding), 'project-specific URL uses a key not produced by nk')

  const queryRanges = places.map(p => ({ sf: p._query.getSourceFile(), start: p._query.getStart(), end: p._query.end }))
  for (const request of directRequests) {
    if (!request.url || !request.url.startsWith('/api')) continue
    const sf = request.sf
    const insideQuery = queryRanges.some(r => r.sf === sf && request.node.getStart() >= r.start && request.node.end <= r.end)
    if (insideQuery) continue
    let componentOrEffect = false
    for (let n = request.node.parent; n; n = n.parent) {
      if (ts.isCallExpression(n) && ts.isIdentifier(n.expression) && n.expression.text === 'useEffect') {
        if (n.arguments.length < 2) componentOrEffect = true
        break
      }
      if (ts.isFunctionLike(n)) {
        const parentCall = n.parent
        if (ts.isCallExpression(parentCall) && ts.isIdentifier(parentCall.expression) && parentCall.expression.text === 'useEffect') {
          if (parentCall.arguments.length < 2) componentOrEffect = true
          break
        }
        const nm = n.name?.getText()
        if (nm && /^[A-Z]/.test(nm)) componentOrEffect = true
        break
      }
    }
    if (componentOrEffect) {
      const place = { file: rel(sf), line: lineOf(sf, request.node), api: 'direct request', keyRoot: null, keyThroughNk: false,
        urls: [request.url], staleTime: '(not applicable)', refetchInterval: '(not applicable)', enabled: '(not applicable)' }
      addFinding('request_outside_react_query', [place], 'API request is issued in a component or an effect without a complete dependency list')
    }
  }

  for (const problem of api.problems) unresolved.push({ file: problem.file, line: null, reason: `API binding unresolved: ${problem.reason}` })
  for (const finding of findings) finding.places.sort((a, b) => a.file.localeCompare(b.file) || a.line - b.line)
  findings.sort((a, b) => a.kind.localeCompare(b.kind) || a.places[0].file.localeCompare(b.places[0].file))
  const cleanPlaces = places.map(({ _query, _keyExpr, _intervalExpr, _enabledExpr, _pollFinding, _projectFinding, ...p }) => p)
    .sort((a, b) => a.file.localeCompare(b.file) || a.line - b.line)
  return {
    counts: { queryPlaces: cleanPlaces.length, resolvedUrlPlaces: cleanPlaces.filter(p => p.urls.length).length,
      unresolvedPlaces: unresolved.length, findings: Object.fromEntries(FINDING_KINDS.map(k => [k, findings.filter(f => f.kind === k).length])) },
    queries: cleanPlaces, findings, not_resolved: unresolved.sort((a, b) => a.file.localeCompare(b.file) || (a.line ?? 0) - (b.line ?? 0) || a.reason.localeCompare(b.reason)),
  }
}

// Exactly one invented example of each acceptance finding. The same scanner
// and API binding traversal runs against this temporary source tree.
const SELF_TEST_SOURCE = `
declare function useQuery(options: any): any
declare function useEffect(callback: () => void, deps?: unknown[]): void
declare const projectId: string
const sharedA = useQuery({ queryKey: ['alpha'], queryFn: () => fetch('/api/shared') })
const sharedB = useQuery({ queryKey: ['beta'], queryFn: () => fetch('/api/shared') })
const staleA = useQuery({ queryKey: ['drift'], staleTime: 100, queryFn: () => fetch('/api/stale-a') })
const staleB = useQuery({ queryKey: ['drift'], staleTime: 200, queryFn: () => fetch('/api/stale-b') })
const rapid = useQuery({ queryKey: ['rapid'], refetchInterval: 1000, enabled: true, queryFn: () => fetch('/api/rapid') })
const unscoped = useQuery({ queryKey: ['manual-project'], queryFn: () => fetch(\`/api/projects/\${projectId}/summary\`) })
function DirectRequest() {
  useEffect(() => { void fetch('/api/direct') })
  return null
}
`
const EXPECTED_SELF_TEST_FINDINGS = [...FINDING_KINDS].sort()

function selfTest() {
  const root = mkdtempSync(join(tmpdir(), 'query-key-audit-'))
  try {
    const src = join(root, 'src')
    mkdirSync(src, { recursive: true })
    writeFileSync(join(src, 'fixture.tsx'), SELF_TEST_SOURCE)
    const result = scan(src)
    const actual = result.findings.map(f => f.kind).sort()
    if (JSON.stringify(actual) !== JSON.stringify(EXPECTED_SELF_TEST_FINDINGS)) {
      throw new Error(`self-test expected exactly ${EXPECTED_SELF_TEST_FINDINGS.join(', ')}; got ${actual.join(', ') || '(none)'}; unresolved=${JSON.stringify(result.not_resolved)}; queries=${JSON.stringify(result.queries)}`)
    }
    const totalPlaces = result.findings.reduce((n, f) => n + f.places.length, 0)
    if (totalPlaces !== 7) throw new Error(`self-test expected 7 finding places, got ${totalPlaces}`)
    process.stdout.write('self-test passed: exactly five finding kinds across seven expected places\n')
  } finally { rmSync(root, { recursive: true, force: true }) }
}

function print(result) {
  process.stdout.write(JSON.stringify(result) + '\n')
  process.stdout.write('\nFinding kind                  Groups  Places\n')
  for (const kind of FINDING_KINDS) {
    const groups = result.findings.filter(f => f.kind === kind)
    process.stdout.write(`${kind.padEnd(30)} ${String(groups.length).padStart(6)}  ${String(groups.reduce((n, g) => n + g.places.length, 0)).padStart(6)}\n`)
  }
  process.stdout.write(`not_resolved                   ${String(result.not_resolved.length).padStart(6)}\n`)
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  if (process.argv[2] === '--self-test') selfTest()
  else print(scan(process.argv[2] ?? join(here, '..', 'src')))
}
