export interface PlaybackEvent {
  sequence: number
  time: number
  kind: string
  clock: string
  actors: string[]
  location?: string | null
  payload?: { reason_code?: string; [key: string]: unknown }
  causal_event_sequence?: number | null
  causal_decision_id?: number | null
  [key: string]: unknown
}

function copyAndFreeze<T>(value: T): T {
  if (Array.isArray(value)) return Object.freeze(value.map(copyAndFreeze)) as T
  if (value && typeof value === 'object') {
    return Object.freeze(Object.fromEntries(
      Object.entries(value).map(([key, item]) => [key, copyAndFreeze(item)]),
    )) as T
  }
  return value
}

export function freezeEventWindow(events: readonly PlaybackEvent[] | null | undefined): readonly PlaybackEvent[] {
  const bySequence = new Map()
  for (const event of Array.isArray(events) ? events : []) {
    if (!Number.isInteger(event?.sequence)) continue
    bySequence.set(event.sequence, copyAndFreeze(event))
  }
  return Object.freeze([...bySequence.values()].sort((left, right) => left.sequence - right.sequence))
}

export function movePlaybackCursor(events: readonly PlaybackEvent[], currentSequence: number | null, direction: number): number | null {
  if (!events.length) return null
  const step = Math.sign(direction)
  const currentIndex = events.findIndex((event) => event.sequence === currentSequence)
  if (currentIndex < 0) return step < 0 ? events[events.length - 1].sequence : events[0].sequence
  if (step === 0) return currentSequence
  const nextIndex = Math.max(0, Math.min(events.length - 1, currentIndex + step))
  return events[nextIndex].sequence
}

export function advancePlayback(events: readonly PlaybackEvent[], currentSequence: number | null): { cursorSequence: number | null; playing: boolean } {
  if (!events.length) return { cursorSequence: null, playing: false }
  const cursorSequence = movePlaybackCursor(events, currentSequence, 1)
  const atEnd = cursorSequence === events[events.length - 1].sequence
  return { cursorSequence, playing: cursorSequence !== currentSequence && !atEnd }
}
