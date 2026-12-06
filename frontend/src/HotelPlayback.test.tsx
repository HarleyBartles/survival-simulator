// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, test, vi } from 'vitest';

vi.mock('phaser', () => {
  class Scene {}
  class Game {
    canvas = document.createElement('canvas');
    events = {emit: () => {}};
    constructor(config: {parent: HTMLElement}) { config.parent.append(this.canvas); }
    destroy() { setTimeout(() => this.canvas.remove(), 1500); }
  }
  return {default: {Scene, Game, AUTO: 0, Scale: {FIT: 0, CENTER_BOTH: 0}}};
});
import HotelPlayback, {movementOrigin, routeBetween, stairTransition, travelPosition} from './components/HotelPlayback';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); });

test('bedroom movement passes through its doorway and into the corridor in either direction', () => {
  const outward = routeBetween('one', 'bedroom_1', 'corridor_1');
  expect(outward).toEqual([{x:59.5, y:145}, {x:59.5, y:160}]);
  expect(routeBetween('one', 'corridor_1', 'bedroom_1')).toEqual([...outward!].reverse());
  expect(routeBetween('one', 'bedroom_1', 'bedroom_2')).toBeNull();
  expect(routeBetween('two', 'bedroom_1', 'corridor_1')).toBeNull();
});

test('cross-floor stair transitions enter and leave through the visible stairwell', () => {
  const floorOne = new Set(['stairs', 'corridor_1']);
  expect(routeBetween('one', 'corridor_1', 'stairs')).toEqual([{x:769,y:205},{x:790,y:205}]);
  expect(stairTransition('corridor_2', 'stairs', floorOne)).toBe('arrive');
  expect(stairTransition('stairs', 'corridor_2', floorOne)).toBe('depart');
  expect(stairTransition('stairs', 'corridor_1', floorOne)).toBeNull();
  expect(stairTransition('bedroom_21', 'stairs', floorOne)).toBeNull();
  expect(stairTransition('stairs', 'corridor_2', new Set(['car_park']))).toBeNull();
});

test('ground floor paths use actual linked rooms and stair passage', () => {
  expect(routeBetween('ground', 'lobby', 'restaurant')).toEqual([{x:550,y:115},{x:580,y:115}]);
  expect(routeBetween('ground', 'lobby', 'stairs')).toEqual([{x:385,y:300},{x:385,y:335}]);
  expect(routeBetween('ground', 'lobby', 'kitchen')).toBeNull();
});

test('uses the previous room position only for consecutive playback movement', () => {
  const origin = {x: 42, y: 73, location: 'lobby'};
  const previous = {floor: 'ground', sequence: 4, positions: new Map([['person_1', origin]])};
  const traveller = {id: 'person_1', location: 'reception'};
  expect(movementOrigin(previous, traveller, 'ground', 5, true)).toEqual(origin);
  expect(movementOrigin(previous, traveller, 'ground', 5, false)).toBeUndefined();
  expect(movementOrigin(previous, traveller, 'ground', 8, true)).toBeUndefined();
  expect(movementOrigin(previous, traveller, 'one', 5, true)).toBeUndefined();
  expect(movementOrigin(previous, {...traveller, location: 'lobby'}, 'ground', 5, true)).toBeUndefined();
});

test('travel position follows the recorded interval along the route', () => {
  const leg = {id:'leg-1',kind:'travel',origin:'bedroom_1',destination:'corridor_1',started_at:10,ends_at:30,status:'travelling',pace:'normal'} as const;
  const path=[{x:0,y:0},{x:10,y:0},{x:10,y:10}];
  expect(travelPosition(leg, 9, path)).toEqual({x:0,y:0});
  expect(travelPosition(leg, 10, path)).toEqual({x:0,y:0});
  expect(travelPosition(leg, 20, path)).toEqual({x:10,y:0});
  expect(travelPosition(leg, 30, path)).toEqual({x:10,y:10});
  expect(travelPosition(leg, 40, path)).toEqual({x:10,y:10});
  expect(travelPosition({...leg,status:'interrupted'},20,path)).toEqual({x:0,y:0});
});

test('keeps one map canvas when the floor and recorded moment change', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => new Response(JSON.stringify({
    sequence: url.includes('sequence=0') ? 0 : -1, time: 0, version:2, people: [], events: []
  }), {status: 200})));
  const user = userEvent.setup();
  const view = render(<HotelPlayback runId="run-1" lastMoment={0} />);
  await screen.findByText(/Start · paused/);
  await user.click(screen.getByRole('button', {name: 'Floor 1'}));
  await user.click(screen.getByRole('button', {name: 'Play recording'}));
  await waitFor(() => expect(screen.getByText(/1 \/ 1/)).toBeInTheDocument(), {timeout: 3000});
  expect(screen.getByLabelText('Hotel floor map').querySelectorAll('canvas')).toHaveLength(1);
  view.unmount();
});

test('playback clock advances between recorded timestamps and pause freezes travel progress', async () => {
  vi.useFakeTimers();
  vi.stubGlobal('fetch', vi.fn(async (url: string) => new Response(JSON.stringify({
    sequence: url.includes('sequence=0') ? 0 : -1,
    time: url.includes('sequence=0') ? 30 : 0,
    version: 2, people: [], events: []
  }), {status: 200})));
  render(<HotelPlayback runId="run-clock" lastMoment={0} />);
  await act(async () => { await Promise.resolve(); });
  fireEvent.click(screen.getByRole('button', {name:'Play recording'}));
  await act(async () => { await Promise.resolve(); });
  act(() => { vi.advanceTimersByTime(330); });
  expect(screen.getByText('Day 1 · 00:00:10')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', {name:'Pause playback'}));
  act(() => { vi.advanceTimersByTime(660); });
  expect(screen.getByText('Day 1 · 00:00:10')).toBeInTheDocument();
});
