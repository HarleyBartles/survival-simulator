import assert from 'node:assert/strict'
import { test } from 'vitest'
import { advancePlayback, freezeEventWindow, movePlaybackCursor, type PlaybackEvent } from './eventPlayback'

const helpers = { advancePlayback, freezeEventWindow, movePlaybackCursor }

const requireHelper = <Name extends keyof typeof helpers>(name: Name) => {
  assert.equal(typeof helpers[name], 'function', `${name} must be exported`)
  return helpers[name]
}

const event = (sequence: number, time = 100): PlaybackEvent => ({ sequence, time, kind: `event_${sequence}`, clock: '18:00', actors: [] })

test('freezes a copied event window in persisted sequence order', () => {
  const freezeEventWindow = requireHelper('freezeEventWindow')
  const loaded: PlaybackEvent[] = [
    { ...event(9), actors: ['P9'], payload: { reason_code: 'late' } },
    event(3), event(5),
  ]
  const window = freezeEventWindow(loaded)

  loaded.push(event(11))
  const lastLoaded = loaded[0]
  assert.ok(lastLoaded)
  lastLoaded.actors.push('P10')
  if (lastLoaded.payload) lastLoaded.payload.reason_code = 'changed'

  assert.notEqual(window, loaded)
  assert.deepEqual(window.map((item) => item.sequence), [3, 5, 9])
  assert.ok(Object.isFrozen(window))
  const lastFrozen = window.at(-1)
  assert.ok(lastFrozen)
  assert.ok(Object.isFrozen(lastFrozen))
  assert.ok(Object.isFrozen(lastFrozen.actors))
  assert.equal(lastFrozen.payload?.reason_code, 'late')
})

test('steps same-time events by sequence and clamps at both window ends', () => {
  const movePlaybackCursor = requireHelper('movePlaybackCursor')
  const window = [event(3, 100), event(5, 100), event(9, 120)]

  assert.equal(movePlaybackCursor(window, 3, 1), 5)
  assert.equal(movePlaybackCursor(window, 5, 1), 9)
  assert.equal(movePlaybackCursor(window, 9, 1), 9)
  assert.equal(movePlaybackCursor(window, 3, -1), 3)
  assert.equal(movePlaybackCursor(window, 5, -1), 3)
  assert.equal(movePlaybackCursor([], 3, 1), null)
})

test('auto-step stops on the last loaded event without wrapping', () => {
  const advancePlayback = requireHelper('advancePlayback')
  const window = [event(3), event(5), event(9)]

  assert.deepEqual(advancePlayback(window, 3), { cursorSequence: 5, playing: true })
  assert.deepEqual(advancePlayback(window, 5), { cursorSequence: 9, playing: false })
  assert.deepEqual(advancePlayback(window, 9), { cursorSequence: 9, playing: false })
})

test('auto-step on an empty event window is stopped', () => {
  const advancePlayback = requireHelper('advancePlayback')

  assert.deepEqual(advancePlayback([], null), { cursorSequence: null, playing: false })
})

test('auto-step on a singleton window stays selected and stopped', () => {
  const advancePlayback = requireHelper('advancePlayback')
  const onlyEvent = [event(7)]

  assert.deepEqual(advancePlayback(onlyEvent, 7), { cursorSequence: 7, playing: false })
})
