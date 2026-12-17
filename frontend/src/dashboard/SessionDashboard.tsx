import type { DashboardSnapshot, DashboardWarning } from './dashboardTypes'

function Warnings({ items = [] }: { items?: DashboardWarning[] }) {
  if (!items.length) return null
  return <ul className="dashboard-warnings">{items.map((warning, index) => <li key={`${warning.code}-${index}`}>{warning.message}</li>)}</ul>
}

function Queue({ queue }: { queue: DashboardSnapshot['manager_queue'] }) {
  return <section className="panel dashboard-section" aria-labelledby="manager-queue-title">
    <div className="dashboard-card-heading"><h2 id="manager-queue-title">Session Manager queue</h2>
      <span>{queue.available ? `${queue.items.length} open` : 'Unavailable'}</span></div>
    {queue.available && <div className="dashboard-counts" aria-label="Manager queue counts">
      {['active', 'blocked', 'queued', 'done'].map((status) => <span key={status}>
        {queue.status_counts?.[status] ?? 'Unknown'} {status}
      </span>)}
    </div>}
    <Warnings items={queue.warnings} />
    {!queue.available ? <p className="dashboard-muted">Manager queue status is unknown.</p> : queue.items.length === 0
      ? <p className="dashboard-muted">No queued manager work</p>
      : <div className="dashboard-queue">{queue.items.map((item, index) => <article className="dashboard-slice" key={`${item.work_item}-${index}`}>
        <div className="dashboard-card-heading"><strong>{item.work_item}</strong><span className={`dashboard-badge ${item.status}`}>{item.status}</span></div>
        <p>{item.why_it_matters}</p><small>Next: {item.next_action}</small><small>Clears when: {item.clears_when}</small>
      </article>)}</div>}
    {queue.available && queue.completed.length > 0 && <details className="dashboard-completed">
      <summary>Completed manager work ({queue.completed.length})</summary>
      <ul>{queue.completed.map((item, index) => <li key={`${item.work_item}-${index}`}><strong>{item.work_item}</strong> · {item.verified_at}</li>)}</ul>
    </details>}
    {queue.freshness && <small className="dashboard-muted">Queue updated {queue.freshness}</small>}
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

export default function SessionDashboard({ snapshot }: { snapshot: DashboardSnapshot }) {
  const sessions = snapshot.sessions
  return <section className="manager-dashboard-content" aria-labelledby="session-dashboard-title">
    <header className="dashboard-heading"><div><p className="eyebrow">LIVE OWNERSHIP</p><h1 id="session-dashboard-title">Current sessions</h1></div>
      <p className="dashboard-source">{sessions.freshness ? `Latest assignment update ${sessions.freshness}` : 'Session freshness unavailable'}</p></header>
    {sessions.summary && <p className="dashboard-summary">{sessions.summary}</p>}
    <Warnings items={sessions.warnings} />
    {!sessions.available && <p className="dashboard-empty" role="status">Session roster or cards unavailable. Owner status is unknown.</p>}
    <div className="dashboard-session-list">{sessions.items.map((session) => <article className="panel dashboard-session" key={session.session}>
      <div className="dashboard-card-heading"><h2>{session.session}</h2><span className={`dashboard-badge ${session.status}`}>{session.status.replaceAll('_', ' ')}</span></div>
      <p>{session.focus}</p>{session.verified_at && <small className="dashboard-muted">Verified {session.verified_at}</small>}
    </article>)}</div>
    <Queue queue={snapshot.manager_queue} />
    <Questions source={snapshot.design_questions} />
  </section>
}
