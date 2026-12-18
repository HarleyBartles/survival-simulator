export interface ScenarioDefinition {
  code: string
  label?: string
  default?: boolean
  guest_count: number | null
  staff_count: number | null
  schedule?: string
  experimental?: boolean
  person_count: number | null
  staff_room_count_options?: number[]
  staff_room_time_sharing_supported?: boolean
}

export interface RunCreationInput {
  provider: string
  scenarioCode: string
  personCount: number
  scenarioDefinition?: ScenarioDefinition | null
  mealSlotCapacity: number
  mealPreparationSeconds: number
  guestRoomCleaningSeconds?: number
  receptionServiceCapacity?: number
  staffRoomCount?: number
  staffRoomTimeSharingEnabled?: boolean
  seed: string
}

export function scenarioPopulationForDisplay(scenarioDefinition: ScenarioDefinition | null | undefined, currentCount: number): number {
  return scenarioDefinition?.person_count ?? currentCount
}

export function buildRunCreationRequest({
  provider,
  scenarioCode,
  personCount,
  scenarioDefinition,
  mealSlotCapacity,
  mealPreparationSeconds,
  guestRoomCleaningSeconds = 600,
  receptionServiceCapacity = 1,
  staffRoomCount = 0,
  staffRoomTimeSharingEnabled = false,
  seed,
}: RunCreationInput): Record<string, string | number | boolean> {
  const request: Record<string, string | number | boolean> = {
    provider,
    scenario: scenarioCode,
    person_count: scenarioDefinition?.person_count || personCount,
    meal_slot_capacity: mealSlotCapacity,
    meal_preparation_seconds: mealPreparationSeconds,
    guest_room_cleaning_seconds: guestRoomCleaningSeconds,
    reception_service_capacity: receptionServiceCapacity,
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
