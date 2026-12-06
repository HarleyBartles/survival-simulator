import { useEffect, useRef, useState } from 'react';
import Phaser from 'phaser';

type Person = { id: string; name: string; role: string; location: string; health: string; infection: string; escaped: boolean; relationships: {person_id: string; kind: string; trust: number}[] };
type Frame = { sequence: number; time: number; people: Person[]; events: {id: string; kind: string; actors: string[]; location: string; data: Record<string, unknown>}[] };
type Room = { id: string; x: number; y: number; w: number; h: number; label: string };
export function movementOrigin(previous: {floor:string; sequence:number; positions: Map<string, {x:number; y:number; location:string}>} | null,
  person: {id:string; location:string}, floor:string, sequence:number, playing:boolean) {
  const origin = previous?.positions.get(person.id);
  return playing && previous?.floor === floor && previous.sequence + 1 === sequence && origin && origin.location !== person.location
    ? origin : undefined;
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
  return [...Array.from({length:20}, (_,i) => ({id:`bedroom_${start+i}`,x:25+(i%10)*81,y:i<10?40:265,w:74,h:105,label:`${start+i}`})),
    {id:floor === 'one' ? 'corridor_1' : 'corridor_2',x:25,y:160,w:803,h:90,label:'CORRIDOR'},
    {id:'stairs',x:350,y:390,w:150,h:55,label:'STAIRS'}];
}
const colors: Record<string, number> = { uninfected:0x60d6c0, bitten:0xffbd65, turned:0xff6374, inactive:0x9177a8, dead:0x738398 };
function clock(seconds:number) { return `Day ${Math.floor(seconds/86400)+1} · ${String(Math.floor(seconds%86400/3600)).padStart(2,'0')}:${String(Math.floor(seconds%3600/60)).padStart(2,'0')}:${String(seconds%60).padStart(2,'0')}`; }

function MapCanvas({frame, floor, selected, playing, onSelect, onHover}: {frame:Frame; floor:string; selected:string|null; playing:boolean; onSelect:(id:string)=>void; onHover:(id:string|null)=>void}) {
  const container = useRef<HTMLDivElement>(null);
  const gameRef = useRef<Phaser.Game | null>(null);
  const stateRef = useRef({frame, floor, selected, playing, onSelect, onHover});
  stateRef.current = {frame, floor, selected, playing, onSelect, onHover};
  useEffect(() => {
    if (!container.current) return;
    class HotelScene extends Phaser.Scene {
    constructor() { super('hotel'); }
    create() {
      this.cameras.main.setBackgroundColor('#101b29');
      let previous: {floor:string; sequence:number; positions: Map<string, {x:number; y:number; location:string}>} | null = null;
      const draw = () => {
      this.tweens.killAll();
      this.children.removeAll(true);
      const {frame, floor, selected, playing, onSelect, onHover} = stateRef.current;
      const mapRooms = rooms(floor);
      const positions = new Map<string, {x:number; y:number; location:string}>();
      for (const room of mapRooms) {
        this.add.rectangle(room.x+room.w/2,room.y+room.h/2,room.w,room.h,0x1d3042).setStrokeStyle(2,0x4a6b7d);
        this.add.text(room.x+8,room.y+7,room.label,{fontFamily:'Arial',fontSize:'11px',color:'#9fb8c5'});
        const occupants = frame.people.filter(p=>p.location===room.id && !p.escaped).sort((a,b)=>a.id.localeCompare(b.id));
        occupants.forEach((person,i)=> {
          const columns = Math.max(1,Math.floor((room.w-20)/17));
          const x=room.x+13+(i%columns)*17, y=room.y+32+Math.floor(i/columns)*17;
          positions.set(person.id, {x, y, location: person.location});
          const origin = movementOrigin(previous, person, floor, frame.sequence, playing);
          const color=colors[person.health==='dead'?'dead':person.infection] ?? colors.uninfected;
          const dot=this.add.circle(origin?.x ?? x,origin?.y ?? y,6,color).setStrokeStyle(person.id===selected?3:1,person.id===selected?0xffffff:0x193042).setInteractive({useHandCursor:true});
          if (origin) this.tweens.add({targets:dot, x, y, duration:700, ease:'Sine.easeInOut'});
          dot.on('pointerdown',()=>onSelect(person.id));
          dot.on('pointerover',()=>{dot.setScale(1.5);onHover(person.id);}); dot.on('pointerout',()=>{dot.setScale(1);onHover(null);});
        });
      }
      previous = {floor, sequence:frame.sequence, positions};
      };
      this.game.events.on('hotel:update', draw);
      this.events.once('shutdown', () => this.game.events.off('hotel:update', draw));
      draw();
    }}
    const game = new Phaser.Game({type:Phaser.AUTO,parent:container.current,width:850,height:460,backgroundColor:'#101b29',scene:HotelScene,scale:{mode:Phaser.Scale.FIT,autoCenter:Phaser.Scale.CENTER_BOTH}});
    gameRef.current = game;
    return ()=>{gameRef.current = null; game.canvas?.remove(); game.destroy(true);};
  },[]);
  useEffect(() => { gameRef.current?.events.emit('hotel:update'); }, [frame, floor, selected, onSelect, onHover]);
  return <div ref={container} className="phaser-canvas" aria-label="Hotel floor map" />;
}

