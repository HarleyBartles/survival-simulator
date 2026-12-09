// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import {act, cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import BoundaryOverview from './components/BoundaryOverview';

afterEach(()=>{cleanup();vi.unstubAllGlobals();});

test('shows recorded wakeups separately from passive observations and expands the selected person trace', async()=>{
  const fetchMock=vi.fn(async(url:string)=>{
    if(url.endsWith('/people/person_1/')) return new Response(JSON.stringify({
      person_id:'person_1',sequence:0,time:40,
      decision:{request_id:'0:person_1',status:'answered',
        request:{context:{panic:0.4},options:[{id:'hide',label:'Hide'}]},answer:{option_id:'hide'}},
      before:{location:'bedroom_1'},after:{location:'lobby'},observations:[],events:[]
    }),{status:200});
    return new Response(JSON.stringify({sequence:0,time:40,elapsed_simulated_seconds:40,
      processing_seconds:2.25,decision_count:1,
      decision_groups:[{reason:'perceived_event',count:1,people:[{person_id:'person_1',
        person_name:'Carlos Vega',request_id:'0:person_1'}]}],
      observations:[{event_id:'event-1',person_id:'person_1',person_name:'Carlos Vega',
        role:'observer',decision_wakeup:true,decision_request_ids:['0:person_1']},
        {event_id:'event-2',person_id:'person_2',person_name:'Maya Chen',role:'observer',
          decision_wakeup:false,decision_request_ids:[]}],
      events:[{id:'event-1',time:40,kind:'travel_started',actors:['person_2'],location:'lobby',
        observed_by:['person_1'],recipients:[],causal_ids:{},data:{}}]
    }),{status:200});
  });
  vi.stubGlobal('fetch',fetchMock);
  const select=vi.fn();
  render(<BoundaryOverview runId="run-1" sequence={0} startTime={64800}
    names={new Map([['person_1','Carlos Vega'],['person_2','Maya Chen']])} onSelectPerson={select}/>);

  expect(await screen.findByText(/triggered a decision/)).toBeInTheDocument();
  expect(screen.getByText(/passive observation/)).toBeInTheDocument();
  expect(screen.getByText(/2\.25s wall time/)).toBeInTheDocument();
  fireEvent.click(screen.getAllByRole('button',{name:'Carlos Vega'})[0]);
  expect(await screen.findByText('Decision answered: hide')).toBeInTheDocument();
  expect(screen.getByText('Hide (hide)')).toBeInTheDocument();
  expect(select).toHaveBeenCalledWith('person_1');
  await waitFor(()=>expect(fetchMock).toHaveBeenCalledWith('/api/runs/run-1/boundaries/0/people/person_1/'));
});

