import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import HotelMap from '../features/simulation/HotelMap'
import type { SimulationRun } from '../app/simulationTypes'

const run: SimulationRun = {
  id: 42,
  status: 'running',
  scenario: 'storm_hotel',
  seed: 1,
  bootstrap_ruleset: 'v1',
  provider: 'jev',
  meal_slot_capacity: 4,
  meal_preparation_seconds: 900,
  meal_eating_seconds: 600,
  guest_room_cleaning_seconds: 600,
  clock: '18:00:00',
  day: 1,
  simulation_time: 64800,
  revision: 1,
  counts: { people: 1, events: 0, activities: 0, evidence: 0 },
  pending_decisions: [],
  people: [{
    id: 7,
    name: 'Mira Vale',
    role: 'guest',
    floor: 0,
    location_id: 'lobby',
    location_name: 'Lobby',
    needs: {},
  }],
  locations: [{
    id: 'lobby',
    floor: 0,
    name: 'Lobby',
    occupant_capacity: 2,
    map_geometry: { x: 0, y: 0, width: 240, height: 160 },
    marker_grid: {
      slots: [{ x: 24, y: 36 }],
      overflow_count: 0,
      display_count: 1,
      marker_radius: 6,
      selected_marker_radius: 8,
    },
  }],
  connections: [],
  events: [],
  staff_tasks: [],
  decision_input_signals: [],
}

test('hotel map marker selects its person by mouse, Enter, and Space', async () => {
  class ResizeObserverMock {
    observe = vi.fn()
    disconnect = vi.fn()
  }
  vi.stubGlobal('ResizeObserver', ResizeObserverMock)
  const user = userEvent.setup()
  const selectPerson = vi.fn()
  const view = render(<HotelMap run={run} floor={0} onSelectPerson={selectPerson} selectedId={null} />)

  try {
    expect(screen.getByRole('img', { name: 'Top-down hotel floor 0' })).toBeVisible()
    const marker = screen.getByRole('button', { name: 'Mira Vale, Guest, available' })
    await user.click(marker)
    expect(selectPerson).toHaveBeenNthCalledWith(1, 7)
    marker.focus()
    await user.keyboard('{Enter}')
    expect(selectPerson).toHaveBeenNthCalledWith(2, 7)

    marker.focus()
    const spaceKeydownWasNotCancelled = fireEvent.keyDown(marker, { key: ' ', code: 'Space' })
    expect(selectPerson).toHaveBeenCalledTimes(2)
    fireEvent.keyUp(marker, { key: ' ', code: 'Space' })
    expect(selectPerson).toHaveBeenNthCalledWith(3, 7)
    expect(spaceKeydownWasNotCancelled).toBe(false)
    expect(selectPerson).toHaveBeenCalledTimes(3)
  } finally {
    view.unmount()
    vi.unstubAllGlobals()
  }
})
