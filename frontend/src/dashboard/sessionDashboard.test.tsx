import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, test } from 'vitest'
import SessionDashboard from './SessionDashboard'
import type { DashboardSnapshot } from './dashboardTypes'

const snapshot = {
  sessions: {
    available: true,
    summary: '2 sessions · 1 idle · 1 unknown',
    freshness: '2026-12-18T10:00:00Z',
    status_counts: { working: 0, blocked: 0, idle: 1, unknown: 1 },
    items: [
      { session: 'Session 1', session_status: 'idle', goal_status: 'complete', goal: 'Finish implementation', stage_id: '7', slice_id: 'slice-7', current_work: 'PR awaits integration', next_action: 'Wait for manager integration', branch: 'codex/example', worktree: 'manager-dashboard', pr: '#51', pr_number: 51, pr_base: 'a'.repeat(40), pr_head: 'b'.repeat(40), blocker: 'none', clears_when: 'none', notes: 'Hosted checks green', verified_at: '2026-12-18T10:00:00Z', legacy_card: false },
      { session: 'Session 2', session_status: 'unknown', goal_status: 'unknown', goal: 'unknown', stage_id: null, slice_id: null, current_work: 'Owner-reported status is unknown.', next_action: 'unknown', branch: 'unknown', worktree: 'unknown', pr: null, pr_number: null, pr_base: null, pr_head: null, blocker: 'unknown', clears_when: 'unknown', notes: 'unknown', verified_at: null, legacy_card: true },
    ],
    warnings: [],
  },
  manager_queue: {
    available: true,
    freshness: '2026-12-18T10:01:00Z',
    status_counts: { active: 1, queued: 0, blocked: 0, done: 0 },
    items: [
      { status: 'active', work_item: 'Integrate #51', why_it_matters: 'Land reviewed work', next_action: 'Verify merge conditions', clears_when: 'Merged to main', verified_at: '2026-12-18T10:01:00Z', stage_id: '7', pr_numbers: [51], association_state: 'valid' },
      { status: 'queued', work_item: 'Resolve unassigned proposal', why_it_matters: 'Keep unassociated work visible', next_action: 'Add explicit stage metadata', clears_when: 'Associated or closed', verified_at: '2026-12-18T10:01:00Z', stage_id: null, pr_numbers: [], association_state: 'missing' },
    ],
    unassigned: [{ status: 'queued', work_item: 'Resolve unassigned proposal', why_it_matters: 'Keep unassociated work visible', next_action: 'Add explicit stage metadata', clears_when: 'Associated or closed', verified_at: '2026-12-18T10:01:00Z', stage_id: null, pr_numbers: [], association_state: 'missing' }],
    completed: [],
    warnings: [],
  },
  design_questions: { available: true, items: [], warnings: [] },
  work_slices: { available: true, freshness: '2026-12-18T09:55:00Z', items: [{ slice_id: 'slice-7', stage: '7', sub_slice: 'Dashboard', lifecycle_status: 'handed off', status: 'pending', dependency: 'Manager integration', evidence: 'PR #51', verified_at: '2026-12-18T10:01:00Z' }], cross_stage_items: [], warnings: [] },
} as unknown as DashboardSnapshot

afterEach(cleanup)
beforeEach(cleanup)

test('Sessions distinguishes an idle completed owner with an open PR from the manager integration queue', () => {
  render(<SessionDashboard snapshot={snapshot} />)

  const owner = screen.getByRole('heading', { name: 'Session 1' }).closest('article')
  expect(owner).not.toBeNull()
  expect(within(owner as HTMLElement).getByText('idle')).toBeVisible()
  expect(within(owner as HTMLElement).getByText('complete')).toBeVisible()
  expect(within(owner as HTMLElement).getByText('Wait for manager integration')).toBeVisible()
  expect(within(owner as HTMLElement).getByText('#51', { exact: true })).toBeVisible()
  expect(screen.getByText('Integrate #51')).toBeVisible()
  expect(screen.getAllByText('Resolve unassigned proposal')).toHaveLength(1)
  expect(screen.getByText('Work-slice lifecycle and dependencies')).toBeVisible()
})

test('legacy owner card remains visibly unknown without turning into a parser warning', () => {
  render(<SessionDashboard snapshot={snapshot} />)

  const legacy = document.querySelector('[aria-label="Session 2 owner report"]')
  expect(legacy).not.toBeNull()
  expect(within(legacy as HTMLElement).getByText('unknown', { selector: 'span' })).toBeVisible()
  expect(within(legacy as HTMLElement).getByText('Legacy card - status not reported')).toBeVisible()
  expect(screen.queryByText(/malformed current checkpoint/i)).not.toBeInTheDocument()
})

test('Sessions reports an unavailable manager queue as unknown instead of empty', () => {
  const unavailable = { ...snapshot, manager_queue: { ...snapshot.manager_queue, available: false, items: [], unassigned: [], completed: [], warnings: [{ code: 'source_unavailable', message: 'Manager queue source is unavailable.' }] } } as DashboardSnapshot
  render(<SessionDashboard snapshot={unavailable} />)

  expect(screen.getByRole('status')).toHaveTextContent('Manager queue unavailable')
  expect(screen.queryByText('No manager follow-through recorded.')).not.toBeInTheDocument()
  expect(screen.getByText('Manager queue source is unavailable.')).toBeVisible()
})
