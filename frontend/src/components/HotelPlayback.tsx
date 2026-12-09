import { useEffect, useRef, useState } from 'react';
import Phaser from 'phaser';
import { scenarioClockWithSeconds } from '../clock';
import {ActivityDetails, NeedDetails, WorkTaskDetails} from './HotelPlaybackDetails';
import BoundaryOverview from './BoundaryOverview';

type Activity = { id:string; kind:string; origin:string; destination:string; started_at:number; ends_at:number; status:string; pace:string; activity?:string; label?:string; offering_id?:string; progress_seconds?:number } | null;
type WorkTask = {id:string;type:string;purpose:string;room_id?:string;location_id?:string;status:string;owner_id:string|null;
  progress_seconds:number;duration_seconds:number;due_at:number;review_at:number|null;waiting_reason?:string|null;
  result?:Record<string,unknown>|null; supervisor_id?:string|null;
  last_outcome?:{status?:string;reason?:string|null;time?:number}|null} | null;
type Person = { id: string; name: string; role: string; job?:{title:string;department:string;supervisor_id?:string|null}|null;
  role_task_offers?:{id:string;task_id:string;status:string;supervisor_id:string;worker_id:string}[];
  location: string; health: string; infection: string; escaped: boolean; activity:Activity; work_task?:WorkTask; needs?:Record<string,number>; intention?:{kind:string;reason:string;status:string}|null; attempts?:{approach:string;outcome:string;target:string}[]; relationships: {person_id: string; kind: string; trust: number}[]; decision_reasons?:string[] };
type Frame = { sequence: number; time: number; start_time_seconds:number; version:number; people: Person[]; events: {id: string; moment:number; kind: string; actors: string[]; location: string; data: Record<string, unknown>}[] };
type Room = { id: string; x: number; y: number; w: number; h: number; label: string };
type Point = {x:number; y:number};
type Passage = {from:string; to:string; path:Point[]};
export function movementOrigin(previous: {floor:string; sequence:number; positions: Map<string, {x:number; y:number; location:string}>} | null,
  person: {id:string; location:string}, floor:string, sequence:number, playing:boolean) {
  const origin = previous?.positions.get(person.id);
  return playing && previous?.floor === floor && previous.sequence + 1 === sequence && origin && origin.location !== person.location
    ? origin : undefined;
}
export function travelProgress(activity:Activity, time:number):number {
  if (!activity || activity.kind !== 'travel') return 0;
  const duration=activity.ends_at-activity.started_at;
  if(activity.status==='interrupted') return duration<=0 ? 0 : Math.max(0,Math.min(1,(activity.progress_seconds ?? 0)/duration));
  if(activity.status!=='travelling') return 0;
  return duration<=0 ? 1 : Math.max(0,Math.min(1,(time-activity.started_at)/duration));
}
function along(points:Point[], progress:number):Point {
  const lengths=points.slice(1).map((point,index)=>Math.hypot(point.x-points[index].x,point.y-points[index].y));
  const total=lengths.reduce((sum,length)=>sum+length,0)||1;
  let remaining=total*Math.max(0,Math.min(1,progress));
  for(let i=0;i<lengths.length;i++) {
    if(remaining<=lengths[i]) { const ratio=lengths[i] ? remaining/lengths[i] : 1; return {x:points[i].x+(points[i+1].x-points[i].x)*ratio,y:points[i].y+(points[i+1].y-points[i].y)*ratio}; }
    remaining-=lengths[i];
  }
  return points[points.length-1];
}
export function travelPosition(activity:Activity,time:number,points:Point[]):Point {
  return along(points,travelProgress(activity,time));
}
export function transitionTravelActivity(next:Frame|null, personId:string, time:number):Activity {
  if(!next) return null;
  const activity=next.events
    .filter(event=>event.kind==='travel_started' && event.actors.includes(personId))
    .map(event=>event.data as Activity)
    .filter((candidate): candidate is NonNullable<Activity> =>
      candidate !== null && candidate.started_at<=time && time<candidate.ends_at)
    .sort((left,right)=>right.started_at-left.started_at)[0];
  if(!activity) return null;
  const stopped=next.events.find(event=>event.kind==='travel_interrupted' && event.actors.includes(personId)
    && event.data.activity_id===activity.id && event.moment<=time);
  if(stopped) {
    const interrupted=stopped.data.activity as Activity;
    return interrupted ? {...interrupted,status:'interrupted'} : null;
  }
  return {...activity,status:'travelling'};
}

