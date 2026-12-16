export function personStateAtUrl(runId, personCode, event) {
  if (!Number.isInteger(runId) || runId < 1 || typeof personCode !== 'string' || !personCode
      || !Number.isSafeInteger(event?.time) || event.time < 0
      || !Number.isSafeInteger(event?.sequence) || event.sequence < 1) return null

  const query = new URLSearchParams({
    at: String(event.time),
    through_sequence: String(event.sequence),
  })
  return `/api/runs/${runId}/people/${encodeURIComponent(personCode)}/state-at/?${query}`
}

export function personHistoryCode(person) {
  return typeof person?.code === 'string' && person.code ? person.code : null
}

export function personStatePlaybackKey(runId, personCode, event, isPlaying) {
  if (!runId || !personCode || !Number.isSafeInteger(event?.time)
      || !Number.isSafeInteger(event?.sequence)) return null
  return JSON.stringify([runId, personCode, event.time, event.sequence, Boolean(isPlaying)])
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
}) {
  if (!requestUrl || isPlaying) return undefined
  const request = requestFence.begin()
  api(requestUrl)
    .then((value) => {
      if (request.isCurrent()) onProjection({ key: requestKey, status: 'loaded', value })
    })
    .catch((reason) => {
      if (request.isCurrent()) onProjection({ key: requestKey, status: 'error', message: reason.message })
    })
  return () => request.invalidate()
}

export function historicalPersonStateView(projection, locations = []) {
  if (!projection?.known) {
    const reason = projection?.reason
      ? projection.reason.replaceAll('_', ' ')
      : 'coverage is unavailable'
    return { known: false, reason }
  }

  const locationName = (code) => locations.find((item) => item.id === code)?.name || code || 'Unknown'
  const locationState = projection.location?.state
  let location
  if (locationState === 'at_location') {
    location = `At ${locationName(projection.location.value)}`
  } else if (locationState === 'in_transit') {
    const leg = projection.location.value || {}
    location = `In transit from ${locationName(leg.from)} to ${locationName(leg.to)}`
  } else {
    location = 'Unknown location'
  }

  const activityState = projection.activity?.state
  let activity
  if (activityState === 'none') {
    activity = 'None recorded'
  } else if (activityState === 'active' && projection.activity.value) {
    const active = projection.activity.value
    activity = [active.code || active.kind || 'Activity', active.status, active.stage]
      .filter(Boolean).join(' · ')
  } else {
    activity = 'Unknown activity'
  }

  return { known: true, location, activity, coverage: projection.coverage || null }
}
