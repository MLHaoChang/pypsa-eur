// DC study chain 35: the start menu sends the open project, so the backend can
// offer a template-bound workflow (the data-centre study chain) there only.
import { beforeEach, describe, expect, it, vi } from 'vitest'

const get = vi.fn()

vi.mock('./client', async (importOriginal) => {
  const real = await importOriginal<typeof import('./client')>()
  const client = { get, post: vi.fn(), put: vi.fn(), delete: vi.fn() }
  return { ...real, client, default: client }
})

const { getWorkflowMenu } = await import('./chat')

beforeEach(() => { get.mockReset(); get.mockResolvedValue({ data: { context: 'expert', workflows: [] } }) })

describe('getWorkflowMenu', () => {
  it('sends the open project with the context', async () => {
    await getWorkflowMenu('guided', 'dc_site')
    expect(get).toHaveBeenCalledWith('/chat/workflows', { params: { context: 'guided', project: 'dc_site' } })
  })

  it('sends the context alone without a project', async () => {
    await getWorkflowMenu('unbound', null)
    await getWorkflowMenu('expert')
    expect(get.mock.calls.map((c) => c[1])).toEqual([
      { params: { context: 'unbound' } }, { params: { context: 'expert' } }])
  })
})
