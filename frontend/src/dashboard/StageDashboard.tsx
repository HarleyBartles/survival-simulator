import type { DashboardSnapshot, DashboardWarning } from './dashboardTypes'

const statusLabels: Record<string, string> = { active: 'Active', pending: 'Pending', blocked: 'Blocked', done: 'Done' }

function Warnings({ items = [] }: { items?: DashboardWarning[] }) {
  if (!items.length) return null
  return <ul className="dashboard-warnings">{items.map((warning, index) => <li key={`${warning.code}-${index}`}>{warning.message}</li>)}</ul>
}

export default function StageDashboard({ snapshot }: { snapshot: DashboardSnapshot }) {
  const roadmap = snapshot.roadmap
  const work = snapshot.work_slices
  return <section className="manager-dashboard-content" aria-labelledby="stage-dashboard-title">
    <header className="dashboard-heading">
      <div><p className="eyebrow">SURVIVAL SIMULATOR · MANAGER BOARD</p><h1 id="stage-dashboard-title">Roadmap stages</h1></div>
      <p className="dashboard-source">{roadmap.source || 'Fetched origin/main unavailable'}{roadmap.revision ? ` · ${roadmap.revision.slice(0, 8)}` : ''}</p>
    </header>
    <section className="dashboard-summary" aria-label="Roadmap status counts">
      <strong>{roadmap.stages.length} stages</strong>
      {Object.entries(statusLabels).map(([key, label]) => <span key={key}>{roadmap.status_counts?.[key] ?? 'Unknown'} {label.toLowerCase()}</span>)}
    </section>
    <Warnings items={roadmap.warnings} />
    <Warnings items={work.warnings} />
    {!roadmap.available && <p className="dashboard-empty" role="status">Roadmap source unavailable. Stage scope and status are unknown.</p>}
    {!work.available && <p className="dashboard-empty" role="status">Work-slice register unavailable. Slice counts are unknown.</p>}
    <div className="dashboard-stage-list">
      {roadmap.stages.map((stage) => <article className="panel dashboard-stage" key={stage.stage_id}>
        <div className="dashboard-card-heading"><div><p className="eyebrow">STAGE {stage.stage_id}</p><h2>{stage.stage}</h2></div>
          <span className={`dashboard-badge ${stage.stage_status}`}>{statusLabels[stage.stage_status] || stage.stage_status}</span></div>
        <p>{stage.scope}</p>
        <div className="dashboard-counts">{stage.slice_counts
          ? Object.entries(statusLabels).map(([key, label]) => <span key={key}>{stage.slice_counts?.[key]} {label.toLowerCase()}</span>)
          : <span>Slice counts unknown</span>}</div>
        {stage.evidence && <small className="dashboard-muted">{stage.evidence}</small>}
        {(stage.slices || []).length > 0 && <div className="dashboard-slices">{stage.slices.map((slice) => <article className="dashboard-slice" key={slice.slice_id}>
          <div className="dashboard-card-heading"><strong>{slice.sub_slice}</strong><span className={`dashboard-badge ${slice.status}`}>{statusLabels[slice.status] || slice.status}</span></div>
          <p>{slice.current_goal}</p>
          {slice.assigned_session && <small>{slice.assigned_session}</small>}
          {slice.blocker && <small className="dashboard-warning-text">{slice.blocker}</small>}
        </article>)}</div>}
      </article>)}
    </div>
    {(roadmap.cross_stage_slices || work.cross_stage_items || []).length > 0 && <section className="panel dashboard-cross-stage">
      <h2>Shared operational work</h2>
      {(roadmap.cross_stage_slices || work.cross_stage_items || []).map((slice) => <div className="dashboard-slice" key={slice.slice_id}>
        <div className="dashboard-card-heading"><strong>{slice.sub_slice}</strong><span className={`dashboard-badge ${slice.status}`}>{statusLabels[slice.status] || slice.status}</span></div>
        <p>{slice.current_goal}</p><small>{slice.assigned_session || 'Unassigned'}</small>
      </div>)}
    </section>}
  </section>
}
