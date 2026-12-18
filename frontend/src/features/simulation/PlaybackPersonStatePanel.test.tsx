import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import PlaybackPersonStatePanel from './PlaybackPersonStatePanel'

test('unknown historical coverage stays explicit and separate from current person state', () => {
  render(<PlaybackPersonStatePanel
    cursorLabel="Day 1 · 00:05:00 · through sequence 9"
    content={{ kind: 'status', message: 'Historical state unknown: outside declared coverage.' }}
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
