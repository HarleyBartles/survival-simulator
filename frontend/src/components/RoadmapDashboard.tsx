import {useCallback, useEffect, useState} from 'react';
import {api, type RoadmapProgress} from '../api';

function Progress({done,total}:{done:number;total:number}) {
  const percent=total ? Math.round(done/total*100) : 0;
  return <div className="roadmap-progress"><progress value={done} max={total || 1}/><strong>{done} / {total}</strong><span>{percent}%</span></div>;
}

export default function RoadmapDashboard() {
  const [data,setData]=useState<RoadmapProgress|null>(null);
  const [error,setError]=useState('');
  const [updated,setUpdated]=useState<Date|null>(null);
  const refresh=useCallback(async()=>{
    try { setData(await api.roadmapProgress()); setError(''); setUpdated(new Date()); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Could not read roadmap progress'); }
  },[]);
  useEffect(()=>{refresh(); const timer=window.setInterval(refresh,5000); return()=>window.clearInterval(timer);},[refresh]);
  return <section className="roadmap-dashboard" aria-labelledby="roadmap-title">
    <div className="roadmap-heading"><div><p className="eyebrow">PEOPLE, ROUTINES AND HISTORY</p><h2 id="roadmap-title">Roadmap progress</h2></div>
      <button onClick={refresh}>Refresh</button></div>
    {error&&<p role="alert">Roadmap status unavailable: {error}</p>}
    {data&&<>
      <div className="roadmap-totals"><div><span>Plans completed</span><Progress done={data.plan_complete} total={data.plan_total}/></div>
        <div><span>Plan tasks completed</span><Progress done={data.task_complete} total={data.task_total}/></div></div>
      <ol className="roadmap-list">{data.plans.map(plan=><li key={plan.id}>
        <div className="roadmap-plan-title"><strong>{plan.id} · {plan.title}</strong><span>{plan.status.replaceAll('_',' ')}</span></div>
        {plan.path&&plan.task_total>0&&<Progress done={plan.task_complete} total={plan.task_total}/>}
        {plan.path&&plan.task_total===0&&<small>Plan saved; task checklist has no items yet.</small>}
        {(plan.missing_paths??[]).length>0&&<small>Missing plan file(s): {plan.missing_paths?.join(', ')}</small>}
      </li>)}</ol>
      <small>Counts come from roadmap statuses and plan checkboxes. Updated {updated?.toLocaleTimeString()}.</small>
    </>}
  </section>;
}
