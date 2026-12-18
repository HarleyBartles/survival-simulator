import type { DashboardOwnerWork, DashboardQueueItem, DashboardSnapshot, DashboardWarning } from './dashboardTypes'

const stageLabels: Record<string, string> = {
  active: 'Active', pending: 'Pending', blocked: 'Paused', done: 'Complete', future: 'Future', unknown: 'Unknown',
}

function Warnings({ items = [] }: { items?: DashboardWarning[] }) {
  if (!items.length) return null
  return <ul className="dashboard-warnings">{items.map((warning, index) => <li key={`${warning.code}-${index}`}>{warning.message}</li>)}</ul>
}

function OwnerWork({ items }: { items: DashboardOwnerWork[] }) {
  return items.length ? <div className="dashboard-slices">{items.map((owner) => <article className="dashboard-slice" key={owner.session}>
    <div className="dashboard-card-heading"><strong>{owner.session}</strong><span className={`dashboard-badge ${owner.session_status}`}>{owner.session_status}</span></div>
    <p>{owner.current_work}</p><small>Next: {owner.next_action}</small>
  </article>)}</div> : <p className="dashboard-muted">No active owner work reported.</p>
}

function QueueItems({ items, available = true }: { items: DashboardQueueItem[]; available?: boolean }) {
  if (!available) return null
  return items.length ? <div className="dashboard-queue">{items.map((item, index) => <article className="dashboard-slice" key={`${item.work_item}-${index}`}>
    <div className="dashboard-card-heading"><strong>{item.work_item}</strong><span className={`dashboard-badge ${item.status}`}>{item.status}</span></div>
    <p>{item.why_it_matters}</p><small>Next: {item.next_action}</small><small>Clears when: {item.clears_when}</small>
    {item.pr_numbers.length > 0 && <small>Manager-reported PRs: {item.pr_numbers.map((number) => `#${number}`).join(', ')}</small>}
  </article>)}</div> : <p className="dashboard-muted">No associated manager work.</p>
}

function StageCard({ stage, queueAvailable }: { stage: DashboardSnapshot['roadmap']['stages'][number]; queueAvailable: boolean }) {
  const content = <>
    <p><strong>Purpose:</strong> {stage.purpose}</p>
    <p><strong>Next outcome:</strong> {stage.next_outcome === 'none' ? 'No upcoming outcome recorded' : stage.next_outcome}</p>
    <p>{stage.scope}</p>
    <small className="dashboard-muted">Roadmap status: {stage.status_detail}</small>
    <section className="dashboard-section" aria-label={`${stage.stage} active owner work`}>
      <h3>Active owner work</h3><OwnerWork items={stage.owner_work} />
    </section>
    <section className="dashboard-section" aria-label={`${stage.stage} manager queue`}>
      <h3>Manager queue</h3><QueueItems available={queueAvailable} items={stage.manager_queue} />
    </section>
  </>

  const heading = <div className="dashboard-card-heading"><div><p className="eyebrow">STAGE {stage.stage_id}</p><h2>{stage.stage}</h2></div>
    <span className={`dashboard-badge ${stage.stage_status}`}>{stageLabels[stage.stage_status] || 'Unknown'}</span></div>

  if (stage.status === 'complete') {
    return <details className="panel dashboard-stage dashboard-completed-stage">
      <summary><span className="dashboard-card-heading"><span><small className="eyebrow">STAGE {stage.stage_id}</small>
        <span role="heading" aria-level={2}>{stage.stage}</span></span>
        <span className={`dashboard-badge ${stage.stage_status}`}>{stageLabels[stage.stage_status] || 'Unknown'}</span></span></summary>
      {content}
    </details>
  }
  return <article className="panel dashboard-stage">{heading}{content}</article>
}

export default function StageDashboard({ snapshot }: { snapshot: DashboardSnapshot }) {
  const roadmap = snapshot.roadmap
  return <section className="manager-dashboard-content" aria-labelledby="stage-dashboard-title">
    <header className="dashboard-heading">
      <div><p className="eyebrow">SURVIVAL SIMULATOR · MANAGER BOARD</p><h1 id="stage-dashboard-title">Roadmap stages</h1></div>
      <p className="dashboard-source">{roadmap.source || 'Fetched origin/main unavailable'}{roadmap.revision ? ` · ${roadmap.revision.slice(0, 8)}` : ''}</p>
    </header>
    <section className="dashboard-summary" aria-label="Roadmap status counts">
      <strong>{roadmap.stages.length} stages</strong>
      {Object.entries(stageLabels).map(([key, label]) => <span key={key}>{roadmap.status_counts[key] ?? 'Unknown'} {label.toLowerCase()}</span>)}
    </section>
    <Warnings items={roadmap.warnings} />
    <Warnings items={snapshot.work_slices.warnings} />
    <Warnings items={snapshot.manager_queue.warnings} />
    {!snapshot.manager_queue.available && <p className="dashboard-empty" role="status">Manager queue unavailable. Queue associations and follow-through are unknown.</p>}
    {!roadmap.available && <p className="dashboard-empty" role="status">Roadmap source unavailable. Stage scope and status are unknown.</p>}
    {!snapshot.work_slices.available && <p className="dashboard-empty" role="status">Work-slice lifecycle register unavailable.</p>}
    <div className="dashboard-stage-list">{roadmap.stages.map((stage) => <StageCard key={stage.stage_id} stage={stage} queueAvailable={snapshot.manager_queue.available} />)}</div>
    {(roadmap.cross_stage_work.length > 0 || roadmap.cross_stage_queue.length > 0) && <section className="panel dashboard-cross-stage">
      <h2>Cross-stage work</h2>
      <OwnerWork items={roadmap.cross_stage_work} /><QueueItems available={snapshot.manager_queue.available} items={roadmap.cross_stage_queue} />
    </section>}
    {(roadmap.unassigned_work.length > 0 || roadmap.unassigned_queue.length > 0) && <section className="panel dashboard-cross-stage">
      <h2>Unassigned work</h2>
      <OwnerWork items={roadmap.unassigned_work} /><QueueItems available={snapshot.manager_queue.available} items={roadmap.unassigned_queue} />
    </section>}
  </section>
}
