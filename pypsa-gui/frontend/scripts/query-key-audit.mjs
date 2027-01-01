// Read-only audit of React Query cache keys and API request locations.
// Usage: node scripts/query-key-audit.mjs [srcRoot]
//       node scripts/query-key-audit.mjs --self-test
import { mkdtempSync, rmSync, mkdirSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

// Deliberately isolated invented fixture. Each expected category has exactly
// one planted example; these are acceptance cases, not production observations.
const SELF_TEST_SOURCE = `
declare function useQuery(options: any): any
declare function useEffect(callback: () => void, deps?: unknown[]): void
declare function get(url: string): Promise<unknown>
declare const projectId: string
const sharedA = useQuery({ queryKey: ['alpha'], queryFn: () => get('/api/shared') })
const sharedB = useQuery({ queryKey: ['beta'], queryFn: () => get('/api/shared') })
const staleA = useQuery({ queryKey: ['drift'], staleTime: 100, queryFn: () => get('/api/stale-a') })
const staleB = useQuery({ queryKey: ['drift'], staleTime: 200, queryFn: () => get('/api/stale-b') })
const rapid = useQuery({ queryKey: ['rapid'], refetchInterval: 1000, enabled: true, queryFn: () => get('/api/rapid') })
const unscoped = useQuery({ queryKey: ['manual-project'], queryFn: () => get('/api/projects/' + projectId + '/summary') })
function DirectRequest() {
  useEffect(() => { void get('/api/direct') })
  return null
}
`

const EXPECTED_SELF_TEST_FINDINGS = [
  'url_multiple_key_roots',
  'root_option_drift',
  'rapid_or_unbounded_poll',
  'project_key_not_scoped',
  'request_outside_react_query',
].sort()

// Implementation lands after this red test-first boundary. Keeping this stub
// makes the initial acceptance failure explicit and reproducible.
function auditSourceFixture(_fixtureRoot) {
  return { findings: [], not_resolved: [] }
}

function selfTest() {
  const root = mkdtempSync(join(tmpdir(), 'query-key-audit-'))
  try {
    const src = join(root, 'src')
    mkdirSync(src, { recursive: true })
    writeFileSync(join(src, 'fixture.tsx'), SELF_TEST_SOURCE)
    const result = auditSourceFixture(src)
    const actual = result.findings.map(f => f.kind).sort()
    if (JSON.stringify(actual) !== JSON.stringify(EXPECTED_SELF_TEST_FINDINGS)) {
      throw new Error(`self-test expected exactly ${EXPECTED_SELF_TEST_FINDINGS.join(', ')}; got ${actual.join(', ') || '(none)'}`)
    }
    process.stdout.write('self-test passed\n')
  } finally {
    rmSync(root, { recursive: true, force: true })
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  if (process.argv[2] === '--self-test') selfTest()
  else throw new Error('audit implementation pending test-first boundary')
}
