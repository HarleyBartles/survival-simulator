import assert from 'node:assert/strict'
import test from 'node:test'

import { floorOptions, floorView } from './floorUtils.js'

test('floor selector and map view handle numeric floor ten', () => {
  const run = {
    locations: [
      { id: 'lobby', floor: 0 },
      { id: 'room-1', floor: 1 },
      { id: 'corridor-2', floor: 2 },
      { id: 'room-10', floor: 10 },
      { id: 'corridor-10', floor: 10 },
    ],
    connections: [
      { origin: 'corridor-10', destination: 'room-10' },
      { origin: 'corridor-10', destination: 'lobby' },
      { origin: 'room-1', destination: 'lobby' },
    ],
  }

  assert.deepEqual(floorOptions(run.locations), [
    { value: 0, label: 'Floor 0' },
    { value: 1, label: 'Floor 1' },
    { value: 2, label: 'Floor 2' },
    { value: 10, label: 'Floor 10' },
  ])
  const view = floorView(run, 10)
  assert.deepEqual(view.visibleLocations.map((location) => location.id), ['room-10', 'corridor-10'])
  assert.deepEqual(view.visibleConnections, [{ origin: 'corridor-10', destination: 'room-10' }])
})
