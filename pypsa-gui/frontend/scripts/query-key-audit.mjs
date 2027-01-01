// Read-only audit of React Query cache keys and API request locations.
// Usage: node scripts/query-key-audit.mjs [srcRoot]
//       node scripts/query-key-audit.mjs --self-test
import { createRequire } from 'node:module'
import { mkdtempSync, mkdirSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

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
  if (ts.isIdentifier(expr) || ts.isPropertyAccessExpression(expr)) {
    const target = ts.isPropertyAccessExpression(expr) ? expr.name : expr
    let sym = checker.getSymbolAtLocation(target)
    if (sym && sym.flags & ts.SymbolFlags.Alias) sym = checker.getAliasedSymbol(sym)
    const decl = sym?.valueDeclaration ?? sym?.declarations?.[0]
    if (decl && !seen.has(decl) && ts.isVariableDeclaration(decl) && decl.initializer
      && (ts.getCombinedNodeFlags(decl) & ts.NodeFlags.Const)) {
      seen.add(decl)
      return sourceValue(decl.initializer, checker, seen)
    }
    if (decl && !seen.has(decl) && ts.isPropertyAssignment(decl)) {
      seen.add(decl)
      return sourceValue(decl.initializer, checker, seen)
    }
  }
  return { value: expr.getText(), static: false }
}

