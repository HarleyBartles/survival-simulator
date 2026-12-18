import { useQuery } from '@tanstack/react-query'
import { Link, Navigate, Route, Routes, useLocation } from 'react-router'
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
  const location = useLocation()
  const errorMessage = error instanceof Error ? error.message : 'Manager dashboard unavailable.'

  return <DashboardFrame className="manager-dashboard" aria-label="Manager dashboard">
    <nav className="dashboard-tabs" aria-label="Dashboard sections">
      <Link to="/dashboard/stages/" aria-current={location.pathname.startsWith('/dashboard/stages') ? 'page' : undefined}>Stages</Link>
      <Link to="/dashboard/sessions/" aria-current={location.pathname.startsWith('/dashboard/sessions') ? 'page' : undefined}>Sessions</Link>
    </nav>
    {error && <p className="dashboard-empty dashboard-error" role="alert">{errorMessage}</p>}
    {!snapshot ? !error && isPending && <p className="dashboard-empty" role="status">Loading manager dashboard…</p>
      : <Routes>
        <Route index element={<Navigate to="stages/" replace />} />
        <Route path="stages" element={<StageDashboard snapshot={snapshot} />} />
        <Route path="sessions" element={<SessionDashboard snapshot={snapshot} />} />
        <Route path="*" element={<Navigate to="../stages/" replace />} />
      </Routes>}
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
