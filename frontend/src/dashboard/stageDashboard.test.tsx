import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, test, expect } from 'vitest'
import StageDashboard from './StageDashboard'
import type { DashboardSnapshot } from './dashboardTypes'

const snapshot = {
  roadmap: {
    available: true,
    source: 'Fetched origin/main',
    revision: 'a'.repeat(40),
    stages: [
      { stage_id: '2', stage: '2. Prepare', purpose: 'Establish a safe base', next_outcome: 'Build a repeatable pilot', scope: 'Housing and supplies', status: 'active', status_detail: 'active', stage_status: 'active', owner_work: [{ session: 'Session 2', session_status: 'working', goal_status: 'active', goal: 'Build pilot', slice_id: 'slice-2', current_work: 'Model the stage', next_action: 'Finish model' }], manager_queue: [{ status: 'active', work_item: 'Review Stage 2 PR', why_it_matters: 'Keep integration moving', next_action: 'Review #42', clears_when: 'Checks pass', verified_at: '2026-12-18T12:00:00Z', stage_id: '2', pr_numbers: [42], association_state: 'valid' }] },
      { stage_id: '3', stage: '3. Complete', purpose: 'Complete the pilot', next_outcome: 'none', scope: 'Close the pilot', status: 'complete', status_detail: 'complete', stage_status: 'done', owner_work: [], manager_queue: [] },
      { stage_id: '4', stage: '4. Future', purpose: 'Keep later scope visible', next_outcome: 'none', scope: 'Later work', status: 'future', status_detail: 'future', stage_status: 'future', owner_work: [], manager_queue: [] },
    ],
    status_counts: { active: 1, pending: 0, blocked: 0, done: 1, future: 1, unknown: 0 },
    cross_stage_work: [],
    unassigned_work: [],
    cross_stage_queue: [],
    unassigned_queue: [{ status: 'queued', work_item: 'Unassociated PR follow-up', why_it_matters: 'Legacy queue row', next_action: 'Verify association', clears_when: 'Mapped', verified_at: '2026-12-18T12:00:00Z', stage_id: null, pr_numbers: [43], association_state: 'missing' }],
    warnings: [],
  },
  work_slices: { available: true, warnings: [], items: [], cross_stage_items: [] },
  manager_queue: { available: true, warnings: [], items: [], unassigned: [], completed: [], status_counts: {}, freshness: null },
} as unknown as DashboardSnapshot

afterEach(cleanup)
beforeEach(cleanup)

test('Stages keeps purpose separate from next outcome and orders by the roadmap', () => {
  render(<StageDashboard snapshot={snapshot} />)

  const stageNodes = screen.getByLabelText('Roadmap status counts').parentElement?.querySelectorAll('.dashboard-stage-list > *')
  expect(Array.from(stageNodes || []).map((node) => node.querySelector('h2, [role="heading"]')?.textContent))
    .toEqual(['2. Prepare', '3. Complete', '4. Future'])
  expect(screen.getByText('Establish a safe base')).toBeVisible()
  expect(screen.getByText('Build a repeatable pilot')).toBeVisible()
  expect(screen.getByText('1 future')).toBeVisible()
})

test('Stages shows card work and explicitly associated queue items under their stage', () => {
  render(<StageDashboard snapshot={snapshot} />)

  const stage = Array.from(document.querySelectorAll('.dashboard-stage'))
    .find((node) => node.textContent?.includes('2. Prepare'))
  expect(stage).not.toBeNull()
  expect(within(stage as HTMLElement).getByText('Model the stage')).toBeVisible()
  expect(within(stage as HTMLElement).getByText('Review Stage 2 PR')).toBeVisible()
  expect(screen.getByText('Unassociated PR follow-up')).toBeVisible()
})

test('completed stages start collapsed and retain their content when expanded', async () => {
  render(<StageDashboard snapshot={snapshot} />)

  const disclosure = document.querySelector('details.dashboard-completed-stage')
  expect(disclosure).not.toBeNull()
  expect(disclosure).not.toHaveAttribute('open')
  const summary = within(disclosure as HTMLElement).getByText('3. Complete')
  fireEvent.click(summary)
  expect(within(disclosure as HTMLElement).getByText('Close the pilot')).toBeVisible()
  expect(within(disclosure as HTMLElement).getByText('No upcoming outcome recorded')).toBeVisible()
})

test('Stages reports unavailable manager queue instead of implying there is no follow-through', () => {
  const unavailable = {
    ...snapshot,
    manager_queue: { available: false, items: [], unassigned: [], completed: [], status_counts: {}, freshness: null,
      warnings: [{ code: 'source_unavailable', message: 'Manager queue source is unavailable.' }] },
  } as unknown as DashboardSnapshot
  render(<StageDashboard snapshot={unavailable} />)

  expect(screen.getByRole('status')).toHaveTextContent('Manager queue unavailable')
  expect(screen.getByText('Manager queue source is unavailable.')).toBeVisible()
})