export function playbackLocation(personLocation:string, activity:Activity, visible:Set<string>):string|null {
  if(activity?.kind==='travel') {
    if(visible.has(activity.origin)) return activity.origin;
    if(visible.has(activity.destination)) return activity.destination;
    return null;
  }
  return visible.has(personLocation) ? personLocation : null;
}

function travelActivityAtTime(person:Person, next:Frame|null, time:number):Activity {
  const recorded=transitionTravelActivity(next,person.id,time);
  if(recorded) return recorded;
  const current=person.activity;
  return current?.kind==='travel' && ['travelling','interrupted'].includes(current.status)
    && current.started_at<=time && (current.status==='interrupted' || time<current.ends_at) ? current : null;
}

const ground: Room[] = [
  {id:'reception',x:35,y:45,w:170,h:100,label:'RECEPTION'}, {id:'lounge',x:35,y:175,w:170,h:125,label:'LOUNGE'},
  {id:'lobby',x:230,y:45,w:320,h:255,label:'LOBBY'}, {id:'restaurant',x:580,y:45,w:235,h:140,label:'RESTAURANT'},
  {id:'kitchen',x:580,y:210,w:110,h:90,label:'KITCHEN'}, {id:'staff',x:705,y:210,w:110,h:90,label:'STAFF'},
  {id:'service',x:705,y:325,w:110,h:75,label:'SERVICE'}, {id:'stairs',x:310,y:335,w:150,h:65,label:'STAIRS'}
];
function rooms(floor: string): Room[] {
  if (floor === 'ground') return ground;
  if (floor === 'outside') return [{id:'car_park',x:50,y:80,w:300,h:210,label:'CAR PARK'}, {id:'road',x:400,y:125,w:250,h:120,label:'ROAD'}, {id:'boundary',x:700,y:125,w:110,h:120,label:'BOUNDARY'}];
  const start = floor === 'one' ? 1 : 21;
  return [...Array.from({length:20}, (_,i) => ({id:`bedroom_${start+i}`,x:25+(i%10)*75,y:i<10?40:265,w:69,h:105,label:`${start+i}`})),
    {id:floor === 'one' ? 'corridor_1' : 'corridor_2',x:25,y:160,w:744,h:90,label:'CORRIDOR'},
    {id:'stairs',x:790,y:160,w:55,h:90,label:'STAIRS'}];
}
export function passages(floor:string): Passage[] {
  if (floor === 'ground') return [
    {from:'reception',to:'lobby',path:[{x:205,y:95},{x:230,y:95}]},
    {from:'lounge',to:'lobby',path:[{x:205,y:235},{x:230,y:235}]},
    {from:'lobby',to:'restaurant',path:[{x:550,y:115},{x:580,y:115}]},
    {from:'restaurant',to:'kitchen',path:[{x:635,y:185},{x:635,y:210}]},
    {from:'kitchen',to:'staff',path:[{x:690,y:255},{x:705,y:255}]},
    {from:'staff',to:'service',path:[{x:760,y:300},{x:760,y:325}]},
    {from:'lobby',to:'stairs',path:[{x:385,y:300},{x:385,y:335}]},
  ];
  if (floor === 'outside') return [
    {from:'car_park',to:'road',path:[{x:350,y:185},{x:400,y:185}]},
    {from:'road',to:'boundary',path:[{x:650,y:185},{x:700,y:185}]},
  ];
  const floorRooms=rooms(floor), corridor=floor === 'one' ? 'corridor_1' : 'corridor_2';
  const doors = floorRooms.filter(room=>room.id.startsWith('bedroom_')).map(room => {
    const x=room.x+room.w/2, upper=room.y<160;
    return {from:room.id,to:corridor,path:[{x,y:upper?room.y+room.h:room.y},{x,y:upper?160:250}]};
  });
  return [...doors,{from:corridor,to:'stairs',path:[{x:769,y:205},{x:790,y:205}]}];
}
export function stairTransition(from:string, to:string, visible:Set<string>): 'arrive' | 'depart' | null {
  const stairLinks = new Set(['lobby', 'corridor_1', 'corridor_2']);
  if (to === 'stairs' && stairLinks.has(from) && !visible.has(from) && visible.has('stairs')) return 'arrive';
  if (from === 'stairs' && stairLinks.has(to) && visible.has('stairs') && !visible.has(to)) return 'depart';
  return null;
}
export function routeBetween(floor:string, from:string, to:string): Point[] | null {
  const passage=passages(floor).find(item=>(item.from===from && item.to===to) || (item.from===to && item.to===from));
  return passage ? (passage.from===from ? passage.path : [...passage.path].reverse()) : null;
}
const colors: Record<string, number> = { uninfected:0x60d6c0, bitten:0xffbd65, turned:0xff6374, inactive:0x9177a8, dead:0x738398 };
const roleColors = {guest:0x9bdcff, staff:0x2455aa};
function MapCanvas({frame, nextFrame, floor, selected, playing, playbackTime, onSelect, onHover}: {frame:Frame; nextFrame:Frame|null; floor:string; selected:string|null; playing:boolean; playbackTime:number; onSelect:(id:string)=>void; onHover:(id:string|null)=>void}) {
  const container = useRef<HTMLDivElement>(null);
  const gameRef = useRef<Phaser.Game | null>(null);
  const stateRef = useRef({frame, nextFrame, floor, selected, playing, playbackTime, onSelect, onHover});
  stateRef.current = {frame, nextFrame, floor, selected, playing, playbackTime, onSelect, onHover};
  useEffect(() => {
    if (!container.current) return;
    class HotelScene extends Phaser.Scene {
    constructor() { super('hotel'); }
    create() {
      this.cameras.main.setBackgroundColor('#101b29');
      let previous: {floor:string; sequence:number; positions: Map<string, {x:number; y:number; location:string}>; people: Map<string, Person>} | null = null;
      const draw = () => {
      this.tweens.killAll();
      this.children.removeAll(true);
      const {frame, nextFrame, floor, selected, playing, playbackTime, onSelect, onHover} = stateRef.current;
      const mapRooms = rooms(floor);
      const visible = new Set(mapRooms.map(room=>room.id));
      const isNext = playing && previous?.floor === floor && previous.sequence + 1 === frame.sequence;
      const positions = new Map<string, {x:number; y:number; location:string}>();
      const links=passages(floor);
      const paths=this.add.graphics();
      paths.lineStyle(14,0x1d3042);
      links.forEach(link=>{ paths.beginPath(); paths.moveTo(link.path[0].x,link.path[0].y); link.path.slice(1).forEach(point=>paths.lineTo(point.x,point.y)); paths.strokePath(); });
      for (const room of mapRooms) {
        this.add.rectangle(room.x+room.w/2,room.y+room.h/2,room.w,room.h,0x1d3042).setStrokeStyle(2,0x4a6b7d);
        this.add.text(room.x+8,room.y+7,room.label,{fontFamily:'Arial',fontSize:'11px',color:'#9fb8c5'});
        const occupants = frame.people.filter(person=> {
          const activity=travelActivityAtTime(person,nextFrame,playbackTime);
          return playbackLocation(person.location,activity,visible)===room.id && !person.escaped;
        }).sort((a,b)=>a.id.localeCompare(b.id));
        occupants.forEach((person,i)=> {
          const columns = Math.max(1,Math.floor((room.w-20)/17));
          const x=room.x+13+(i%columns)*17, y=room.y+32+Math.floor(i/columns)*17;
          const activity=travelActivityAtTime(person,nextFrame,playbackTime) ?? person.activity;
          let shown={x,y};
          if(activity?.kind==='travel' && ['travelling','interrupted'].includes(activity.status)) {
            const originRoom=mapRooms.find(item=>item.id===activity.origin);
            const destinationRoom=mapRooms.find(item=>item.id===activity.destination);
            const origin=activity.origin===person.location ? {x,y} : originRoom
              ? {x:originRoom.x+originRoom.w/2,y:originRoom.y+originRoom.h/2} : undefined;
            const destination=destinationRoom
              ? {x:destinationRoom.x+destinationRoom.w/2,y:destinationRoom.y+destinationRoom.h/2} : undefined;
            const route=routeBetween(floor,activity.origin,activity.destination);
            if(origin && destination && route) shown=travelPosition(activity,playbackTime,[origin,...route,destination]);
            else if(origin) shown=origin;
            else if(destination) shown=destination;
          }
          positions.set(person.id, {x:shown.x, y:shown.y,
            location: playbackLocation(person.location,activity?.kind==='travel'?activity:null,visible) ?? person.location});
          const prior=previous?.people.get(person.id);
          const arrivalAlreadyRecorded=prior?.activity?.kind==='travel' && prior.activity.ends_at<=frame.time;
          const candidate = arrivalAlreadyRecorded ? undefined : movementOrigin(previous, person, floor, frame.sequence, playing);
          const route = candidate ? routeBetween(floor, candidate.location, person.location) : null;
          const origin = route ? candidate : undefined;
          const statusColor=colors[person.health==='dead'?'dead':person.infection] ?? colors.uninfected;
          const roleColor=person.role==='guest'?roleColors.guest:roleColors.staff;
          const dot=this.add.circle(origin?.x ?? shown.x,origin?.y ?? shown.y,6,roleColor).setStrokeStyle(3,statusColor).setInteractive({useHandCursor:true});
          if(person.id===selected) dot.setScale(1.3);
          if (isNext && prior && stairTransition(prior.location,person.location,visible)==='arrive') {
            dot.setAlpha(0);
            this.tweens.add({targets:dot, alpha:1, duration:700});
          }
          if (origin && route) {
            const points=[origin,...route,{x,y}];
            const lengths=points.slice(1).map((point,index)=>Math.hypot(point.x-points[index].x,point.y-points[index].y));
            const total=lengths.reduce((sum,length)=>sum+length,0) || 1;
            this.tweens.chain({targets:dot,tweens:points.slice(1).map((point,index)=>({x:point.x,y:point.y,duration:700*lengths[index]/total,ease:'Linear'}))});
          }
          dot.on('pointerdown',()=>onSelect(person.id));
          dot.on('pointerover',()=>{dot.setScale(1.5);onHover(person.id);}); dot.on('pointerout',()=>{dot.setScale(person.id===selected?1.3:1);onHover(null);});
        });
      }
      if (isNext && previous) {
        for (const person of frame.people) {
          const prior = previous.people.get(person.id), origin = previous.positions.get(person.id);
          if (!prior || !origin || stairTransition(prior.location,person.location,visible)!=='depart') continue;
          const statusColor=colors[prior.health==='dead'?'dead':prior.infection] ?? colors.uninfected;
          const roleColor=prior.role==='guest'?roleColors.guest:roleColors.staff;
          const dot=this.add.circle(origin.x,origin.y,6,roleColor).setStrokeStyle(3,statusColor);
          this.tweens.add({targets:dot,alpha:0,duration:700,onComplete:()=>dot.destroy()});
        }
      }
      const doors=this.add.graphics();
      doors.lineStyle(3,0x87b4bc);
      links.forEach(link=>{ for (const point of [link.path[0],link.path[link.path.length-1]]) {doors.strokeCircle(point.x,point.y,4);} });
      previous = {floor, sequence:frame.sequence, positions, people:new Map(frame.people.map(person=>[person.id,person]))};
      };
      this.game.events.on('hotel:update', draw);
      this.events.once('shutdown', () => this.game.events.off('hotel:update', draw));
      draw();
    }}
    const game = new Phaser.Game({type:Phaser.AUTO,parent:container.current,width:850,height:460,backgroundColor:'#101b29',scene:HotelScene,scale:{mode:Phaser.Scale.FIT,autoCenter:Phaser.Scale.CENTER_BOTH}});
    gameRef.current = game;
    return ()=>{gameRef.current = null; game.canvas?.remove(); game.destroy(true);};
  },[]);
  useEffect(() => { gameRef.current?.events.emit('hotel:update'); }, [frame, nextFrame, floor, selected, onSelect, onHover, playbackTime]);
  return <div ref={container} className="phaser-canvas" aria-label="Hotel floor map" />;
}

