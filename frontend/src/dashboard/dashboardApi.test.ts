import { afterEach, expect, test, vi } from 'vitest'
import { fetchManagerDashboard } from './dashboardApi'

afterEach(() => vi.unstubAllGlobals())

function snapshot() {
  const source = { available: true, freshness: null, warnings: [] }
  return {
    generated_at: 'now',
    roadmap: { ...source, source: 'Fetched origin/main', revision: null, stages: [{ stage_id: '1', stage: '1. Stage', purpose: 'Purpose', next_outcome: 'none', scope: 'Scope', status: 'future', status_detail: 'future', stage_status: 'pending', owner_work: [], manager_queue: [] }], status_counts: {}, cross_stage_work: [], unassigned_work: [], cross_stage_queue: [], unassigned_queue: [] },
    work_slices: { ...source, status_counts: {}, items: [], cross_stage_items: [] },
    sessions: { ...source, summary: '0 sessions', status_counts: {}, items: [] },
    manager_queue: { ...source, status_counts: {}, items: [], unassigned: [], completed: [] },
    design_questions: { ...source, items: [] },
    sources: { roadmap_revision: null, generated_at: 'now', work_slices_modified_at: null, sessions_roster_modified_at: null, manager_queue_modified_at: null, design_questions_modified_at: null },
  }
}

test('dashboard parser accepts a valid current snapshot and rejects malformed nested stages', async () => {
  const valid = snapshot()
  vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(new Response(JSON.stringify(valid), { status: 200 }))
    .mockResolvedValueOnce(new Response(JSON.stringify({ ...valid, roadmap: {
      ...valid.roadmap,
      stages: [{ ...valid.roadmap.stages[0], stage: 9 }],
    } }), { status: 200 })))

  await expect(fetchManagerDashboard()).resolves.toMatchObject({ roadmap: { stages: [{ stage: '1. Stage' }] } })
  await expect(fetchManagerDashboard()).rejects.toThrow('invalid response')
})

test('dashboard parser accepts completed manager rows and keeps unassociated work visible', async () => {
  const completed = { work_item: 'Refresh the RunRuntime JIT', verified_at: '2026-12-17T10:00:00Z' }
  const unassigned = { status: 'queued', work_item: 'Legacy follow-up', why_it_matters: 'Preserve visibility', next_action: 'Add association', clears_when: 'Mapped', verified_at: '2026-12-17T10:00:00Z', stage_id: null, pr_numbers: [], association_state: 'missing' }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
    ...snapshot(), manager_queue: { ...snapshot().manager_queue, completed: [completed] },
    roadmap: { ...snapshot().roadmap, unassigned_queue: [unassigned] },
  }), { status: 200 })))

  await expect(fetchManagerDashboard()).resolves.toMatchObject({
    manager_queue: { completed: [completed] }, roadmap: { unassigned_queue: [unassigned] },
  })
})

test('dashboard parser rejects completed manager rows without their display fields', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
    ...snapshot(), manager_queue: { ...snapshot().manager_queue, completed: [{ work_item: 42 }] },
  }), { status: 200 })))

  await expect(fetchManagerDashboard()).rejects.toThrow('invalid response')
})

test('dashboard parser rejects malformed queue records instead of passing partial data to the page', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
    ...snapshot(), manager_queue: { ...snapshot().manager_queue, items: [{ work_item: 'missing required status' }] },
  }), { status: 200 })))
  await expect(fetchManagerDashboard()).rejects.toThrow('invalid response')
})
