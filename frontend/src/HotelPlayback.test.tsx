// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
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
import HotelPlayback from './components/HotelPlayback';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test('keeps one map canvas when the floor and recorded moment change', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => new Response(JSON.stringify({
    sequence: url.includes('sequence=0') ? 0 : -1, time: 0, people: [], events: []
  }), {status: 200})));
  const user = userEvent.setup();
  const view = render(<HotelPlayback runId="run-1" lastMoment={0} />);
  await screen.findByText('Start');
  await user.click(screen.getByRole('button', {name: 'Floor 1'}));
  await user.click(screen.getByRole('button', {name: 'Play recording'}));
  await waitFor(() => expect(screen.getByText('1 / 1')).toBeInTheDocument(), {timeout: 3000});
  expect(screen.getByLabelText('Hotel floor map').querySelectorAll('canvas')).toHaveLength(1);
  view.unmount();
});
