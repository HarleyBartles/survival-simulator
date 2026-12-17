import { render, screen, within } from '@testing-library/react'
import { test, expect } from 'vitest'
import StageDashboard from './StageDashboard'
import type { DashboardSnapshot } from './dashboardTypes'

const statuses = ['active', 'pending', 'blocked', 'done'] as const
const snapshot = {
  roadmap: {
    available: true,
    source: 'Fetched origin/main',
    revision: 'a'.repeat(40),
    stages: [],
    status_counts: { active: 1, pending: 1, blocked: 1, done: 1 },
    cross_stage_slices: statuses.map((status) => ({
      slice_id: status,
      sub_slice: `${status} shared slice`,
      status,
      current_goal: `${status} shared goal`,
      assigned_session: 'Session 4',
    })),
    warnings: [],
  },
  work_slices: { available: true, warnings: [], cross_stage_items: [] },
} as unknown as DashboardSnapshot

test('cross-stage slices show their current status to the user', () => {
  render(<StageDashboard snapshot={snapshot} />)
  const sharedWork = screen.getByRole('heading', { name: 'Shared operational work' }).parentElement
  expect(sharedWork).not.toBeNull()
  for (const status of statuses) {
    const item = within(sharedWork as HTMLElement).getByText(`${status} shared slice`).closest('.dashboard-slice')
    expect(item).not.toBeNull()
    expect(within(item as HTMLElement).getByText(status === 'done' ? 'Done' : status[0].toUpperCase() + status.slice(1))).toBeVisible()
  }
})
