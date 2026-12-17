import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { fetchManagerDashboard } from './dashboardApi'
import SessionDashboard from './SessionDashboard'
import StageDashboard from './StageDashboard'
import DashboardFrame from './DashboardFrame'

export default function ManagerDashboard() {
  const { data: snapshot, error, isPending } = useQuery({
    queryKey: ['manager-dashboard'],
    queryFn: fetchManagerDashboard,
    refetchInterval: 30000,
  })
  const [view, setView] = useState('stages')
  const errorMessage = error instanceof Error ? error.message : 'Manager dashboard unavailable.'

  return <DashboardFrame className="manager-dashboard" aria-label="Manager dashboard">
    <nav className="dashboard-tabs" aria-label="Dashboard sections">
      <button type="button" aria-current={view === 'stages' ? 'page' : undefined} onClick={() => setView('stages')}>Stages</button>
      <button type="button" aria-current={view === 'sessions' ? 'page' : undefined} onClick={() => setView('sessions')}>Sessions</button>
    </nav>
    {error && <p className="dashboard-empty dashboard-error" role="alert">{errorMessage}</p>}
    {!snapshot ? !error && isPending && <p className="dashboard-empty" role="status">Loading manager dashboard…</p>
      : view === 'stages' ? <StageDashboard snapshot={snapshot} /> : <SessionDashboard snapshot={snapshot} />}
    {snapshot?.generated_at && <footer className="dashboard-updated">
      <span>Snapshot refreshed {snapshot.generated_at} · refreshes every 30 seconds</span>
      <dl aria-label="Source freshness">
        <div><dt>Roadmap revision</dt><dd>{snapshot.roadmap.revision || 'Unavailable'}</dd></div>
        <div><dt>Work-slice register</dt><dd>{snapshot.work_slices.freshness || 'Unavailable'}</dd></div>
        <div><dt>Session roster</dt><dd>{snapshot.sources.sessions_roster_modified_at || 'Unavailable'}</dd></div>
        <div><dt>Manager queue</dt><dd>{snapshot.manager_queue.freshness || 'Unavailable'}</dd></div>
        <div><dt>Design questions</dt><dd>{snapshot.design_questions.freshness || 'Unavailable'}</dd></div>
      </dl>
    </footer>}
  </DashboardFrame>
}
