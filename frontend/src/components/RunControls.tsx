import type { Run } from '../types';

export default function RunControls({run, busy, onAction}: {run: Run; busy: boolean; onAction: (action: string) => void}) {
  const actions = run.status === 'ready' ? ['start', 'stop'] : run.status === 'running' ? ['pause', 'stop'] :
    run.status === 'paused' ? ['resume', 'stop'] : run.status === 'decision_failed' ? ['retry', 'stop'] : [];
  return <section aria-label="Run controls"><div className="controls">{actions.map(action =>
    <button key={action} disabled={busy || run.pause_requested || run.stop_requested} onClick={() => onAction(action)}>{action[0].toUpperCase() + action.slice(1)}</button>)}</div>
    {run.pause_requested && <p>Pausing after the current decisions finish.</p>}
    {run.stop_requested && <p>Stopping after the current decisions finish.</p>}
    {run.error && <p role="alert">Decision {run.error.request_id}: {run.error.message} ({run.error.code})</p>}
  </section>;
}
