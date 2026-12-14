export function scenarioPopulationForDisplay(scenarioDefinition, currentCount) {
  return scenarioDefinition?.person_count ?? currentCount
}

export function buildRunCreationRequest({
  provider,
  scenarioCode,
  personCount,
  scenarioDefinition,
  mealSlotCapacity,
  mealPreparationSeconds,
  staffRoomCount = 0,
  staffRoomTimeSharingEnabled = false,
  seed,
}) {
  const request = {
    provider,
    scenario: scenarioCode,
    person_count: scenarioDefinition?.person_count || personCount,
    meal_slot_capacity: mealSlotCapacity,
    meal_preparation_seconds: mealPreparationSeconds,
  }
  if (scenarioDefinition?.staff_room_count_options?.includes(staffRoomCount) && staffRoomCount > 0) {
    request.staff_room_count = staffRoomCount
  }
  if (scenarioDefinition?.staff_room_time_sharing_supported && staffRoomCount === 6) {
    request.staff_room_time_sharing_enabled = staffRoomTimeSharingEnabled === true
  }
  if (seed !== '') request.seed = Number(seed)
  return request
}
