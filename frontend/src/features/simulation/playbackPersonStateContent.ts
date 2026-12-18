import { historicalPersonStateView, type ProjectionResult } from '../../personStatePlayback'

export type PlaybackPersonStateContent =
  | { kind: 'instruction'; message: string }
  | { kind: 'status'; message: string }
  | {
      kind: 'facts'
      location: string | undefined
      activity: string | undefined
      coverage: { contract_version: number; from: number; through: number } | null | undefined
    }

type HistoricalPersonStateView = ReturnType<typeof historicalPersonStateView>

export function playbackPersonStateContent({ personCode, isPlaying, requestUrl, projection, view }: {
  personCode: string | null
  isPlaying: boolean
  requestUrl: string | null
  projection: ProjectionResult | null
  view: HistoricalPersonStateView | null
}): PlaybackPersonStateContent {
  if (!personCode) return { kind: 'instruction', message: 'Select a person to inspect their covered historical state.' }
  if (isPlaying) return { kind: 'instruction', message: 'Pause playback to inspect the selected person at this cursor.' }
  if (!requestUrl) return { kind: 'status', message: 'The selected event has no valid history cursor.' }
  if (projection?.status === 'error') return { kind: 'status', message: `Historical state unavailable: ${projection.message}` }
  if (!projection) return { kind: 'status', message: 'Loading covered history…' }
  if (!view) return { kind: 'status', message: 'Historical state unavailable.' }
  if (!view.known) return { kind: 'status', message: `Historical state unknown: ${view.reason}.` }
  return { kind: 'facts', location: view.location, activity: view.activity, coverage: view.coverage }
}
