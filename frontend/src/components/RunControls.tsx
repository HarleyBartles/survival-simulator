import type { Run } from '../types';

export default function RunControls({run, busy, workerAvailable, workerOnline, onAction}: {run: Run; busy: boolean; workerAvailable: boolean; workerOnline: boolean; onAction: (action: string) => void}) {
  const actions = run.status === 'ready' ? ['start', 'stop'] : run.status === 'running' ? ['pause', 'stop'] :
    run.status === 'paused' ? ['resume', 'stop'] : run.status === 'decision_failed' ? ['retry', 'stop'] : [];
  return <section aria-label="Run controls"><div className="controls">{actions.map(action =>
    <button key={action} disabled={busy || run.pause_requested || run.stop_requested || (['start', 'resume', 'retry'].includes(action) && !workerAvailable)} onClick={() => onAction(action)}>{action[0].toUpperCase() + action.slice(1)}</button>)}</div>
    {['ready', 'paused', 'decision_failed'].includes(run.status) && !workerAvailable && <p role="status">{workerOnline
      ? 'Start, resume and retry are disabled because the running worker does not support this snapshot version.'
      : 'Start, resume and retry are disabled because the simulation worker is offline.'}</p>}
    {run.pause_requested && <p>{workerAvailable ? 'Pausing after the current decisions finish.' : workerOnline
      ? 'Worker version mismatch. The pause request is recorded, but pending decisions cannot finish until the matching worker is running.'
      : 'Worker offline. The pause request is recorded, but pending decisions cannot finish until the simulation worker is online.'}</p>}
    {run.stop_requested && <p>{workerAvailable ? 'Stopping after the current decisions finish.' : workerOnline
      ? 'Worker version mismatch. The stop request is recorded, but pending decisions cannot finish until the matching worker is running.'
      : 'Worker offline. The stop request is recorded, but pending decisions cannot finish until the simulation worker is online.'}</p>}
    {run.error && <p role="alert">Decision {run.error.request_id}: {run.error.message} ({run.error.code})</p>}
  </section>;
}
