export type PlaybackPersonStateContent =
  | { kind: 'instruction'; message: string }
  | { kind: 'status'; message: string }
  | {
      kind: 'facts'
      location: string | undefined
      activity: string | undefined
      coverage: { contract_version: number; from: number; through: number } | null | undefined
    }

interface PlaybackPersonStatePanelProps {
  cursorLabel: string
  content: PlaybackPersonStateContent
}

export default function PlaybackPersonStatePanel({ cursorLabel, content }: PlaybackPersonStatePanelProps) {
  return <section className="historical-person-state" aria-label="Historical person state">
    <div className="historical-person-state-head">
      <strong>Selected person at this event</strong>
      <small>{cursorLabel}</small>
    </div>
    {content.kind === 'instruction' ? <p>{content.message}</p>
      : content.kind === 'status' ? <p role="status">{content.message}</p>
        : <div className="historical-person-state-facts" aria-live="polite">
          <span><small>LOCATION</small><strong>{content.location}</strong></span>
          <span><small>ACTIVITY</small><strong>{content.activity}</strong></span>
          {content.coverage && <small className="historical-person-state-coverage">
            Contract {content.coverage.contract_version}; covered simulation seconds {content.coverage.from}
            {' through '}{content.coverage.through}.
          </small>}
        </div>}
    <p className="historical-person-state-boundary">
      This projection uses source-linked history at the selected cursor. The map and person panel remain on current run state.
    </p>
  </section>
}