test('shows a provider failure only when the person trace contains recorded failure evidence',async()=>{
  vi.stubGlobal('fetch',vi.fn(async(url:string)=>new Response(JSON.stringify(url.includes('/people/')?{
    person_id:'person_1',sequence:0,time:20,
    decision:{request_id:'0:person_1',status:'failed',request:{context:{},options:[]},answer:null,
      failure:{code:'provider_error',message:'Provider request failed',attempts:3}},
    before:{location:'reception'},after:null,before_tasks:[],after_tasks:[],observations:[],events:[]
  }:{sequence:0,time:20,boundary_status:'committed',elapsed_simulated_seconds:20,processing_seconds:null,decision_count:1,
    decision_groups:[{reason:'scheduled_review',count:1,people:[{person_id:'person_1',person_name:'Carlos Vega',request_id:'0:person_1'}]}],
    observations:[],events:[]}),{status:200})));
  render(<BoundaryOverview runId="run-2" sequence={0} startTime={64800} names={new Map()} onSelectPerson={()=>{}}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Carlos Vega'}));
  expect(await screen.findByText(/Recorded provider failure: provider_error · 3 attempts/)).toBeInTheDocument();
});

function deferred<T>() {
  let resolve!:(value:T)=>void;
  const promise=new Promise<T>(done=>{resolve=done;});
  return {promise,resolve};
}

function response(data:unknown) { return new Response(JSON.stringify(data),{status:200}); }

function summary(status:'open'|'committed'='committed') { return {
  sequence:0,time:20,boundary_status:status,elapsed_simulated_seconds:20,processing_seconds:null,
  decision_count:2,decision_groups:[{reason:'scheduled_review',count:2,people:[
    {person_id:'alice',person_name:'Alice',request_id:'0:alice'},
    {person_id:'bob',person_name:'Bob',request_id:'0:bob'}]}],observations:[],events:[]
}; }

function personTrace(personId:string,sequence=0,status:'open'|'committed'='committed') { return {
  person_id:personId,sequence,time:20,boundary_status:status,
  decision:{request_id:`${sequence}:${personId}`,status:status==='open'?'pending':'answered',
    request:{context:{note:`${personId} frozen context`},options:[{id:'stay',label:'Stay'}]},
    answer:status==='open'?null:{option_id:'stay'},failure:null},
  before:{location:'room'},after:status==='open'?null:{location:'room'},
  before_tasks:[],after_tasks:[],before_offers:[],after_offers:[],observations:[],events:[]
}; }

test('shows task offer state and linked task ID in the person trace',async()=>{
  const offered={id:'offer-12',task_id:'duty-meal-preparation-1',status:'accepted',
    supervisor_id:'chef',worker_id:'cook'};
  vi.stubGlobal('fetch',vi.fn(async(url:string)=>url.includes('/people/')
    ?response({...personTrace('cook'),before_tasks:[{id:offered.task_id,purpose:'Prepare meals',
      location_id:'kitchen',status:'offered',result:null}],after_tasks:[{id:offered.task_id,
      purpose:'Prepare meals',location_id:'kitchen',status:'in_progress'}],before_offers:[offered],after_offers:[offered]})
    :response({...summary(),decision_groups:[{reason:'scheduled_review',count:1,people:[
      {person_id:'cook',person_name:'Casey Cook',request_id:'0:cook'}]}]})));
  render(<BoundaryOverview runId="role-work" sequence={0} startTime={64800}
    names={new Map([['cook','Casey Cook']])} onSelectPerson={()=>{}}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Casey Cook'}));
  expect(await screen.findByText(/before · Prepare meals · offered · task duty-meal-preparation-1/)).toBeInTheDocument();
  expect(screen.getByText(/after · accepted · offer offer-12 · task duty-meal-preparation-1/)).toBeInTheDocument();
});

test('shows pending decisions from the open boundary summary',async()=>{
  vi.stubGlobal('fetch',vi.fn(async(url:string)=>url.includes('/people/')
    ? response(personTrace('alice',0,'open')) : response(summary('open'))));
  render(<BoundaryOverview runId="run-open" sequence={0} startTime={64800} names={new Map()} onSelectPerson={()=>{}}
    boundaryLabel="Current open decision boundary"/>);
  expect(await screen.findByText('Current open decision boundary')).toBeInTheDocument();
  fireEvent.click(await screen.findByRole('button',{name:'Alice'}));
  expect(await screen.findByText('Decision pending: no answer recorded')).toBeInTheDocument();
  expect(screen.getByText('Frozen pre-decision state (no post-commit checkpoint yet)')).toBeInTheDocument();
});

test('ignores an earlier person trace when a later selection resolves first',async()=>{
  const alice=deferred<Response>(); const bob=deferred<Response>();
  vi.stubGlobal('fetch',vi.fn((url:string)=>url.endsWith('/people/alice/')?alice.promise
    :url.endsWith('/people/bob/')?bob.promise:Promise.resolve(response(summary()))));
  render(<BoundaryOverview runId="run-race" sequence={0} startTime={64800} names={new Map()} onSelectPerson={()=>{}}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Alice'}));
  fireEvent.click(screen.getByRole('button',{name:'Bob'}));
  await act(async()=>{bob.resolve(response(personTrace('bob'))); await bob.promise;});
  expect(await screen.findByText(/bob frozen context/)).toBeInTheDocument();
  await act(async()=>{alice.resolve(response(personTrace('alice'))); await alice.promise;});
  await waitFor(()=>expect(screen.getByText(/bob frozen context/)).toBeInTheDocument());
  expect(screen.queryByText(/alice frozen context/)).not.toBeInTheDocument();
});

test('ignores a trace response after the selected boundary changes',async()=>{
  const alice=deferred<Response>();
  vi.stubGlobal('fetch',vi.fn((url:string)=>url.includes('/people/')?alice.promise:Promise.resolve(response({
    ...summary(),sequence:Number(url.match(/boundaries\/(\d+)/)?.[1]??0)}))));
  const props={runId:'run-boundary',startTime:64800,names:new Map<string,string>(),onSelectPerson:()=>{}};
  const view=render(<BoundaryOverview {...props} sequence={0}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Alice'}));
  view.rerender(<BoundaryOverview {...props} sequence={1}/>);
  expect(await screen.findByRole('heading',{name:'Boundary 2'})).toBeInTheDocument();
  await act(async()=>{alice.resolve(response(personTrace('alice',0))); await alice.promise;});
  await waitFor(()=>expect(screen.queryByText(/alice frozen context/)).not.toBeInTheDocument());
  expect(screen.queryByText('Alice · person trace')).not.toBeInTheDocument();
});
