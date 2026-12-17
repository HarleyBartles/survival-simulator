interface PersonCodeSource { code?: string; id?: number | string }
interface HistoricalLocation { id: string; name?: string }
export interface HistoricalProjection {
  known: boolean
  reason?: string
  location?: { state: string; value?: unknown }
  activity?: { state: string; value?: { code?: string; kind?: string; status?: string; stage?: string } | null }
  coverage?: { contract_version: number; from: number; through: number } | null
}
export interface ProjectionResult {
  key: string | null
  status: 'loaded' | 'error'
  value?: unknown
  message?: string
}
interface EventCursor { time?: number; sequence?: number }

export function personStateAtUrl(runId: number | null | undefined, personCode: string | null, event: EventCursor | null | undefined): string | null {
  const time = event?.time
  const sequence = event?.sequence
  if (typeof runId !== 'number' || !Number.isInteger(runId) || runId < 1 || !personCode
      || typeof time !== 'number' || !Number.isSafeInteger(time) || time < 0
      || typeof sequence !== 'number' || !Number.isSafeInteger(sequence) || sequence < 1) return null

  const query = new URLSearchParams({
    at: String(time),
    through_sequence: String(sequence),
  })
  return `/api/runs/${runId}/people/${encodeURIComponent(personCode)}/state-at/?${query}`
}

export function personHistoryCode(person: PersonCodeSource | null | undefined): string | null {
  return typeof person?.code === 'string' && person.code ? person.code : null
}

export function personStatePlaybackKey(runId: number | null | undefined, personCode: string | null, event: EventCursor | null | undefined, isPlaying: boolean): string | null {
  const time = event?.time
  const sequence = event?.sequence
  if (!runId || !personCode || typeof time !== 'number' || !Number.isSafeInteger(time)
      || typeof sequence !== 'number' || !Number.isSafeInteger(sequence)) return null
  return JSON.stringify([runId, personCode, time, sequence, Boolean(isPlaying)])
}

export function createPlaybackRequestFence() {
  let generation = 0
  return {
    begin() {
      const requestGeneration = ++generation
      return {
        isCurrent: () => generation === requestGeneration,
        invalidate: () => {
          if (generation === requestGeneration) generation += 1
        },
      }
    },
  }
}

export function requestHistoricalPersonState({
  requestUrl, requestKey, isPlaying, api, requestFence, onProjection,
}: {
  requestUrl: string | null
  requestKey: string | null
  isPlaying: boolean
  api: (url: string) => Promise<unknown>
  requestFence: ReturnType<typeof createPlaybackRequestFence>
  onProjection: (projection: ProjectionResult) => void
}): (() => void) | undefined {
  if (!requestUrl || isPlaying) return undefined
  const request = requestFence.begin()
  api(requestUrl)
    .then((value) => {
      if (request.isCurrent()) onProjection({ key: requestKey, status: 'loaded', value })
    })
    .catch((reason: unknown) => {
      const message = reason instanceof Error ? reason.message : 'Historical state request failed.'
      if (request.isCurrent()) onProjection({ key: requestKey, status: 'error', message })
    })
  return () => request.invalidate()
}

export function historicalPersonStateView(projection: HistoricalProjection | null | undefined, locations: HistoricalLocation[] = []) {
  if (!projection?.known) {
    const reason = projection?.reason
      ? projection.reason.replaceAll('_', ' ')
      : 'coverage is unavailable'
    return { known: false, reason }
  }

  const locationName = (code: string | null | undefined) => locations.find((item) => item.id === code)?.name || code || 'Unknown'
  const locationState = projection.location?.state
  let location
  if (locationState === 'at_location') {
    const code = typeof projection.location?.value === 'string' ? projection.location.value : null
    location = `At ${locationName(code)}`
  } else if (locationState === 'in_transit') {
    const value = projection.location?.value
    const leg = value && typeof value === 'object' ? value as { from?: string; to?: string } : {}
    location = `In transit from ${locationName(leg.from)} to ${locationName(leg.to)}`
  } else {
    location = 'Unknown location'
  }

  const activityState = projection.activity?.state
  let activity
  if (activityState === 'none') {
    activity = 'None recorded'
  } else if (activityState === 'active' && projection.activity?.value) {
    const active = projection.activity.value
    activity = [active.code || active.kind || 'Activity', active.status, active.stage]
      .filter(Boolean).join(' · ')
  } else {
    activity = 'Unknown activity'
  }

  return { known: true, location, activity, coverage: projection.coverage || null }
}
