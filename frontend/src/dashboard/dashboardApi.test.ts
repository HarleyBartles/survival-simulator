import { afterEach, expect, test, vi } from 'vitest'
import { fetchManagerDashboard } from './dashboardApi'

afterEach(() => vi.unstubAllGlobals())

function snapshot() {
  return {
    generated_at: 'now',
    roadmap: { available: true, stages: [{ stage_id: 'one', stage: 'Stage 1', scope: 'scope', stage_status: 'active', slices: [] }] },
    work_slices: { available: true, cross_stage_items: [] },
    sessions: { available: true, items: [{ session: 'Session 1', status: 'active', focus: 'Work' }] },
    manager_queue: { available: true, items: [], completed: [] },
    design_questions: { available: true, items: [] },
    sources: { sessions_roster_modified_at: 'now' },
  }
}

test('dashboard parser accepts a valid snapshot and rejects malformed nested stages', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(new Response(JSON.stringify(snapshot()), { status: 200 }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ ...snapshot(), roadmap: {
      ...snapshot().roadmap,
      stages: [{ stage_id: 'bad', stage: 9, scope: 'scope', stage_status: 'active', slices: [] }],
    } }), { status: 200 })))

  await expect(fetchManagerDashboard()).resolves.toMatchObject({ roadmap: { stages: [{ stage: 'Stage 1' }] } })
  await expect(fetchManagerDashboard()).rejects.toThrow('invalid response')
})

test('dashboard parser accepts completed manager rows returned by the endpoint', async () => {
  const completed = { work_item: 'Refresh the RunRuntime JIT', verified_at: '2026-12-17T10:00:00Z' }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
    ...snapshot(), manager_queue: { ...snapshot().manager_queue, completed: [completed] },
  }), { status: 200 })))

  await expect(fetchManagerDashboard()).resolves.toMatchObject({ manager_queue: { completed: [completed] } })
})

test('dashboard parser rejects completed manager rows without their display fields', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
    ...snapshot(), manager_queue: { ...snapshot().manager_queue, completed: [{ work_item: 42 }] },
  }), { status: 200 })))

  await expect(fetchManagerDashboard()).rejects.toThrow('invalid response')
})

test('dashboard parser rejects malformed queue records instead of passing partial data to the page', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
    ...snapshot(), manager_queue: { available: true, items: [{ work_item: 'missing required status' }], completed: [] },
  }), { status: 200 })))
  await expect(fetchManagerDashboard()).rejects.toThrow('invalid response')
})
