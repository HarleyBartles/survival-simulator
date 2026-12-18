import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { test, expect, vi } from 'vitest'
import ManagerDashboard from './ManagerDashboard'
import type { DashboardSnapshot } from './dashboardTypes'

const snapshot = {
  generated_at: '2026-12-17T10:00:00Z',
  roadmap: { available: true, source: 'Fetched origin/main', revision: 'a'.repeat(40), stages: [], status_counts: {}, warnings: [{ code: 'stale-roadmap', message: 'Roadmap source is stale.' }] },
  work_slices: { available: true, freshness: '2026-12-17T09:59:00Z', status_counts: {}, warnings: [] },
  sessions: { available: true, summary: '1 session · 1 working', freshness: '2026-12-17T10:00:00Z', items: [{ session: 'Session 1', status: 'active', focus: 'Current task' }], warnings: [{ code: 'stale-roster', message: 'Session roster source is stale.' }] },
  manager_queue: { available: true, freshness: '2026-12-17T09:59:00Z', status_counts: {}, items: [{ status: 'active', work_item: 'Review the dashboard', why_it_matters: 'Preserve handoff', next_action: 'Review', clears_when: 'Checks pass' }], completed: [], warnings: [{ code: 'queue-note', message: 'Queue source warning.' }] },
  design_questions: { available: true, freshness: '2026-12-17T09:58:00Z', items: [{ question: 'Which stage is next?', details: 'Context', consequence: 'Changes priorities', recommendation: 'Follow roadmap' }], warnings: [] },
  sources: { sessions_roster_modified_at: '2026-12-17T09:58:00Z' },
} as unknown as DashboardSnapshot

function renderDashboard(path = '/dashboard/stages/') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })
  const view = render(<QueryClientProvider client={queryClient}><MemoryRouter initialEntries={[path]}>
    <Routes><Route path="/dashboard/*" element={<ManagerDashboard />} /></Routes>
  </MemoryRouter></QueryClientProvider>)
  return { queryClient, view }
}

test('dashboard query refreshes its read-only snapshot and navigation changes addressable views', async () => {
  const calls: Array<{ url: string; method: string }> = []
  let view: ReturnType<typeof render> | undefined
  let queryClient: QueryClient | undefined
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(input), method: init?.method || 'GET' })
    return { ok: true, status: 200, json: async () => snapshot } as Response
  }))
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
  try {
    ({ queryClient, view } = renderDashboard())
    expect(await screen.findByRole('heading', { name: 'Roadmap stages' })).toBeVisible()
    expect(calls).toEqual([{ url: '/api/manager-dashboard/', method: 'GET' }])
    expect(screen.getByRole('link', { name: 'Stages' })).toHaveAttribute('href', '/dashboard/stages/')
    expect(screen.getByRole('link', { name: 'Stages' })).toHaveAttribute('aria-current', 'page')
    await user.click(screen.getByRole('link', { name: 'Sessions' }))
    expect(screen.getByRole('heading', { name: 'Current sessions' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Sessions' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByText('Session roster source is stale.')).toBeVisible()
    expect(screen.getByText('Review the dashboard')).toBeVisible()
    expect(screen.getByText('Queue source warning.')).toBeVisible()
    expect(screen.getByText('Which stage is next?')).toBeVisible()
    expect(screen.getByText('Latest assignment update 2026-12-17T10:00:00Z')).toBeVisible()
    expect(screen.getByText('Queue updated 2026-12-17T09:59:00Z')).toBeVisible()
    await user.click(screen.getByRole('link', { name: 'Stages' }))
    expect(screen.getByRole('heading', { name: 'Roadmap stages' })).toBeVisible()
    expect(screen.getByText('Roadmap source is stale.')).toBeVisible()
    expect(screen.getByText('Work-slice register')).toBeVisible()
    await act(async () => { await vi.advanceTimersByTimeAsync(30000) })
    expect(calls).toHaveLength(2)
    expect(calls.every((call) => call.url === '/api/manager-dashboard/' && call.method === 'GET')).toBe(true)
  } finally {
    view?.unmount()
    queryClient?.clear()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  }
})

test.each([
  ['/dashboard', 'Roadmap stages'],
  ['/dashboard/stages/', 'Roadmap stages'],
  ['/dashboard/sessions/', 'Current sessions'],
])('dashboard renders the right view when entered directly at %s', async (path, heading) => {
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => snapshot }) as Response))
  const { queryClient, view } = renderDashboard(path)
  try {
    expect(await screen.findByRole('heading', { name: heading })).toBeVisible()
  } finally {
    view.unmount()
    queryClient.clear()
    vi.unstubAllGlobals()
  }
})
