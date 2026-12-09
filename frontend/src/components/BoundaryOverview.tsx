import {useEffect, useRef, useState} from 'react';
import {formatElapsedTime, scenarioClockWithSeconds} from '../clock';

type Participant = {person_id:string; person_name:string; request_id:string};
type EventRow = {id:string; time:number; kind:string; actors:string[]; location:string|null;
  observed_by:string[]; recipients:string[]; causal_ids:Record<string,string>; data:Record<string,unknown>};
type Summary = {sequence:number; time:number; boundary_status:'open'|'committed'; elapsed_simulated_seconds:number; processing_seconds:number|null;
  decision_count:number; decision_groups:{reason:string; count:number; people:Participant[]}[];
  observations:{event_id:string; person_id:string; person_name:string; role:string;
    decision_wakeup:boolean; decision_request_ids:string[]}[]; events:EventRow[]};
type Trace = {sequence:number; time:number; person_id:string; boundary_status:'open'|'committed';
  decision:{request_id:string; status:string; request:{context:Record<string,unknown>; options:{id:string;label:string}[]};
    answer:{option_id:string}|null; failure:{code:string;message:string;attempts:number}|null}|null;
  before:Record<string,unknown>; after:Record<string,unknown>;
  before_tasks:Record<string,unknown>[]; after_tasks:Record<string,unknown>[];
  before_offers:Record<string,unknown>[]; after_offers:Record<string,unknown>[];
  observations:Record<string,unknown>[]; events:{id:string;time:number;kind:string;causal_relation:string;actors:string[];
    location:string|null;data:Record<string,unknown>}[]};

