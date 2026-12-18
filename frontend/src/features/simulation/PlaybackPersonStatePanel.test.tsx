import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { historicalPersonStateView } from '../../personStatePlayback'
import PlaybackPersonStatePanel from './PlaybackPersonStatePanel'
import { playbackPersonStateContent } from './playbackPersonStateContent'

test('unknown historical coverage stays explicit and separate from current person state', () => {
  const content = playbackPersonStateContent({
    personCode: 'guest-42',
    isPlaying: false,
    requestUrl: '/api/runs/1/people/guest-42/state-at/?time=300&sequence=9',
    projection: { key: 'guest-42:300:9', status: 'loaded', value: { known: false } },
    view: historicalPersonStateView({ known: false, reason: 'outside_declared_coverage' }),
  })

  render(<PlaybackPersonStatePanel
    cursorLabel="Day 1 · 00:05:00 · through sequence 9"
    content={content}
  />)

  expect(screen.getByRole('region', { name: 'Historical person state' })).toBeVisible()
  expect(screen.getByRole('status')).toHaveTextContent('Historical state unknown: outside declared coverage.')
  expect(screen.getByText(/map and person panel remain on current run state/i)).toBeVisible()
})

test('known historical projection renders its covered location, activity and source range', () => {
  render(<PlaybackPersonStatePanel
    cursorLabel="Day 1 · 00:05:00 · through sequence 9"
    content={{
      kind: 'facts', location: 'At Room A', activity: 'walk · running · travel',
      coverage: { contract_version: 1, from: 0, through: 400 },
    }}
  />)

  expect(screen.getByText('At Room A')).toBeVisible()
  expect(screen.getByText('walk · running · travel')).toBeVisible()
  expect(screen.getByText(/covered simulation seconds 0 through 400/i)).toBeVisible()
})
