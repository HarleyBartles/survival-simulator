import assert from 'node:assert/strict'
import { test } from 'vitest'

import { buildRunCreationRequest, scenarioPopulationForDisplay } from './scenarioSelection'

const ordinary = { code: 'storm_hotel', label: 'Storm hotel', default: true,
  person_count: null, guest_count: null, staff_count: 11, experimental: false }
const experimental = {
  code: 'management_coverage_experimental', label: 'Management coverage - experimental shifts', default: false,
  person_count: 112, guest_count: 100, staff_count: 12, experimental: true,
  staff_room_count_options: [0, 6], staff_room_time_sharing_supported: true,
}

test('coverage population is displayed as fixed without changing the ordinary selection', () => {
  assert.equal(scenarioPopulationForDisplay(experimental, 12), 112)
  assert.equal(scenarioPopulationForDisplay(ordinary, 12), 12)
  assert.equal(scenarioPopulationForDisplay(ordinary, 100), 100)
})

test('run creation sends the selected scenario and exact fixed coverage population', () => {
  const request = buildRunCreationRequest({
    provider: 'scripted',
    scenarioCode: experimental.code,
    personCount: 30,
    scenarioDefinition: experimental,
    mealSlotCapacity: 4,
    mealPreparationSeconds: 900,
    seed: '7315',
  })

  assert.deepEqual(request, {
    provider: 'scripted',
    scenario: 'management_coverage_experimental',
    person_count: 112,
    meal_slot_capacity: 4,
    meal_preparation_seconds: 900,
    guest_room_cleaning_seconds: 600,
    reception_service_capacity: 1,
    seed: 7315,
  })
})

test('run creation forwards the selected room-cleaning duration', () => {
  const request = buildRunCreationRequest({
    provider: 'scripted',
    scenarioCode: ordinary.code,
    personCount: 12,
    scenarioDefinition: ordinary,
    mealSlotCapacity: 4,
    mealPreparationSeconds: 900,
    guestRoomCleaningSeconds: 900,
    seed: '',
  })

  assert.equal(request.guest_room_cleaning_seconds, 900)
})

test('run creation persists the selected reception service capacity', () => {
  const request = buildRunCreationRequest({
    provider: 'scripted', scenarioCode: ordinary.code, personCount: 12,
    scenarioDefinition: ordinary, mealSlotCapacity: 4, mealPreparationSeconds: 900,
    receptionServiceCapacity: 2, seed: '',
  })

  assert.equal(request.reception_service_capacity, 2)
})

test('ordinary scenario creation keeps its selected population', () => {
  const request = buildRunCreationRequest({
    provider: 'scripted',
    scenarioCode: ordinary.code,
    personCount: 12,
    scenarioDefinition: ordinary,
    mealSlotCapacity: 4,
    mealPreparationSeconds: 900,
    seed: '',
  })

  assert.equal(request.scenario, 'storm_hotel')
  assert.equal(request.person_count, 12)
})

test('time sharing is an explicit default-off coverage-run setting', () => {
  const base = {
    provider: 'scripted', scenarioCode: experimental.code, personCount: 112,
    scenarioDefinition: experimental, mealSlotCapacity: 4,
    mealPreparationSeconds: 900, staffRoomCount: 6, seed: '',
  }
  assert.equal(buildRunCreationRequest(base).staff_room_time_sharing_enabled, false)
  assert.equal(buildRunCreationRequest({ ...base, staffRoomTimeSharingEnabled: true })
    .staff_room_time_sharing_enabled, true)
  assert.equal(buildRunCreationRequest({ ...base, staffRoomCount: 0, staffRoomTimeSharingEnabled: true })
    .staff_room_time_sharing_enabled, undefined)
})
