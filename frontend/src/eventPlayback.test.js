import assert from 'node:assert/strict'
import test from 'node:test'

let helpers = {}
try {
  helpers = await import('./eventPlayback.js')
} catch (error) {
  if (error.code !== 'ERR_MODULE_NOT_FOUND') throw error
}

const requireHelper = (name) => {
  assert.equal(typeof helpers[name], 'function', `${name} must be exported`)
  return helpers[name]
}

const event = (sequence, time = 100) => ({ sequence, time, kind: `event_${sequence}` })

test('freezes a copied event window in persisted sequence order', () => {
  const freezeEventWindow = requireHelper('freezeEventWindow')
  const loaded = [
    { ...event(9), actors: ['P9'], payload: { reason_code: 'late' } },
    event(3), event(5),
  ]
  const window = freezeEventWindow(loaded)

  loaded.push(event(11))
  loaded[0].actors.push('P10')
  loaded[0].payload.reason_code = 'changed'

  assert.notEqual(window, loaded)
  assert.deepEqual(window.map((item) => item.sequence), [3, 5, 9])
  assert.ok(Object.isFrozen(window))
  assert.ok(Object.isFrozen(window.at(-1)))
  assert.ok(Object.isFrozen(window.at(-1).actors))
  assert.equal(window.at(-1).payload.reason_code, 'late')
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
