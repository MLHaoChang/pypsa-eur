const PROJECT_ACTIONS = new Set([
  'GET /api/projects/unclaimed',
  'GET /api/projects/from_template/eh_site/form',
  'POST /api/projects/import-folder',
  'POST /api/projects/import_bundle',
])
const ID_SEGMENT = /^(?:\d+|[\da-f]{16,64}|[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12})(?=\.|$)/i

function normalizePath(pathname, method) {
  const segments = pathname.split('/')
  const [, api, namespace, first, second, third] = segments
  if (api === 'api' && first) {
    if (namespace === 'projects' && !PROJECT_ACTIONS.has(`${method} ${pathname}`)) {
      const template = segments.length === 5 && first === 'from_template' && second
      const legacy = segments.length === 6 && first === 'unclaimed' && second && third === 'import'
      segments[method === 'POST' && (template || legacy) ? 4 : 3] = ':id'
    }
    if (namespace === 'gridspine' && first !== 'projects') segments[3] = ':id'
  }
  return segments.map(segment => {
    let decoded
    try {
      decoded = decodeURIComponent(segment)
    } catch {
      return segment
    }
    const id = decoded.match(ID_SEGMENT)?.[0]
    return id ? ':id' + encodeURIComponent(decoded.slice(id.length)) : segment
  }).join('/')
}

export function normalizeAddress(url, method = 'GET') {
  return normalizePath(new URL(url, 'http://localhost').pathname, method.toUpperCase())
}

function median(values) {
  if (!values.length) return null
  values.sort((a, b) => a - b)
  const middle = Math.floor(values.length / 2)
  return values.length % 2 ? values[middle] : (values[middle - 1] + values[middle]) / 2
}

// Supply a responseKey only for a complete, comparable response. Include the
// status and body in the fingerprint. The report contains neither key nor raw URL.
export function summarizeRequests(events) {
  const groups = new Map()
  for (const event of [...events].sort((a, b) => a.atMs - b.atMs)) {
    const method = event.method.toUpperCase()
    const url = new URL(event.url, 'http://localhost')
    const address = normalizePath(url.pathname, method)
    const key = method + ' ' + address
    if (!groups.has(key)) {
      groups.set(key, {
        method, address, requests: 0, bytes: 0, unchanged: 0, intervals: [], targets: new Map(),
      })
    }
    const group = groups.get(key)
    const target = url.origin + url.pathname + url.search
    const previous = group.targets.get(target)
    group.requests += 1
    group.bytes += event.bytes ?? 0
    if (previous) {
      if (event.atMs > previous.atMs) group.intervals.push(event.atMs - previous.atMs)
      if (event.responseKey != null && event.responseKey === previous.responseKey) {
        group.unchanged += 1
      }
    }
    group.targets.set(target, { atMs: event.atMs, responseKey: event.responseKey })
  }
  return [...groups.entries()]
    .sort(([a], [b]) => a.localeCompare(b, 'en'))
    .map(([, { method, address, requests, bytes, unchanged, intervals }]) => ({
      method, address, requests, bytes, unchanged, intervalMs: median(intervals),
    }))
}

export function formatViewTable(rows) {
  return [
    '| View | Requests per minute | Unchanged | Chart draws | Long tasks |',
    '| --- | ---: | ---: | ---: | ---: |',
    ...rows.map(({ view, requests, unchanged, chartDraws, longTasks }) => {
      const label = view.replaceAll('|', '\\|').replace(/[\r\n]+/g, ' ')
      return `| ${label} | ${requests} | ${unchanged} | ${chartDraws} | ${longTasks} |`
    }),
  ].join('\n')
}
