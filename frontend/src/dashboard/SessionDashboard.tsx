import type { DashboardQueueItem, DashboardSnapshot, DashboardWarning } from './dashboardTypes'

function Warnings({ items = [] }: { items?: DashboardWarning[] }) {
  if (!items.length) return null
  return <ul className="dashboard-warnings">{items.map((warning, index) => <li key={`${warning.code}-${index}`}>{warning.message}</li>)}</ul>
}

function QueueItems({ items, title = 'Session Manager queue', available = true }: { items: DashboardQueueItem[]; title?: string; available?: boolean }) {
  return <section className="panel dashboard-section" aria-label={title}>
    <div className="dashboard-card-heading"><h2>{title}</h2><span>{available ? `${items.length} items` : 'Unavailable'}</span></div>
    {!available ? <p className="dashboard-muted" role="status">Manager queue unavailable. Follow-through is unknown.</p>
      : items.length === 0 ? <p className="dashboard-muted">No manager follow-through recorded.</p>
      : <div className="dashboard-queue">{items.map((item, index) => <article className="dashboard-slice" key={`${item.work_item}-${index}`}>
        <div className="dashboard-card-heading"><strong>{item.work_item}</strong><span className={`dashboard-badge ${item.status}`}>{item.status}</span></div>
        <p>{item.why_it_matters}</p><small>Next: {item.next_action}</small><small>Clears when: {item.clears_when}</small>
        <small>Stage association: {item.stage_id || 'Unassigned'}{item.pr_numbers.length ? ` · PR ${item.pr_numbers.map((number) => `#${number}`).join(', ')}` : ''}</small>
      </article>)}</div>}
  </section>
}

function Questions({ source }: { source: DashboardSnapshot['design_questions'] }) {
  return <section className="panel dashboard-section" aria-labelledby="design-questions-title">
    <div className="dashboard-card-heading"><h2 id="design-questions-title">Open design questions</h2>
      <span>{source.available ? `${source.items.length} open` : 'Unavailable'}</span></div>
    <Warnings items={source.warnings} />
    {!source.available ? <p className="dashboard-muted">Open questions are unavailable.</p> : source.items.length === 0
      ? <p className="dashboard-muted">No unanswered design questions.</p>
      : <div className="dashboard-questions">{source.items.map((item, index) => <article className="dashboard-slice" key={`${item.question}-${index}`}>
        <p>{item.question}</p><small>{item.details}</small><small><strong>Consequence:</strong> {item.consequence}</small>
        <small><strong>Recommendation:</strong> {item.recommendation}</small>
      </article>)}</div>}
  </section>
}

function OwnerCard({ session }: { session: DashboardSnapshot['sessions']['items'][number] }) {
  return <article className="panel dashboard-session" aria-label={`${session.session} owner report`}>
    <div className="dashboard-card-heading"><h2>{session.session}</h2><span className={`dashboard-badge ${session.session_status}`}>{session.session_status.replaceAll('_', ' ')}</span></div>
    {session.legacy_card && <p className="dashboard-muted">Legacy card - status not reported</p>}
    <dl className="dashboard-session-details">
      <div><dt>Goal status</dt><dd>{session.goal_status}</dd></div>
      <div><dt>Goal</dt><dd>{session.goal}</dd></div>
      <div><dt>Current work</dt><dd>{session.current_work}</dd></div>
      <div><dt>Next action</dt><dd>{session.next_action}</dd></div>
      <div><dt>Stage / slice</dt><dd>{session.stage_id || 'None'} / {session.slice_id || 'None'}</dd></div>
      <div><dt>Branch</dt><dd>{session.branch}</dd></div>
      <div><dt>Worktree</dt><dd>{session.worktree}</dd></div>
      <div><dt>Owner-reported PR</dt><dd>{session.pr || 'None'}</dd></div>
      {session.pr && <div><dt>PR refs</dt><dd>base {session.pr_base || 'unknown'} · head {session.pr_head || 'unknown'}</dd></div>}
      <div><dt>Blocker</dt><dd>{session.blocker}</dd></div>
      <div><dt>Clears when</dt><dd>{session.clears_when}</dd></div>
      <div><dt>Notes</dt><dd>{session.notes}</dd></div>
      <div><dt>Owner verified at (UTC)</dt><dd>{session.verified_at || 'Not reported'}</dd></div>
    </dl>
    {session.pr && <small className="dashboard-muted">PR details are owner-reported. Verify GitHub live before consequential action.</small>}
  </article>
}

export default function SessionDashboard({ snapshot }: { snapshot: DashboardSnapshot }) {
  const sessions = snapshot.sessions
  return <section className="manager-dashboard-content" aria-labelledby="session-dashboard-title">
    <header className="dashboard-heading"><div><p className="eyebrow">LIVE OWNERSHIP</p><h1 id="session-dashboard-title">Current sessions</h1></div>
      <p className="dashboard-source">Latest owner verification {sessions.freshness || 'unavailable'}</p></header>
    {sessions.summary && <p className="dashboard-summary">{sessions.summary}</p>}
    <Warnings items={sessions.warnings} />
    {!sessions.available && <p className="dashboard-empty" role="status">Session roster or cards unavailable. Owner status is unknown.</p>}
    <div className="dashboard-session-list">{sessions.items.map((session) => <OwnerCard key={session.session} session={session} />)}</div>
    <QueueItems available={snapshot.manager_queue.available} items={snapshot.manager_queue.items.filter((item) => item.stage_id !== null)} />
    {snapshot.manager_queue.available && snapshot.manager_queue.unassigned.length > 0 && <QueueItems title="Unassigned manager work" items={snapshot.manager_queue.unassigned} />}
    <Warnings items={snapshot.manager_queue.warnings} />
    {snapshot.manager_queue.completed.length > 0 && <details className="dashboard-completed">
      <summary>Completed manager work ({snapshot.manager_queue.completed.length})</summary>
      <ul>{snapshot.manager_queue.completed.map((item, index) => <li key={`${item.work_item}-${index}`}><strong>{item.work_item}</strong> · {item.verified_at}</li>)}</ul>
    </details>}
    {snapshot.manager_queue.freshness && <small className="dashboard-muted">Queue updated {snapshot.manager_queue.freshness}</small>}
    <details className="panel dashboard-section dashboard-lifecycle">
      <summary>Work-slice lifecycle and dependencies</summary>
      <Warnings items={snapshot.work_slices.warnings} />
      {!snapshot.work_slices.available ? <p className="dashboard-muted">Lifecycle register unavailable.</p>
        : <div className="dashboard-table-wrap"><table><thead><tr><th>Slice</th><th>Stage</th><th>Work</th><th>Status</th><th>Dependency / clears when</th><th>Evidence</th><th>Verified at (UTC)</th></tr></thead>
          <tbody>{snapshot.work_slices.items.map((slice) => <tr key={slice.slice_id}><td>{slice.slice_id}</td><td>{slice.stage}</td><td>{slice.sub_slice}</td><td>{slice.lifecycle_status}</td><td>{slice.dependency}</td><td>{slice.evidence}</td><td>{slice.verified_at}</td></tr>)}</tbody>
        </table></div>}
    </details>
    <Questions source={snapshot.design_questions} />
  </section>
}