export default function BoundaryOverview({runId, sequence, startTime, names, onSelectPerson, boundaryLabel}: {
  runId:string; sequence:number; startTime:number; names:Map<string,string>; onSelectPerson:(id:string)=>void;
  boundaryLabel?:string;
}) {
  const [summary,setSummary]=useState<Summary|null>(null);
  const [trace,setTrace]=useState<Trace|null>(null);
  const [selectedPerson,setSelectedPerson]=useState('');
  const [error,setError]=useState('');
  const traceRequest=useRef(0);

  useEffect(()=>{
    let active=true;
    traceRequest.current+=1;
    setSummary(null); setTrace(null); setSelectedPerson(''); setError('');
    if(sequence<0) return;
    fetch(`/api/runs/${encodeURIComponent(runId)}/boundaries/${sequence}/`)
      .then(async response=>{if(!response.ok) throw new Error(response.status===409?'This boundary is still open or has no committed checkpoint':'Boundary trace is unavailable'); return response.json() as Promise<Summary>;})
      .then(data=>{if(active)setSummary(data);})
      .catch(reason=>{if(active)setError(reason.message);});
    return()=>{active=false;};
  },[runId,sequence]);

  async function selectTrace(personId:string) {
    const requestNumber=++traceRequest.current;
    const requestedRun=runId;
    const requestedSequence=sequence;
    setSelectedPerson(personId); setTrace(null); setError(''); onSelectPerson(personId);
    try {
      const response=await fetch(`/api/runs/${encodeURIComponent(requestedRun)}/boundaries/${requestedSequence}/people/${encodeURIComponent(personId)}/`);
      if(!response.ok) throw new Error(response.status===409?'This boundary is still open or has no committed checkpoint':'Person trace is unavailable');
      const result=await response.json() as Trace;
      if(requestNumber===traceRequest.current && requestedRun===runId && requestedSequence===sequence
          && result.person_id===personId && result.sequence===requestedSequence) setTrace(result);
    } catch(reason) {
      if(requestNumber===traceRequest.current && requestedRun===runId && requestedSequence===sequence)
        setError(reason instanceof Error ? reason.message : 'Person trace is unavailable');
    }
  }

  if(sequence<0) return <section className="boundary-overview"><h3>Boundary trace</h3><p>The initial state has no completed boundary to inspect.</p></section>;
  return <section className="boundary-overview" aria-label="Boundary trace">
    <h3>{boundaryLabel??`Boundary ${sequence+1}`}</h3>
    {error&&<p role="alert">{error}</p>}
    {summary&&<>
      <p>{scenarioClockWithSeconds(startTime,summary.time)} · +{formatElapsedTime(summary.elapsed_simulated_seconds)} game time · {summary.processing_seconds===null?(summary.boundary_status==='open'?'open, processing in progress':'processing pending'):`${summary.processing_seconds.toFixed(2)}s wall time`}</p>
      <p>{summary.decision_count} decision packets</p>
      <div className="boundary-groups"><h4>Decisions by reason</h4>
        {summary.decision_groups.length===0?<p>No decisions at this boundary.</p>:summary.decision_groups.map(group=><div key={group.reason}>
          <strong>{group.reason.replaceAll('_',' ')} ({group.count})</strong>
          <ul>{group.people.map(person=><li key={person.request_id}><button onClick={()=>selectTrace(person.person_id)}>{person.person_name}</button> <small>{person.request_id}</small></li>)}</ul>
        </div>)}
      </div>
      <div className="boundary-observations"><h4>Observations</h4>
        {summary.observations.length===0?<p>No recorded observers or recipients.</p>:<ul>{summary.observations.map(item=><li key={`${item.event_id}-${item.person_id}`}>
          <button onClick={()=>selectTrace(item.person_id)}>{item.person_name}</button> observed {item.event_id}{item.decision_wakeup?' · triggered a decision':item.decision_request_ids.length?' · included in a later decision packet':' · passive observation'}
        </li>)}</ul>}
      </div>
      <div className="boundary-events"><h4>Events and outcomes</h4>
        {summary.events.length===0?<p>No events recorded.</p>:<ol>{summary.events.map(event=><li key={event.id}>
          <strong>{event.kind.replaceAll('_',' ')}</strong> · {event.location?.replaceAll('_',' ')??'no location'}
          <p>Actors: {event.actors.map(id=><button key={id} onClick={()=>selectTrace(id)}>{names.get(id)??id}</button>)}</p>
          <p>Observed by: {event.observed_by.map(id=><button key={id} onClick={()=>selectTrace(id)}>{names.get(id)??id}</button>)}</p>
          <small>{Object.keys(event.causal_ids).length?JSON.stringify(event.causal_ids):'No direct causal ID recorded'}</small>
        </li>)}</ol>}
      </div>
    </>}
    {selectedPerson&&<div className="person-boundary-trace"><h4>{names.get(selectedPerson)??selectedPerson} · person trace</h4>
      {(!trace||trace.person_id!==selectedPerson)&&!error&&<p>Loading this person's frozen decision and outcomes…</p>}
      {trace&&trace.person_id===selectedPerson&&<>
        {trace.decision?<><p>Decision {trace.decision.status}: {trace.decision.answer?.option_id??'no answer recorded'}</p>
          {trace.decision.failure&&<p>Recorded provider failure: {trace.decision.failure.code} · {trace.decision.failure.attempts} attempts · {trace.decision.failure.message}</p>}
          <details><summary>Frozen context and offered choices</summary><pre>{JSON.stringify(trace.decision.request.context,null,2)}</pre><ul>{trace.decision.request.options.map(option=><li key={option.id}>{option.label} ({option.id})</li>)}</ul></details>
        </>:<p>No decision packet for this person at this boundary.</p>}
        {((trace.before_tasks?.length??0)+(trace.after_tasks?.length??0))>0&&<>
          <h4>Related work tasks</h4>
          <ul>{[...(trace.before_tasks??[]).map(task=>({...task,trace_state:'before'})),
            ...(trace.after_tasks??[]).map(task=>({...task,trace_state:'after'}))].map((rawTask,index)=>{
              const task=rawTask as Record<string,unknown>&{trace_state:string};
              return <li key={`${String(task.id)}-${task.trace_state}-${index}`}>
              {String(task.trace_state)} · {String(task.purpose??task.type??'work')} · {String(task.status)} · task {String(task.id)}
              {Boolean(task.location_id||task.room_id)&&` · ${String(task.location_id??task.room_id).replaceAll('_',' ')}`}
              {Boolean(task.result)&&` · result ${JSON.stringify(task.result)}`}
            </li>})}</ul>
        </>}
        {((trace.before_offers?.length??0)+(trace.after_offers?.length??0))>0&&<>
          <h4>Related staff task offers</h4>
          <ul>{[...(trace.before_offers??[]).map(offer=>({...offer,trace_state:'before'})),
            ...(trace.after_offers??[]).map(offer=>({...offer,trace_state:'after'}))].map((rawOffer,index)=>{
              const offer=rawOffer as Record<string,unknown>&{trace_state:string};
              return <li key={`${String(offer.id)}-${offer.trace_state}-${index}`}>
              {String(offer.trace_state)} · {String(offer.status)} · offer {String(offer.id)} · task {String(offer.task_id)}
            </li>})}</ul>
        </>}
        {trace.events.length>0&&<details><summary>Linked task and outcome events ({trace.events.length})</summary>
          <ol>{trace.events.map((event,index)=><li key={`${event.id}-${index}`}>
            {event.causal_relation.replaceAll('_',' ')} · {event.kind.replaceAll('_',' ')} · {String(event.id)}
            {typeof event.data.task_id==='string'&&` · task ${event.data.task_id}`}
            {typeof event.data.offer_id==='string'&&` · offer ${event.data.offer_id}`}
            {typeof event.data.reason==='string'&&` · ${event.data.reason.replaceAll('_',' ')}`}
          </li>)}</ol>
        </details>}
        <details><summary>{trace.boundary_status==='open'?'Frozen pre-decision state (no post-commit checkpoint yet)':'Frozen pre-decision snapshot and post-commit checkpoint'}</summary><pre>{JSON.stringify({before:trace.before,after:trace.after,before_tasks:trace.before_tasks,after_tasks:trace.after_tasks,before_offers:trace.before_offers,after_offers:trace.after_offers,observations:trace.observations,events:trace.events},null,2)}</pre></details>
      </>}
    </div>}
  </section>;
}