export default function HotelPlayback({runId,lastMoment,openMomentSequence}: {
  runId:string; lastMoment:number|null; openMomentSequence?:number|null;
}) {
  const [sequence,setSequence]=useState(-1); const [floor,setFloor]=useState('ground');
  const [frame,setFrame]=useState<Frame|null>(null); const [selected,setSelected]=useState<string|null>(null);
  const [playbackTime,setPlaybackTime]=useState(0); const [nextFrame,setNextFrame]=useState<Frame|null>(null);
  const [hovered,setHovered]=useState<string|null>(null);
  const [playing,setPlaying]=useState(false); const [error,setError]=useState('');
  const selectPerson = useRef((id:string)=>setSelected(id)).current;
  const hoverPerson = useRef((id:string|null)=>setHovered(id)).current;
  useEffect(()=>{setSequence(-1);setPlaying(false);setSelected(null);setNextFrame(null);},[runId]);
  useEffect(()=>{setNextFrame(null);},[runId,sequence]);
  useEffect(()=>{let active=true; setError(''); fetch(`/api/runs/${encodeURIComponent(runId)}/playback/?sequence=${sequence}`).then(async response=>{if(!response.ok)throw new Error('Could not load recorded moment'); return response.json() as Promise<Frame>;}).then(data=>{if(active){setFrame(data);setPlaybackTime(data.time);}}).catch(e=>{if(active)setError(e.message);});return()=>{active=false;};},[runId,sequence]);
  useEffect(()=>{if(!playing)return; if(lastMoment===null || sequence>=lastMoment){setNextFrame(null);return;} let active=true; fetch(`/api/runs/${encodeURIComponent(runId)}/playback/?sequence=${sequence+1}`).then(async response=>{if(!response.ok)throw new Error('Could not load next recorded moment');return response.json() as Promise<Frame>;}).then(data=>{if(active)setNextFrame(data);}).catch(e=>{if(active)setError(e.message);}); return()=>{active=false;};},[playing,runId,sequence,lastMoment]);
  const nextTime=nextFrame?.time ?? null;
  useEffect(()=>{if(!playing || !frame)return; const timer=window.setInterval(()=>setPlaybackTime(current=>{
    if(frame.sequence!==sequence)return current;
    if(nextTime!==null && current>=nextTime){setSequence(value=>Math.min(lastMoment??value,value+1));return current;}
    if(sequence===lastMoment && current>=frame.time){setPlaying(false);return current;}
    return current+1;
  }),33);return()=>window.clearInterval(timer);},[playing,nextTime,lastMoment,sequence,frame]);
  const person=frame?.people.find(p=>p.id===selected);
  const hover=frame?.people.find(p=>p.id===hovered);
  const personNames=new Map<string,string>();
  frame?.people.forEach(item=>personNames.set(item.id,item.name));
  return <section className="playback"><div className="playback-heading"><div><p className="eyebrow">RECORDED HOTEL · PHASER PROOF</p><h2>Watch the hotel</h2><p>Room positions are illustrative. The replay uses recorded checkpoints.</p></div><div className="replay-clock">{frame?scenarioClockWithSeconds(frame.start_time_seconds,playbackTime):'Loading…'}</div></div>
    <div className="map-toolbar"><div className="floor-tabs">{[['ground','Ground'],['one','Floor 1'],['two','Floor 2'],['outside','Outside']].map(([id,label])=><button key={id} className={floor===id?'active':''} onClick={()=>setFloor(id)}>{label}</button>)}</div><div className="legend" aria-label="Person marker legend"><span><i className="role-swatch guest"/> Guest</span><span><i className="role-swatch staff"/> Staff</span><span>Ring:</span><span className="ring-state uninfected">Uninfected</span><span className="ring-state bitten">Bitten</span><span className="ring-state turned">Turned</span><span className="ring-state dead">Dead</span></div></div>
    {error&&<p role="alert">{error}</p>}{frame&&<div className="map-layout"><div><MapCanvas frame={frame} nextFrame={nextFrame} floor={floor} selected={selected} playing={playing} playbackTime={playbackTime} onSelect={selectPerson} onHover={hoverPerson}/><p className="map-legend">Dot fill: guest or staff. Ring: infection/health status. Hover for the person’s name and exact status.</p><div className="hover-info" aria-live="polite">{hover?`${hover.name} · ${hover.job?.title?.replaceAll('_',' ') ?? hover.role} · ${hover.infection} · ${hover.health} · ${hover.location.replaceAll('_',' ')}`:'Hover over a dot for details; click to select.'}</div></div><aside className="map-detail">{person?<><p className="eyebrow">SELECTED PERSON</p><h3>{person.name}</h3><p>{person.job?`${person.job.title.replaceAll('_',' ')} · ${person.job.department.replaceAll('_',' ')}`:person.role} · {person.health}</p>{person.job?.supervisor_id&&<p>Reports to {frame.people.find(item=>item.id===person.job?.supervisor_id)?.name ?? person.job.supervisor_id}</p>}<p><strong>{person.infection}</strong><br/>{person.location.replaceAll('_',' ')}</p><NeedDetails needs={person.needs}/>{person.intention&&<><h4>Current intention</h4><p>{person.intention.kind.replaceAll('_',' ')} · {person.intention.status}<br/><small>{person.intention.reason}</small></p></>}<ActivityDetails activity={person.activity} startTime={frame.start_time_seconds}/><WorkTaskDetails task={person.work_task ?? null}/>{(person.role_task_offers?.length??0)>0&&<><h4>Staff task offers</h4><ul>{person.role_task_offers!.map(offer=><li key={offer.id}>{offer.status.replaceAll('_',' ')} · {offer.task_id} · {offer.id}</li>)}</ul></>}{(person.decision_reasons?.length ?? 0)>0&&<><h4>Decision due because</h4><ul>{person.decision_reasons!.map(reason=><li key={reason}>{reason.replaceAll('_',' ')}</li>)}</ul></>}{(person.attempts?.length ?? 0)>0&&<><h4>Recent attempts</h4><ul>{person.attempts!.slice(-3).map((attempt,index)=><li key={`${attempt.approach}-${attempt.target}-${index}`}>{attempt.approach.replaceAll('_',' ')} at {attempt.target.replaceAll('_',' ')} · {attempt.outcome}</li>)}</ul></>}{person.relationships.length?person.relationships.map(rel=>{const other=frame.people.find(p=>p.id===rel.person_id);return <button className="relation" key={rel.person_id} onClick={()=>setSelected(rel.person_id)}>{other?.name ?? rel.person_id}<small>{rel.kind} · trust {rel.trust} · {other?.location.replaceAll('_',' ')}</small></button>}):<p>No recorded relationships</p>}</>:<><p className="eyebrow">EXPLORE THE HOTEL</p><h3>Select a dot</h3><p>See a person’s condition, location and relationships.</p><p>Dots are arranged for readability within each room.</p></>}</aside></div>}
    <div className="playback-controls"><button disabled={lastMoment===null} onClick={()=>{if(sequence===lastMoment){setSequence(-1);setPlaybackTime(frame?.time??0);}setPlaying(!playing);}}>{playing?'Pause playback':'Play recording'}</button><label>Recorded moment <input aria-label="Recorded moment" type="range" min={-1} max={lastMoment??-1} value={sequence} onChange={e=>{setPlaying(false);setSequence(Number(e.target.value));}}/></label><span>{sequence<0?'Start':`${sequence+1} / ${(lastMoment??-1)+1}`} · {playing?'30×':'paused'}</span></div>
    {frame && <p className="moment-summary">Version {frame.version} · {frame.events.length} events at this boundary · {frame.events.filter(e=>e.kind==='moved'||e.kind==='travel_arrived').length} moves · {frame.events.filter(e=>e.kind==='message_shared').length} messages</p>}
    {frame && <BoundaryOverview key={`committed-${runId}-${frame.sequence}`} runId={runId} sequence={frame.sequence} startTime={frame.start_time_seconds}
      names={personNames} onSelectPerson={selectPerson} />}
    {openMomentSequence !== null && openMomentSequence !== undefined &&
      <BoundaryOverview key={`open-${runId}-${openMomentSequence}`} runId={runId}
        sequence={openMomentSequence} startTime={frame?.start_time_seconds ?? 0}
        names={personNames} onSelectPerson={selectPerson} boundaryLabel="Current open decision boundary" />}
  </section>;
}
