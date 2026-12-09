// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import {cleanup, fireEvent, render, screen, waitFor} from '@testing-library/react';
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
  }:{sequence:0,time:20,elapsed_simulated_seconds:20,processing_seconds:null,decision_count:1,
    decision_groups:[{reason:'scheduled_review',count:1,people:[{person_id:'person_1',person_name:'Carlos Vega',request_id:'0:person_1'}]}],
    observations:[],events:[]}),{status:200})));
  render(<BoundaryOverview runId="run-2" sequence={0} startTime={64800} names={new Map()} onSelectPerson={()=>{}}/>);
  fireEvent.click(await screen.findByRole('button',{name:'Carlos Vega'}));
  expect(await screen.findByText(/Recorded provider failure: provider_error · 3 attempts/)).toBeInTheDocument();
});