export default function HotelPlayback({runId,lastMoment}: {runId:string; lastMoment:number|null}) {
  const [sequence,setSequence]=useState(-1); const [floor,setFloor]=useState('ground');
  const [frame,setFrame]=useState<Frame|null>(null); const [selected,setSelected]=useState<string|null>(null);
  const [hovered,setHovered]=useState<string|null>(null);
  const [playing,setPlaying]=useState(false); const [error,setError]=useState('');
  const selectPerson = useRef((id:string)=>setSelected(id)).current;
  const hoverPerson = useRef((id:string|null)=>setHovered(id)).current;
  useEffect(()=>{setSequence(-1);setPlaying(false);setSelected(null);},[runId]);
  useEffect(()=>{let active=true; setError(''); fetch(`/api/runs/${encodeURIComponent(runId)}/playback/?sequence=${sequence}`).then(async response=>{if(!response.ok)throw new Error('Could not load recorded moment'); return response.json() as Promise<Frame>;}).then(data=>{if(active)setFrame(data);}).catch(e=>{if(active)setError(e.message);});return()=>{active=false;};},[runId,sequence]);
  useEffect(()=>{if(!playing || lastMoment===null)return; const timer=window.setInterval(()=>setSequence(current=>{if(current>=lastMoment){setPlaying(false);return current;}return current+1;}),900);return()=>window.clearInterval(timer);},[playing,lastMoment]);
  const person=frame?.people.find(p=>p.id===selected);
  const hover=frame?.people.find(p=>p.id===hovered);
  return <section className="playback"><div className="playback-heading"><div><p className="eyebrow">RECORDED HOTEL · PHASER PROOF</p><h2>Watch the hotel</h2><p>Room positions are illustrative. The replay uses recorded checkpoints.</p></div><div className="replay-clock">{frame?clock(frame.time):'Loading…'}</div></div>
    <div className="map-toolbar"><div className="floor-tabs">{[['ground','Ground'],['one','Floor 1'],['two','Floor 2'],['outside','Outside']].map(([id,label])=><button key={id} className={floor===id?'active':''} onClick={()=>setFloor(id)}>{label}</button>)}</div><div className="legend"><span>● Uninfected</span><span className="bitten">● Bitten</span><span className="turned">● Turned</span></div></div>
    {error&&<p role="alert">{error}</p>}{frame&&<div className="map-layout"><div><MapCanvas frame={frame} floor={floor} selected={selected} playing={playing} onSelect={selectPerson} onHover={hoverPerson}/><div className="hover-info" aria-live="polite">{hover?`${hover.name} · ${hover.role} · ${hover.infection} · ${hover.health} · ${hover.location.replaceAll('_',' ')}`:'Hover over a dot for details; click to select.'}</div></div><aside className="map-detail">{person?<><p className="eyebrow">SELECTED PERSON</p><h3>{person.name}</h3><p>{person.role} · {person.health}</p><p><strong>{person.infection}</strong><br/>{person.location.replaceAll('_',' ')}</p><h4>Relationships</h4>{person.relationships.length?person.relationships.map(rel=>{const other=frame.people.find(p=>p.id===rel.person_id);return <button className="relation" key={rel.person_id} onClick={()=>setSelected(rel.person_id)}>{other?.name ?? rel.person_id}<small>{rel.kind} · trust {rel.trust} · {other?.location.replaceAll('_',' ')}</small></button>}):<p>No recorded relationships</p>}</>:<><p className="eyebrow">EXPLORE THE HOTEL</p><h3>Select a dot</h3><p>See a person’s condition, location and relationships.</p><p>Dots are arranged for readability within each room.</p></>}</aside></div>}
    <div className="playback-controls"><button disabled={lastMoment===null} onClick={()=>{if(sequence===lastMoment)setSequence(-1);setPlaying(!playing);}}>{playing?'Pause playback':'Play recording'}</button><label>Recorded moment <input aria-label="Recorded moment" type="range" min={-1} max={lastMoment??-1} value={sequence} onChange={e=>{setPlaying(false);setSequence(Number(e.target.value));}}/></label><span>{sequence<0?'Start':`${sequence+1} / ${(lastMoment??-1)+1}`}</span></div>
    {frame && <p className="moment-summary">{frame.events.length} events at this boundary · {frame.events.filter(e=>e.kind==='moved').length} moves · {frame.events.filter(e=>e.kind==='message_shared').length} messages</p>}
  </section>;
}
