import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from './api';
import type { Connection, Location, PersonDetails, Run, SimEvent, SystemHealth } from './types';
import HotelView from './components/HotelView';
import HotelPlayback from './components/HotelPlayback';
import PersonDetail from './components/PersonDetail';
import RunControls from './components/RunControls';
import Timeline from './components/Timeline';
import RoadmapDashboard from './components/RoadmapDashboard';
import { formatElapsedTime, scenarioClock } from './clock';
import './style.css';

export default function App() {
  const [runs, setRuns] = useState<Run[]>([]);
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [locations, setLocations] = useState<Location[]>([]);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [events, setEvents] = useState<SimEvent[]>([]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [person, setPerson] = useState<PersonDetails | null>(null);
  const [seed, setSeed] = useState('17');
  const [message, setMessage] = useState('');
  const [kind, setKind] = useState('warning');
  const [forkSequence, setForkSequence] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const lastEventSequence = useRef(0);
  const apiWasUnavailable = useRef(true);
  const runId = run?.id;
  const workerAvailable = run?.worker?.available ?? health?.worker.available ?? false;
  const workerOnline = run?.worker?.online ?? health?.worker.online ?? false;
  const runIdRef = useRef(runId);
  const selectedRef = useRef(selected);
  runIdRef.current = runId;
  selectedRef.current = selected;

  function appendEvents(page: {events: SimEvent[]; next_cursor: number | null}) {
    setEvents(previous => {
      const byId = new Map(previous.map(event => [event.id, event]));
      page.events.forEach(event => byId.set(event.id, event));
      return Array.from(byId.values()).sort((a, b) => Number(a.id.slice(6)) - Number(b.id.slice(6)));
    });
    for (const event of page.events) lastEventSequence.current = Math.max(lastEventSequence.current, Number(event.id.slice(6)));
    setCursor(page.next_cursor);
  }

  const refreshRuns = useCallback(async () => setRuns((await api.list()).runs), []);
  useEffect(() => { refreshRuns().catch(reason => setError(String(reason.message))); }, [refreshRuns]);
  useEffect(() => {
    let active = true;
    const refresh = async () => {
      try {
        const current = await api.health();
        if (active) {
          setHealth(current);
          if (apiWasUnavailable.current) refreshRuns().catch(() => undefined);
          apiWasUnavailable.current = false;
        }
      } catch {
        if (active) {
          setHealth(null);
          apiWasUnavailable.current = true;
        }
      }
    };
    refresh();
    const timer = window.setInterval(refresh, 3000);
    return () => { active = false; window.clearInterval(timer); };
  }, [refreshRuns]);
  useEffect(() => {
    if (!runId) return;
    let active = true;
    const refresh = async () => {
      try {
        const [current, hotel, timeline] = await Promise.all([api.run(runId), api.locations(runId), api.events(runId, lastEventSequence.current || undefined)]);
        if (!active) return;
        setRun(current); setLocations(hotel.locations); setConnections(hotel.connections); appendEvents(timeline);
      } catch (reason) { if (active) setError(reason instanceof Error ? reason.message : 'Could not load run'); }
    };
    refresh();
    const timer = window.setInterval(refresh, 3000);
    return () => { active = false; window.clearInterval(timer); };
  }, [runId]);
  useEffect(() => {
    if (!runId || !selected) { setPerson(null); return; }
    let active = true;
    api.person(runId, selected).then(value => {
      if (active) setPerson(previous => {
        if (!previous || previous.person.id !== value.person.id || previous.decisions.length <= 50) return value;
        const unique = new Map([...previous.decisions, ...value.decisions].map(decision => [decision.request_id, decision]));
        return {...value, decisions: Array.from(unique.values()).sort((left, right) => right.moment_sequence - left.moment_sequence),
          next_decision_cursor: previous.next_decision_cursor};
      });
    })
      .catch(reason => { if (active) setError(reason instanceof Error ? reason.message : 'Could not load person'); });
    return () => { active = false; };
  }, [runId, selected, run?.time]);

  async function perform(work: () => Promise<void>) {
    setBusy(true); setError('');
    try { await work(); } catch (reason) { setError(reason instanceof Error ? reason.message : 'Request failed'); }
    finally { setBusy(false); }
  }
  function chooseRun(next: Run) { lastEventSequence.current = 0; setCursor(null); setSelected(null); setLocations([]); setConnections([]); setEvents([]); setRun(next); setForkSequence(''); }
  async function create() {
    const value = Number(seed);
    if (!Number.isSafeInteger(value)) throw new Error('Enter a whole number seed');
    chooseRun(await api.create(value)); await refreshRuns();
  }
  async function control(action: string) { if (runId) { setRun(await api.control(runId, action)); await refreshRuns(); } }
  async function announce() {
    if (runId) {
      await api.announce(runId, kind, message);
      setMessage('');
      setRun(await api.run(runId));
      if (selected) setPerson(await api.person(runId, selected));
    }
  }
  async function fork() {
    if (!runId || !run || run.last_moment === null) return;
    const sequence = forkSequence === '' ? run.last_moment : Number(forkSequence);
    if (!Number.isInteger(sequence) || sequence < 0) throw new Error('Enter a committed moment number');
    chooseRun(await api.fork(runId, sequence)); await refreshRuns();
  }
  async function moreEvents() {
    if (!runId || cursor === null) return;
    const page = await api.events(runId, cursor);
    appendEvents(page);
  }

  async function loadEarlierDecisions() {
    if (!runId || !selected || !person || person.next_decision_cursor === null) return;
    const requestedRunId = runId;
    const requestedPersonId = selected;
    const older = await api.person(requestedRunId, requestedPersonId, person.next_decision_cursor);
    if (runIdRef.current !== requestedRunId || selectedRef.current !== requestedPersonId) return;
    setPerson(previous => {
      if (!previous || previous.person.id !== requestedPersonId) return previous;
      const unique = new Map([...previous.decisions, ...older.decisions].map(decision => [decision.request_id, decision]));
      return {...previous, decisions: Array.from(unique.values()).sort((left, right) => right.moment_sequence - left.moment_sequence),
        next_decision_cursor: older.next_decision_cursor};
    });
  }

  return <main>
    <header><h1>Survival simulator</h1><p>Hotel outbreak</p></header>
    <RoadmapDashboard />
    <section className={`system-status ${health?.worker.available ? 'available' : 'unavailable'}`} role="status" aria-live="polite">
      <strong>{health?.worker.available ? 'Simulation services ready' : health?.worker.online ? 'Simulation worker version mismatch' : 'Simulation worker offline'}</strong>
      <span>{health?.worker.available
        ? health.worker.state === 'working' ? 'The worker is processing decisions.' : 'The API, database and worker are available.'
        : health?.worker.online ? `The worker supports snapshot versions ${health.worker.supported_snapshot_versions.join(', ')}, while this API creates version ${health.worker.required_version}. Restart the worker from the same backend checkout.`
          : health ? 'The API and database are responding, but runs cannot start or advance until the worker is running.'
          : 'The API or database is unavailable, so runs cannot start or advance.'}</span>
      {!health?.worker.available && <small>Start the worker with <code>python manage.py simulation_worker</code> from the backend folder.</small>}
    </section>
    {error && <div role="alert" className="error">{error}</div>}
    <section className="setup"><label>Seed <input type="number" value={seed} onChange={event => setSeed(event.target.value)} /></label>
      <button disabled={busy || Boolean(health?.worker.online && !health.worker.compatible)} onClick={() => perform(create)}>Create run</button>
      <label>Previous runs <select value={runId ?? ''} onChange={event => { const selectedRun = runs.find(item => item.id === event.target.value); if (selectedRun) chooseRun(selectedRun); }}>
        <option value="">Select a run</option>{runs.map(item => <option key={item.id} value={item.id}>{item.id.slice(0, 8)} - {item.status}</option>)}
      </select></label></section>
    {!run ? <p>Create a run or select a previous one to begin.</p> : <>
      <section className="overview"><div><h2>{scenarioClock(run.start_time_seconds, run.time)}</h2><p>Elapsed: {formatElapsedTime(run.time)}</p><p>Status: <strong>{run.status.replaceAll('_', ' ')}</strong></p></div>
        <RunControls run={run} busy={busy} workerAvailable={workerAvailable} workerOnline={workerOnline} onAction={action => perform(() => control(action))} />
        {run.decision_phase && <p>Decision phase: {run.decision_phase.replaceAll('_', ' ')}
          {run.pending_decisions ? ` · ${run.pending_decisions} pending` : ''}
          {run.answered_decisions ? ` · ${run.answered_decisions} saved` : ''}</p>}
        <dl>{Object.entries(run.summary).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>
        <p>Food: {run.resources.food} | Water: {run.resources.water_litres} L | Power: {run.resources.power ? 'on' : 'off'}</p></section>
      <details className="run-diagnostics"><summary>Recent simulation progress</summary>
        <p>Each row is a committed boundary. Wall time measures processing; game time measures simulation progress.</p>
        <ol>{(run.recent_boundaries ?? []).map(item => <li key={item.sequence}>
          {scenarioClock(run.start_time_seconds, item.game_time)}: +{formatElapsedTime(item.game_seconds)} game time,
          {' '}{item.wall_seconds === null ? 'wall time pending' : `${item.wall_seconds.toFixed(2)}s wall time`},
          {' '}{item.decision_count} decisions
        </li>)}</ol>
        {Boolean(run.repeated_short_waits?.length) && <><h3>Repeated short waits</h3><ul>{run.repeated_short_waits?.map((item, index) =>
          <li key={`${item.person_id}-${item.time}-${index}`}>{item.person_name} at {scenarioClock(run.start_time_seconds, item.time)}: {item.reason}, {item.duration_seconds}s</li>)}</ul></>}
        {run.recent_wait_reviews?.[0] && <p>Most recent wait review: {run.recent_wait_reviews[0].person_name} at {scenarioClock(run.start_time_seconds, run.recent_wait_reviews[0].time)} ({run.recent_wait_reviews[0].duration_seconds}s).</p>}
      </details>
      {run.status === 'paused' && <section className="intervention"><h2>Intervene</h2>
        <label>Message type <select value={kind} onChange={event => setKind(event.target.value)}><option value="warning">Warning</option><option value="observation">Observation</option><option value="request">Request</option><option value="intention">Intention</option></select></label>
        <label>Announcement <textarea value={message} maxLength={1000} onChange={event => setMessage(event.target.value)} /></label>
        <button disabled={busy || !message.trim()} onClick={() => perform(announce)}>Send announcement</button></section>}
      {run.last_moment !== null && <section className="fork"><label>Fork at moment <input type="number" min="0" max={run.last_moment} placeholder={String(run.last_moment)} value={forkSequence} onChange={event => setForkSequence(event.target.value)} /></label>
        <button disabled={busy} onClick={() => perform(fork)}>Fork run</button><small>Leave blank for the latest committed moment.</small></section>}
      <HotelPlayback runId={run.id} lastMoment={run.last_moment}
        openMomentSequence={run.open_moment_sequence ?? null} />
      <div className="layout"><HotelView locations={locations} connections={connections} selectPerson={setSelected} />
        {person ? <PersonDetail details={person} close={() => setSelected(null)} onLoadEarlier={() => perform(loadEarlierDecisions)} /> :
          <Timeline events={events} startTimeSeconds={run.start_time_seconds} more={cursor === null ? undefined : () => perform(moreEvents)}
            people={new Map(locations.flatMap(location => location.occupants.map(occupant => [occupant.id, occupant.name] as const)))}
            selectPerson={setSelected} />}</div>
    </>}
  </main>;
}