function scan(srcRoot) {
  srcRoot = resolve(srcRoot)
  const files = walkFiles(srcRoot)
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
  const apiBindingsByCall = new Map()
  const lineOf = (sf, n) => sf.getLineAndCharacterOfPosition(n.getStart(sf)).line + 1
  const addUnresolved = (sf, node, reason) => unresolved.push({ file: rel(sf), line: lineOf(sf, node), reason })

  function declarationOf(node) {
    let symbol = checker.getSymbolAtLocation(node)
    if (symbol && symbol.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol)
    return symbol?.valueDeclaration ?? symbol?.declarations?.[0] ?? null
  }
  function isGlobal(node) {
    const decl = declarationOf(node)
    return !decl || decl.getSourceFile().isDeclarationFile
  }
  function packageDeclaration(decl, packageName) {
    if (!decl) return false
    const path = resolve(decl.getSourceFile().fileName).split(sep).join('/')
    return path.includes(`/node_modules/${packageName}/`) || path.includes(`/node_modules/.pnpm/${packageName.replace('/', '+')}@`)
  }
  function isReactQueryDeclaration(decl) {
    return packageDeclaration(decl, '@tanstack/react-query') || packageDeclaration(decl, '@tanstack/query-core')
  }
  function isReactDeclaration(decl) {
    if (packageDeclaration(decl, 'react')) return true
    if (!decl) return false
    const path = resolve(decl.getSourceFile().fileName).split(sep).join('/')
    return path.includes('/node_modules/@types/react/') || path.includes('/node_modules/.pnpm/@types+react@')
  }
  function isReactHookCall(call, hookName) {
    const ex = call.expression
    const target = ts.isPropertyAccessExpression(ex) ? ex.name : ts.isIdentifier(ex) ? ex : null
    const decl = target && declarationOf(target)
    const canonicalName = decl?.name && ts.isIdentifier(decl.name) ? decl.name.text : ''
    return canonicalName === hookName && isReactDeclaration(decl)
  }
  function staticallyUndefined(expr, seen = new Set()) {
    expr = unwrap(expr)
    if (!expr) return false
    if (ts.isIdentifier(expr) && expr.text === 'undefined') {
      const decl = declarationOf(expr)
      return !decl || decl.getSourceFile().isDeclarationFile
    }
    if (ts.isVoidExpression(expr)) {
      const value = sourceValue(expr.expression, checker)
      return value.static && value.value === 0
    }
    if (ts.isIdentifier(expr)) {
      const decl = declarationOf(expr)
      if (!decl || seen.has(decl) || !ts.isVariableDeclaration(decl) || !decl.initializer
        || !(ts.getCombinedNodeFlags(decl) & ts.NodeFlags.Const)) return false
      seen.add(decl)
      return staticallyUndefined(decl.initializer, seen)
    }
    return false
  }
  function noEffectDependencyList(call) {
    return call.arguments.length < 2 || staticallyUndefined(call.arguments[1])
  }
  function isClient(node) {
    const decl = declarationOf(node)
    return !!decl && resolve(decl.getSourceFile().fileName) === resolve(join(srcRoot, 'api', 'client.ts'))
      && ts.isVariableDeclaration(decl) && decl.name.getText() === 'client'
  }
  function requestCall(node) {
    if (!ts.isCallExpression(node)) return null
    const ex = node.expression
    if (ts.isIdentifier(ex) && ex.text === 'fetch' && isGlobal(ex) && node.arguments.length) {
      return { urlArg: node.arguments[0], viaClient: false, method: 'GET' }
    }
    if (ts.isPropertyAccessExpression(ex) && HTTP_METHODS.has(ex.name.text) && isClient(ex.expression) && node.arguments.length) {
      return { urlArg: node.arguments[0], viaClient: true, method: ex.name.text.toUpperCase() }
    }
    return null
  }
  function functionValue(expr, seen = new Set()) {
    expr = unwrap(expr)
    if (expr && (ts.isArrowFunction(expr) || ts.isFunctionExpression(expr) || ts.isFunctionDeclaration(expr) || ts.isMethodDeclaration(expr))) return expr
    if (!expr || !(ts.isIdentifier(expr) || ts.isPropertyAccessExpression(expr))) return null
    const target = ts.isPropertyAccessExpression(expr) ? expr.name : expr
    const decl = declarationOf(target)
    if (!decl || seen.has(decl)) return null
    seen.add(decl)
    if (ts.isFunctionDeclaration(decl) || ts.isMethodDeclaration(decl)) return decl
    if ((ts.isVariableDeclaration(decl) || ts.isPropertyAssignment(decl)) && decl.initializer) return functionValue(decl.initializer, seen)
    return null
  }
  function returnedExpression(fn) {
    if (!fn.body) return null
    if (!ts.isBlock(fn.body)) return fn.body
    const rets = []
    const visit = n => {
      if (ts.isReturnStatement(n)) rets.push(n)
      else if (!ts.isFunctionLike(n)) ts.forEachChild(n, visit)
    }
    ts.forEachChild(fn.body, visit)
    return rets.length === 1 ? rets[0].expression ?? null : null
  }
  function bindingUrls(expr, viaClient, depth = 0, seen = new Set()) {
    expr = unwrap(expr)
    if (!expr || depth > 8) return null
    if (ts.isStringLiteral(expr) || ts.isNoSubstitutionTemplateLiteral(expr)) return [expr.text]
    if (ts.isTemplateExpression(expr)) {
      let values = [expr.head.text]
      for (const span of expr.templateSpans) {
        const parts = bindingUrls(span.expression, false, depth + 1, seen)
        if (!parts) return null
        values = values.flatMap(a => parts.map(b => a + b)).map(value => value + span.literal.text)
      }
      return values
    }
    if (ts.isBinaryExpression(expr) && expr.operatorToken.kind === ts.SyntaxKind.PlusToken) {
      const left = bindingUrls(expr.left, false, depth + 1, seen)
      const right = bindingUrls(expr.right, false, depth + 1, seen)
      return left && right ? left.flatMap(a => right.map(b => a + b)) : null
    }
    if (ts.isConditionalExpression(expr)) {
      const yes = bindingUrls(expr.whenTrue, false, depth + 1, seen)
      const no = bindingUrls(expr.whenFalse, false, depth + 1, seen)
      return yes && no ? [...yes, ...no] : null
    }
    if (ts.isIdentifier(expr) || ts.isPropertyAccessExpression(expr)) {
      const target = ts.isPropertyAccessExpression(expr) ? expr.name : expr
      const decl = declarationOf(target)
      if (decl && !seen.has(decl) && ts.isVariableDeclaration(decl) && decl.initializer
        && (ts.getCombinedNodeFlags(decl) & ts.NodeFlags.Const)) {
        seen.add(decl)
        return bindingUrls(decl.initializer, false, depth + 1, seen)
      }
      return ['{}']
    }
    if (ts.isCallExpression(expr)) {
      const callee = ts.isIdentifier(expr.expression) ? expr.expression.text
        : ts.isPropertyAccessExpression(expr.expression) ? expr.expression.name.text : ''
      if (['encodeURIComponent', 'encodeURI', 'String', 'Number'].includes(callee)) return ['{}']
      const fn = functionValue(expr.expression)
      const returned = fn && returnedExpression(fn)
      return returned ? bindingUrls(returned, false, depth + 1, seen) : null
    }
    return null
  }
  function normalizedBinding(url, viaClient) {
    url = url.split('?')[0].split('#')[0]
    if (viaClient && !url.startsWith('/api')) url = '/api' + (url.startsWith('/') ? url : '/' + url)
    if (url !== '/api' && !url.startsWith('/api/')) return null
    return url.replace(/\/{2,}/g, '/').replace(/\/+$/, '') || '/'
  }
  for (const sf of program.getSourceFiles()) {
    if (sf.isDeclarationFile || !files.includes(sf.fileName)) continue
    const visit = node => {
      const request = requestCall(node)
      if (request) {
        const rawUrls = bindingUrls(request.urlArg, request.viaClient)
        if (!rawUrls) addUnresolved(sf, node, 'API request URL cannot be statically resolved')
        else {
          const urls = [...new Set(rawUrls.map(url => normalizedBinding(url, request.viaClient)).filter(Boolean))]
          if (!urls.length) addUnresolved(sf, node, 'request URL is not an /api/ endpoint')
          else apiBindingsByCall.set(node, urls.map(url => ({ file: rel(sf), line: lineOf(sf, node), method: request.method, url })))
        }
      }
      ts.forEachChild(node, visit)
    }
    visit(sf)
  }

  function queryName(call) {
    const ex = call.expression
    const target = ts.isPropertyAccessExpression(ex) ? ex.name : ts.isIdentifier(ex) ? ex : null
    if (!target) return null
    const decl = declarationOf(target)
    const name = decl?.name && ts.isIdentifier(decl.name) ? decl.name.text : ''
    if (!QUERY_APIS.has(name)) return null
    return isReactQueryDeclaration(decl) ? name : null
  }
  function queryEntries(call, name) {
    if (name !== 'useQueries') return [{ options: call.arguments[0], node: call }]
    let queries = unwrap(property(call.arguments[0], 'queries')?.initializer)
    if (ts.isIdentifier(queries)) {
      const decl = declarationOf(queries)
      if (decl && ts.isVariableDeclaration(decl)) queries = unwrap(decl.initializer)
    }
    if (queries && ts.isArrayLiteralExpression(queries)) return queries.elements.map(node => ({ options: node, node }))
    if (queries && ts.isCallExpression(queries) && ts.isPropertyAccessExpression(queries.expression)
      && queries.expression.name.text === 'map') {
      const mapper = unwrap(queries.arguments[0])
      const template = mapper && (ts.isArrowFunction(mapper) || ts.isFunctionExpression(mapper))
        ? unwrap(returnedExpression(mapper)) : null
      if (template && ts.isObjectLiteralExpression(template)) {
        return [{ options: template, node: template, cardinality: 'unknown', unresolved: 'mapped query collection cardinality is not statically known' }]
      }
    }
    return [{ options: null, node: call, unresolved: 'useQueries query list is not statically resolvable' }]
  }
  function keyInfo(opts) {
    const keyProp = property(opts, 'queryKey')
    const expr = keyProp?.initializer
    if (!expr) return { root: null, scoped: false, expr: null }
    let e = unwrap(expr)
    const aliases = new Set()
    while (ts.isIdentifier(e)) {
      const decl = declarationOf(e)
      if (!decl || aliases.has(decl) || !ts.isVariableDeclaration(decl) || !decl.initializer
        || !(ts.getCombinedNodeFlags(decl) & ts.NodeFlags.Const)) break
      aliases.add(decl)
      e = unwrap(decl.initializer)
    }
    if (ts.isCallExpression(e) && (ts.isIdentifier(e.expression) || ts.isPropertyAccessExpression(e.expression))) {
      const calleeDecl = declarationOf(ts.isPropertyAccessExpression(e.expression) ? e.expression.name : e.expression)
      const isNk = calleeDecl && resolve(calleeDecl.getSourceFile().fileName) === resolve(join(srcRoot, 'utils', 'queryKeys.ts'))
        && ((ts.isFunctionDeclaration(calleeDecl) && calleeDecl.name?.text === 'nk')
          || (ts.isVariableDeclaration(calleeDecl) && calleeDecl.name.getText() === 'nk'))
      if (isNk) {
      const root = sourceValue(e.arguments[1], checker)
      return { root: root.static ? String(root.value) : null, scoped: true, expr }
      }
    }
    const arr = ts.isArrayLiteralExpression(e) ? e : null
    const root = arr?.elements[0] ? sourceValue(arr.elements[0], checker) : { static: false }
    return { root: root.static ? String(root.value) : null, scoped: false, expr }
  }
  function requestUrlsWithin(opts, sf) {
    const out = []
    const queryFn = property(opts, 'queryFn')?.initializer
    if (!queryFn) return out
    const visitedFunctions = new Set()
    const walk = n => {
      if (ts.isCallExpression(n)) {
        const bindings = apiBindingsByCall.get(n)
        if (bindings) {
          out.push(...bindings.map(b => b.url))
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
  function intervalResultLeaves(expr) {
    expr = unwrap(expr)
    if (!expr) return []
    if (!(ts.isArrowFunction(expr) || ts.isFunctionExpression(expr))) expr = functionValue(expr)
    if (!expr || !(ts.isArrowFunction(expr) || ts.isFunctionExpression(expr) || ts.isFunctionDeclaration(expr) || ts.isMethodDeclaration(expr))) return []
    const returns = []
    if (!ts.isBlock(expr.body)) returns.push(expr.body)
    else {
      const visit = node => {
        if (ts.isReturnStatement(node)) { if (node.expression) returns.push(node.expression); return }
        if (node !== expr.body && ts.isFunctionLike(node)) return
        ts.forEachChild(node, visit)
      }
      visit(expr.body)
    }
    const leaves = []
    const split = node => {
      node = unwrap(node)
      if (node && ts.isConditionalExpression(node)) { split(node.whenTrue); split(node.whenFalse) }
      else if (node) leaves.push(node)
    }
    returns.forEach(split)
    return leaves
  }
  function intervalCanStop(expr) {
    return intervalResultLeaves(expr).some(leaf => {
      const value = sourceValue(leaf, checker)
      return value.static && value.value === false
    })
  }
  function intervalHasFastResult(expr) {
    return intervalResultLeaves(expr).some(leaf => {
      const value = sourceValue(leaf, checker)
      return value.static && typeof value.value === 'number' && value.value < 2000
    })
  }
  function intervalHasUnknownResult(expr) {
    const unwrapped = unwrap(expr)
    const fn = unwrapped && (ts.isArrowFunction(unwrapped) || ts.isFunctionExpression(unwrapped)) ? unwrapped : functionValue(unwrapped)
    if (!fn) return false
    const leaves = intervalResultLeaves(fn)
    return !leaves.length || leaves.some(leaf => !sourceValue(leaf, checker).static)
  }
  function optionValue(opts, name) {
    const init = property(opts, name)?.initializer
    if (!init) return { value: '(unspecified)', expr: null }
    const v = sourceValue(init, checker)
    return { value: v.static ? JSON.stringify(v.value) : init.getText(), expr: init }
  }

  for (const sf of program.getSourceFiles()) {
    if (sf.isDeclarationFile || !files.includes(sf.fileName)) continue
    const visit = node => {
      if (ts.isCallExpression(node) && queryName(node)) {
        for (const entry of queryEntries(node, queryName(node))) {
          const key = keyInfo(entry.options)
          const urls = entry.options ? requestUrlsWithin(entry.options, sf) : []
          const stale = optionValue(entry.options, 'staleTime')
          const interval = optionValue(entry.options, 'refetchInterval')
          const enabled = optionValue(entry.options, 'enabled')
          const place = {
            file: rel(sf), line: lineOf(sf, entry.node), api: queryName(node), keyRoot: key.root,
            keyThroughNk: key.scoped, urls, staleTime: stale.value,
            refetchInterval: interval.value, enabled: enabled.value,
          }
          if (entry.cardinality) place.collectionCardinality = entry.cardinality
          places.push({ ...place, _query: node, _rangeNode: entry.node, _keyExpr: key.expr, _intervalExpr: interval.expr, _enabledExpr: enabled.expr })
          if (entry.unresolved) addUnresolved(sf, entry.node, entry.unresolved)
          if (!key.root) addUnresolved(sf, key.expr ?? entry.node, 'query key root is not statically resolvable')
          if (!urls.length) addUnresolved(sf, entry.node, 'query request URL is not statically resolved')
          if (interval.expr) {
            const iv = sourceValue(interval.expr, checker)
            const low = (iv.static && typeof iv.value === 'number' && iv.value < 2000) || intervalHasFastResult(interval.expr)
            const enabledValue = enabled.expr ? sourceValue(enabled.expr, checker) : { static: false }
            const enabledCanStop = !!enabled.expr && !(enabledValue.static && enabledValue.value === true)
            const stopped = enabledCanStop || intervalCanStop(interval.expr)
            const disabled = iv.static && iv.value === false
            if (!disabled && (low || !stopped)) places[places.length - 1]._pollFinding = true
            if (intervalHasUnknownResult(interval.expr)) addUnresolved(sf, interval.expr, 'refetchInterval callback result is not statically resolved')
          }
          for (const url of urls) {
            if (/\/projects?\/\{\}/.test(url) && !key.scoped) places[places.length - 1]._projectFinding = true
          }
        }
      }
      const reqBindings = apiBindingsByCall.get(node)
      if (reqBindings) directRequests.push(...reqBindings.map(binding => ({ sf, node, url: binding.url })))
      ts.forEachChild(node, visit)
    }
    visit(sf)
  }

  const findings = []
  const addFinding = (kind, groupedPlaces, reason) => {
    if (groupedPlaces.length) findings.push({ kind, reason, places: groupedPlaces.map(({ _query, _rangeNode, _keyExpr, _intervalExpr, _enabledExpr, _pollFinding, _projectFinding, ...p }) => p) })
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
    const known = group.filter(p => p.keyRoot !== null)
    if (new Set(known.map(p => p.keyRoot)).size > 1) addFinding('url_multiple_key_roots', known, `URL pattern ${url} uses multiple query key roots`)
  }
  for (const [root, group] of [...rootGroups].sort(([a], [b]) => a.localeCompare(b))) {
    if (new Set(group.map(p => `${p.staleTime}\0${p.refetchInterval}`)).size > 1) addFinding('root_option_drift', group, `key root ${root} has differing staleTime or refetchInterval values`)
  }
  addFinding('rapid_or_unbounded_poll', places.filter(p => p._pollFinding), 'refetchInterval is below 2000 ms or has no explicit stop condition')
  addFinding('project_key_not_scoped', places.filter(p => p._projectFinding), 'project-specific URL uses a key not produced by nk')

  const queryRanges = places.map(p => ({ sf: p._rangeNode.getSourceFile(), start: p._rangeNode.getStart(), end: p._rangeNode.end }))
  const outsidePlaces = []
  const directRequestNodes = new Map(directRequests.map(r => [r.node, r]))
  const effectRequestNodes = new Set()
  function functionName(fn) {
    if (fn.name && ts.isIdentifier(fn.name)) return fn.name.text
    const parent = fn.parent
    if (ts.isVariableDeclaration(parent) && ts.isIdentifier(parent.name)) return parent.name.text
    if (ts.isPropertyAssignment(parent) && parent.name && ts.isIdentifier(parent.name)) return parent.name.text
    return ''
  }
  function visitEffect(fn, visited = new Set()) {
    if (!fn?.body || visited.has(fn)) return
    visited.add(fn)
    const walk = node => {
      if (node !== fn && ts.isFunctionLike(node)) return
      if (ts.isCallExpression(node)) {
        if (apiBindingsByCall.has(node)) effectRequestNodes.add(node)
        else {
          const target = functionValue(node.expression)
          if (target && files.includes(target.getSourceFile().fileName)) visitEffect(target, visited)
        }
      }
      ts.forEachChild(node, walk)
    }
    walk(fn.body)
  }
  for (const sf of program.getSourceFiles()) {
    if (sf.isDeclarationFile || !files.includes(sf.fileName)) continue
    const visit = node => {
      if (ts.isCallExpression(node) && isReactHookCall(node, 'useEffect') && noEffectDependencyList(node)) {
        const effect = functionValue(node.arguments[0])
        if (effect) visitEffect(effect)
      }
      ts.forEachChild(node, visit)
    }
    visit(sf)
  }
  for (const request of directRequests) {
    if (!request.url || !request.url.startsWith('/api')) continue
    const sf = request.sf
    const insideQuery = queryRanges.some(r => r.sf === sf && request.node.getStart() >= r.start && request.node.end <= r.end)
    if (insideQuery) continue
    let owner = null
    for (let n = request.node.parent; n; n = n.parent) if (ts.isFunctionLike(n)) { owner = n; break }
    const componentOrEffect = !!owner && /^[A-Z]/.test(functionName(owner))
    const reachedFromEffect = effectRequestNodes.has(request.node)
    if (componentOrEffect || reachedFromEffect) {
      const place = { file: rel(sf), line: lineOf(sf, request.node), api: 'direct request', keyRoot: null, keyThroughNk: false,
        urls: [request.url], staleTime: '(not applicable)', refetchInterval: '(not applicable)', enabled: '(not applicable)' }
      outsidePlaces.push(place)
    }
  }
  addFinding('request_outside_react_query', outsidePlaces, 'API request is issued in a component or an effect without a complete dependency list')
  for (const finding of findings) finding.places.sort((a, b) => a.file.localeCompare(b.file) || a.line - b.line)
  findings.sort((a, b) => a.kind.localeCompare(b.kind) || a.places[0].file.localeCompare(b.places[0].file))
  const cleanPlaces = places.map(({ _query, _rangeNode, _keyExpr, _intervalExpr, _enabledExpr, _pollFinding, _projectFinding, ...p }) => p)
    .sort((a, b) => a.file.localeCompare(b.file) || a.line - b.line)
  return {
    counts: { queryPlaces: cleanPlaces.length, resolvedUrlPlaces: cleanPlaces.filter(p => p.urls.length).length,
      unresolvedPlaces: unresolved.length, findings: Object.fromEntries(FINDING_KINDS.map(k => [k, findings.filter(f => f.kind === k).length])) },
    queries: cleanPlaces, findings, not_resolved: unresolved.sort((a, b) => a.file.localeCompare(b.file) || (a.line ?? 0) - (b.line ?? 0) || a.reason.localeCompare(b.reason)),
  }
}

// Invented acceptance cases and reviewer boundary controls. The same scanner
// and API binding traversal runs against this temporary source tree.
const SELF_TEST_SOURCE = `
import { useQuery, useQuery as rq, useQueries, useInfiniteQuery, QueryClient } from '@tanstack/react-query'
import { useEffect, useEffect as runEffect } from 'react'
import { nk as networkKey } from './utils/queryKeys'
import { seriesApi } from './api/profiles'
declare const projectId: string
declare const attrs: string[]
const queryClient = new QueryClient()
const sharedA = useQuery({ queryKey: ['alpha'], queryFn: () => fetch('/api/shared') })
const sharedB = useQuery({ queryKey: ['beta'], queryFn: () => fetch('/api/shared') })
const staleA = useQuery({ queryKey: ['drift'], staleTime: 100, queryFn: () => fetch('/api/stale-a') })
const staleB = useQuery({ queryKey: ['drift'], staleTime: 200, queryFn: () => fetch('/api/stale-b') })
const rapid = useQuery({ queryKey: ['rapid'], refetchInterval: 1000, enabled: true, queryFn: () => fetch('/api/rapid') })
const enabledTrueIsNotAStop = useQuery({ queryKey: ['enabled-true-negative'], refetchInterval: 3000, enabled: true, queryFn: () => fetch('/api/enabled-true') })
const enabledGuardStops = useQuery({ queryKey: ['enabled-guard-negative'], refetchInterval: 3000, enabled: Boolean(projectId), queryFn: () => fetch('/api/enabled-guard') })
const falseReturnStops = useQuery({ queryKey: ['false-return-negative'], refetchInterval: () => projectId ? 3000 : false, queryFn: () => fetch('/api/false-return') })
const mismatchPoll = { confirmMs: 1000, idleMs: 5000 }
const mismatch = useQuery({ queryKey: ['mismatch'], refetchInterval: () => projectId ? mismatchPoll.confirmMs : mismatchPoll.idleMs, queryFn: () => fetch('/api/mismatch') })
const batch = useQueries({ queries: [{ queryKey: ['batch'], queryFn: () => fetch('/api/batch') }] })
const infinite = useInfiniteQuery({ queryKey: ['infinite'], queryFn: () => fetch('/api/infinite') })
queryClient.prefetchQuery({ queryKey: ['prefetch'], queryFn: () => fetch('/api/prefetch') })
queryClient.fetchQuery({ queryKey: ['genuine-client'], queryFn: () => fetch('/api/genuine-client') })
const unscoped = useQuery({ queryKey: ['manual-project'], queryFn: () => fetch(\`/api/projects/\${projectId}/summary\`) })
const mapped = useQueries({ queries: attrs.map(attribute => ({
  queryKey: ['mapped-series', projectId, attribute],
  queryFn: () => seriesApi.current(projectId, 'generators', attribute, 'G1'),
  enabled: !!projectId,
  staleTime: 30_000,
})) })
const nkAlias = networkKey(projectId, 'nk-alias')
useQuery({ queryKey: nkAlias, queryFn: () => fetch(\`/api/projects/\${projectId}/nk-alias\`) })
const keyAlias = ['constant-key-alias'] as const
useQuery({ queryKey: keyAlias, queryFn: () => fetch('/api/key-alias') })
function nk(_project: string, root: string) { return [root] }
useQuery({ queryKey: nk(projectId, 'fake-nk'), queryFn: () => fetch(\`/api/projects/\${projectId}/fake-nk\`) })
const unrelated = { fetchQuery(options: unknown) { return options } }
unrelated.fetchQuery({ queryKey: ['lookalike'], queryFn: () => fetch('/api/not-react-query') })
rq({ queryKey: ['aliased-query'], queryFn: () => fetch('/api/aliased-query') })
const first = second
const second = first
useQuery({ queryKey: ['cycle'], queryFn: first })
useQuery({ queryKey: ['after-cycle'], queryFn: () => fetch('/api/after-cycle') })
function DirectRequest() {
  useEffect(() => { void fetch('/api/direct') })
  return null
}
const ArrowPage = () => { void fetch('/api/render'); return null }
const getSummary = () => fetch('/api/effect-helper')
function EffectPage() { useEffect(() => { void getSummary() }); return null }
const namedEffect = () => fetch('/api/named-effect')
function NamedEffect() { useEffect(namedEffect); return null }
function AliasedEffect() { runEffect(() => fetch('/api/aliased-effect')); return null }
function UndefinedDeps() { useEffect(() => fetch('/api/undefined-deps'), undefined); return null }
function ArrayDeps() { useEffect(() => fetch('/api/array-deps'), []); return null }
const HandlerPage = () => { const onClick = () => fetch('/api/deferred-handler'); return null }
function DeferredEffect() { useEffect(() => { setTimeout(() => fetch('/api/nested-deferred')) }); return null }
`
const EXPECTED_SELF_TEST_FINDINGS = [...FINDING_KINDS].sort()

function selfTest() {
  const root = mkdtempSync(join(tmpdir(), 'query-key-audit-'))
  try {
    const src = join(root, 'src')
    mkdirSync(src, { recursive: true })
    mkdirSync(join(src, 'utils'), { recursive: true })
    mkdirSync(join(src, 'node_modules', '@tanstack', 'react-query'), { recursive: true })
    mkdirSync(join(src, 'node_modules', 'react'), { recursive: true })
    writeFileSync(join(src, 'fixture.tsx'), SELF_TEST_SOURCE)
    writeFileSync(join(src, 'utils', 'queryKeys.ts'), 'export function nk(_project: string | null, root: string, ...rest: unknown[]) { return [root, _project, ...rest] }\n')
    writeFileSync(join(src, 'node_modules', '@tanstack', 'react-query', 'index.ts'), `export function useQuery(options: any): any { return options }\nexport function useQueries(options: any): any { return options }\nexport function useInfiniteQuery(options: any): any { return options }\nexport class QueryClient { prefetchQuery(options: any): any { return options } fetchQuery(options: any): any { return options } }\n`)
    writeFileSync(join(src, 'node_modules', 'react', 'index.ts'), 'export function useEffect(callback: () => void, deps?: unknown[]): void { void callback; void deps }\n')
    mkdirSync(join(src, 'api'), { recursive: true })
    writeFileSync(join(src, 'api', 'client.ts'), 'export const client = { get(url: string, options?: unknown): unknown { return { url, options } } }\n')
    writeFileSync(join(src, 'api', 'profiles.ts'), "import { client } from './client'\nconst projectPath = (project: string) => `/projects/${encodeURIComponent(project)}/profiles`\nexport const seriesApi = { current: (project: string, componentType: string, attribute: string, component: string) => client.get(`${projectPath(project)}/current`, { params: { componentType, attribute, component } }) }\n")
    const result = scan(src)
    const actual = result.findings.map(f => f.kind).sort()
    if (JSON.stringify(actual) !== JSON.stringify(EXPECTED_SELF_TEST_FINDINGS)) {
      throw new Error(`self-test expected exactly ${EXPECTED_SELF_TEST_FINDINGS.join(', ')}; got ${actual.join(', ') || '(none)'}; unresolved=${JSON.stringify(result.not_resolved)}; queries=${JSON.stringify(result.queries)}`)
    }
    const mapped = result.queries.find(p => p.file === 'fixture.tsx' && p.api === 'useQueries' && p.keyRoot === 'mapped-series')
    if (!mapped || mapped.urls[0] !== '/api/projects/{}/profiles/current' || mapped.enabled !== '!!projectId' || mapped.staleTime !== '30000'
      || mapped.collectionCardinality !== 'unknown' || !result.not_resolved.some(p => p.file === 'fixture.tsx' && p.reason.includes('cardinality')))
      throw new Error(`self-test did not retain the mapped query template fields and unresolved cardinality: ${JSON.stringify(mapped)}`)
    const totalPlaces = result.findings.reduce((n, f) => n + f.places.length, 0)
    if (totalPlaces !== 16) throw new Error(`self-test expected 16 finding places including reviewer controls, got ${totalPlaces}`)
    const pollPlaces = result.findings.find(f => f.kind === 'rapid_or_unbounded_poll')?.places ?? []
    const pollRoots = pollPlaces.map(p => p.keyRoot).sort()
    if (JSON.stringify(pollRoots) !== JSON.stringify(['enabled-true-negative', 'mismatch', 'rapid'])) {
      throw new Error(`self-test polling boundary mismatch; expected rapid, enabled:true, and mismatch confirm interval, got ${pollRoots.join(', ')}`)
    }
    if (result.findings.some(f => f.places.some(p => ['enabled-guard-negative', 'false-return-negative'].includes(p.keyRoot)))) {
      throw new Error('self-test incorrectly flagged an enabled guard or false-return stop condition')
    }
    for (const apiName of ['useQueries', 'useInfiniteQuery', 'prefetchQuery', 'fetchQuery']) {
      if (!result.queries.some(p => p.api === apiName && p.urls.length === 1)) throw new Error(`self-test did not resolve ${apiName}`)
    }
    const aliasedKey = result.queries.find(p => p.urls.includes('/api/projects/{}/nk-alias'))
    if (!aliasedKey || aliasedKey.keyRoot !== 'nk-alias' || !aliasedKey.keyThroughNk) throw new Error('self-test did not resolve the imported nk alias and const key alias')
    if (!result.queries.some(p => p.urls.includes('/api/key-alias') && p.keyRoot === 'constant-key-alias')) throw new Error('self-test did not resolve a const query-key alias')
    if (!result.queries.some(p => p.api === 'useQuery' && p.keyRoot === 'aliased-query')) throw new Error('self-test did not recognize the React Query hook import alias')
    if (!result.queries.some(p => p.api === 'fetchQuery' && p.keyRoot === 'genuine-client') || result.queries.some(p => p.keyRoot === 'lookalike')) {
      throw new Error(`self-test did not distinguish QueryClient.fetchQuery from an unrelated object method: ${JSON.stringify(result.queries.filter(p => p.api === 'fetchQuery' || p.keyRoot === 'lookalike'))}`)
    }
    const fakeNk = result.queries.find(p => p.urls.includes('/api/projects/{}/fake-nk'))
    if (!fakeNk || fakeNk.keyRoot !== null || fakeNk.keyThroughNk || !result.not_resolved.some(p => p.line === fakeNk.line && p.reason.includes('query key root'))) {
      throw new Error('self-test trusted a local fake nk or failed to preserve its unresolved root')
    }
    const outside = result.findings.find(f => f.kind === 'request_outside_react_query')?.places ?? []
    const outsideUrls = outside.flatMap(p => p.urls).sort()
    if (JSON.stringify(outsideUrls) !== JSON.stringify(['/api/aliased-effect', '/api/direct', '/api/effect-helper', '/api/named-effect', '/api/render', '/api/undefined-deps'])) {
      throw new Error(`self-test outside-query reachability mismatch: ${outsideUrls.join(', ')}`)
    }
    const cycle = result.queries.find(p => p.keyRoot === 'cycle')
    const following = result.queries.find(p => p.keyRoot === 'after-cycle')
    if (!cycle || cycle.urls.length || !result.not_resolved.some(p => p.line === cycle.line && p.reason.includes('queryFn'))
      || !following?.urls.includes('/api/after-cycle')) throw new Error('self-test cycle recovery did not preserve unresolved cycle and following valid query')
    process.stdout.write('self-test passed: five acceptance findings plus reviewer alias, reachability, polling, and cycle controls\n')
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
