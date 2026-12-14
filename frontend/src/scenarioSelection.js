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
  seed,
}) {
  const request = {
    provider,
    scenario: scenarioCode,
    person_count: scenarioDefinition?.person_count || personCount,
    meal_slot_capacity: mealSlotCapacity,
    meal_preparation_seconds: mealPreparationSeconds,
  }
  if (seed !== '') request.seed = Number(seed)
  return request
}
