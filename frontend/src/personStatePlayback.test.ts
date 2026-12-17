import assert from 'node:assert/strict'
import { test } from 'vitest'
import {
  createPlaybackRequestFence,
  historicalPersonStateView,
  personHistoryCode,
  personStateAtUrl,
  personStatePlaybackKey,
  requestHistoricalPersonState,
} from './personStatePlayback'

test('state-at request preserves the selected event time and exact same-time sequence cut', () => {
  const first = personStateAtUrl(12, 'guest 1', { time: 250, sequence: 3 })
  const second = personStateAtUrl(12, 'guest 1', { time: 250, sequence: 4 })

  assert.equal(first, '/api/runs/12/people/guest%201/state-at/?at=250&through_sequence=3')
  assert.equal(second, '/api/runs/12/people/guest%201/state-at/?at=250&through_sequence=4')
  assert.notEqual(
    personStatePlaybackKey(12, 'guest 1', { time: 250, sequence: 3 }, false),
    personStatePlaybackKey(12, 'guest 1', { time: 250, sequence: 4 }, false),
  )
})

test('malformed event cursor cannot form an as-of request', () => {
  assert.equal(personStateAtUrl(12, 'guest-1', { time: 250 }), null)
  assert.equal(personStateAtUrl(12, 'guest-1', { time: -1, sequence: 1 }), null)
})

test('history requests use the selected person code rather than the numeric UI id', () => {
  assert.equal(personHistoryCode({ id: 42, code: 'guest-042' }), 'guest-042')
  assert.equal(personHistoryCode({ id: 42 }), null)
})

test('historical state view uses the projection for location, travel leg, and activity', () => {
  const locations = [
    { id: 'room-a', name: 'Room A' },
    { id: 'corridor', name: 'Corridor' },
  ]
  assert.deepEqual(historicalPersonStateView({
    known: true,
    location: { state: 'at_location', value: 'room-a' },
    activity: { state: 'active', value: { code: 'walk', status: 'running', stage: 'travel' } },
    coverage: { contract_version: 1, from: 0, through: 400 },
  }, locations), {
    known: true,
    location: 'At Room A',
    activity: 'walk · running · travel',
    coverage: { contract_version: 1, from: 0, through: 400 },
  })
  assert.equal(historicalPersonStateView({
    known: true,
    location: { state: 'in_transit', value: { from: 'room-a', to: 'corridor' } },
    activity: { state: 'none', value: null },
  }, locations).location, 'In transit from Room A to Corridor')
})

test('unknown coverage remains unknown and is never filled from live state', () => {
  const view = historicalPersonStateView({
    known: false,
    reason: 'outside_declared_coverage',
    location: { state: 'unknown', value: null },
    activity: { state: 'unknown', value: null },
  })

  assert.deepEqual(view, { known: false, reason: 'outside declared coverage' })
})

test('starting playback invalidates a pending paused-cursor response', async () => {
  const fence = createPlaybackRequestFence()
  let resolveResponse: (value: unknown) => void = () => {}
  const response = new Promise((resolve) => { resolveResponse = resolve })
  let visible = null
  const cleanup = requestHistoricalPersonState({
    requestUrl: '/state-at?at=300&through_sequence=9',
    requestKey: personStatePlaybackKey(12, 'guest-1', { time: 300, sequence: 9 }, false),
    isPlaying: false,
    api: () => response,
    requestFence: fence,
    onProjection: (value) => { visible = value },
  })

  assert.ok(cleanup)
  cleanup()
  const playingRequestKey = personStatePlaybackKey(12, 'guest-1', { time: 300, sequence: 9 }, true)
  resolveResponse({ known: true, location: { state: 'at_location', value: 'room-a' } })
  await response
  await Promise.resolve()

  assert.ok(playingRequestKey)
  assert.ok(playingRequestKey.endsWith('true]'))
  assert.equal(visible, null)
})

test('playing playback does not start a history request', () => {
  let calls = 0
  const cleanup = requestHistoricalPersonState({
    requestUrl: '/state-at?at=300&through_sequence=9',
    requestKey: 'playing',
    isPlaying: true,
    api: () => { calls += 1; return Promise.resolve({ known: true }) },
    requestFence: createPlaybackRequestFence(),
    onProjection: () => assert.fail('playing state must not publish a projection'),
  })
  assert.equal(cleanup, undefined)
  assert.equal(calls, 0)
})

test('request failures stay visible as errors instead of substituting current state', async () => {
  let published = null
  requestHistoricalPersonState({
    requestUrl: '/state-at?at=300&through_sequence=9',
    requestKey: 'paused',
    isPlaying: false,
    api: () => Promise.reject(new Error('offline')),
    requestFence: createPlaybackRequestFence(),
    onProjection: (value) => { published = value },
  })
  await new Promise((resolve) => setImmediate(resolve))
  assert.deepEqual(published, { key: 'paused', status: 'error', message: 'offline' })
})
