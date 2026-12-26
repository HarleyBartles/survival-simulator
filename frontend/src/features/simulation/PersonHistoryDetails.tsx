import type { PersonDetail } from '../../app/simulationTypes'

type HistoryStream = 'decisions' | 'activities' | 'events'

function formatMealWindowTime(value: number) {
  const secondsIntoDay = ((value % 86400) + 86400) % 86400
  const hour = Math.floor(secondsIntoDay / 3600)
  const minute = Math.floor((secondsIntoDay % 3600) / 60)
  return `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`
}

function formatMealWindows(windows: Record<string, { start_seconds: number; end_seconds: number }>) {
  const labels: Record<string, string> = {
    breakfast: 'Breakfast',
    lunch: 'Lunch',
    dinner: 'Dinner',
  }
  const order = ['breakfast', 'lunch', 'dinner']
  return Object.entries(windows)
    .sort(([left], [right]) => order.indexOf(left) - order.indexOf(right))
    .map(([window, times]) => `${labels[window] || window.replaceAll('_', ' ')} ${formatMealWindowTime(times.start_seconds)} to ${formatMealWindowTime(times.end_seconds)}`)
    .join(' · ')
}

interface PersonHistoryDetailsProps {
  detail: PersonDetail | null
  visibleHistoryCount: Record<'decision_history' | 'activities' | 'events', number>
  historyLoading: Record<string, boolean>
  historyError: string
  formatSimulationTime: (value: number | null | undefined) => string
  onLoadOlder: (stream: HistoryStream) => void | Promise<void>
}

export default function PersonHistoryDetails({ detail, visibleHistoryCount, historyLoading,
  historyError, formatSimulationTime, onLoadOlder }: PersonHistoryDetailsProps) {
  return (
    <div className="detail-scroll">
      <h3>Recent meal history</h3>
      {!detail ? <p className="muted">Loading meal history…</p>
        : !detail.meal_history?.length ? <p className="muted">No meal orders recorded.</p>
          : <div className="fact-list">{[...detail.meal_history].reverse().map((meal, index) =>
            <article className="fact-card" key={`meal-${index}`}>
              <div className="fact-main"><strong>{meal.service_window.replaceAll('_', ' ')} · {meal.status.replaceAll('_', ' ')}</strong>
                <span>{meal.service_location}</span></div>
              <div className="fact-source">Order / seat {formatSimulationTime(meal.requested_at)}
                {meal.ready_at != null && ` · ready ${formatSimulationTime(meal.ready_at)}`}
                {meal.served_at != null && ` · finished ${formatSimulationTime(meal.served_at)}`}</div>
              <div className="fact-source">Activity {meal.activity_status.replaceAll('_', ' ')}
                {meal.causal_decision_id ? ` · decision ${meal.causal_decision_id}` : ''}
                {meal.causal_event_sequence ? ` · event ${meal.causal_event_sequence}` : ''}</div>
            </article>)}</div>}
      <h3>Reception service history</h3>
      {!detail ? <p className="muted">Loading reception history…</p>
        : !detail.reception_service_history?.length ? <p className="muted">No reception questions recorded.</p>
          : <div className="fact-list">{[...detail.reception_service_history].reverse().map((request) =>
            <article className="fact-card" key={`reception-${request.id}`}>
              <div className="fact-main"><strong>{request.question_code.replaceAll('_', ' ')} · {request.status.replaceAll('_', ' ')}</strong>
                <span>{request.observed_busy ? 'Desk appeared busy or unattended' : 'Desk appeared available'}</span></div>
              <div className="fact-source">Joined {formatSimulationTime(request.queued_at)} · {request.observed_queue_ahead}
                {request.observed_queue_ahead === 1 ? ' person' : ' people'} ahead when you joined
                {request.remaining_seconds != null && ` · ${request.remaining_seconds}s wait budget left`}</div>
              {request.service_started_at != null && <div className="fact-source">Service began {formatSimulationTime(request.service_started_at)}</div>}
              {request.response && typeof request.response === 'object' && <div className="fact-source">{request.response.result === 'reported_status'
                ? `Latest report known to reception: ${request.response.status} · describes ${formatSimulationTime(request.response.effective_at)}`
                : request.response.message}</div>}
              {request.source_event_sequence && <div className="fact-source">Source event {request.source_event_sequence}</div>}
              {request.response_event_sequence && <div className="fact-source">Delivered event {request.response_event_sequence}</div>}
            </article>)}</div>}
      <h3>Communicated meal hours</h3>
      {!detail ? <p className="muted">Loading communication history…</p>
        : !detail.meal_schedule_communications?.length
          ? <p className="muted">No restaurant meal hours have been communicated to this person.</p>
          : <div className="fact-list">{[...detail.meal_schedule_communications].reverse().map((communication) =>
            <article className="fact-card" key={`meal-hours-${communication.source_event_sequence}`}>
              <div className="fact-main"><strong>Restaurant meal schedule</strong>
                <span>Communicated by {communication.sender_name}</span></div>
              <div className="fact-source">{formatMealWindows(communication.meal_service_windows)}</div>
              <div className="fact-source">Communicated {formatSimulationTime(communication.communicated_at)}
                {' · '}source event {communication.source_event_sequence}</div>
            </article>)}</div>}
      <h3>Current understanding</h3>
      {!detail ? <p className="muted">Loading personal understanding…</p>
        : !detail.known_understanding?.length ? <p className="muted">No current claims are recorded.</p>
          : <div className="fact-list">{detail.known_understanding.map((claim, index) =>
            <article className="fact-card" key={`${claim.subject_kind}-${claim.subject_id}-${claim.predicate}-${index}`}>
              <div className="fact-main"><strong>{claim.subject_id} · {claim.predicate.replaceAll('_', ' ')}</strong>
                <span>{claim.status === 'disputed' ? 'Disputed' : claim.status === 'corrected' ? 'Corrected' : 'Consistent'}
                  {claim.status !== 'disputed' && ` · ${typeof claim.value === 'string' ? claim.value : JSON.stringify(claim.value)}`}</span></div>
              <div className="fact-source">Describes {formatSimulationTime(claim.effective_at)}</div>
              {claim.evidence.map((source, sourceIndex) =>
                <div className="fact-source" key={`${source.source}-${sourceIndex}`}>
                  {source.value} · {source.kind} by {source.source} · learned {formatSimulationTime(typeof source.learned_at === 'number' ? source.learned_at : undefined)}
                  {source.source_event_sequence ? ` · event ${source.source_event_sequence}` : ''}
                  {source.corrects_event_sequence ? ` · corrects event ${source.corrects_event_sequence}` : ''}
                </div>)}</article>)}</div>}
      <h3>Evidence available to this person</h3>
      {!detail ? <p className="muted">Loading personal evidence…</p>
        : detail.known_evidence.length === 0 ? <p className="muted">No evidence recorded yet.</p>
          : <div className="fact-list">{detail.known_evidence.slice(-12).reverse().map((fact, index) =>
            <article className="fact-card" key={`${fact.predicate}-${index}`}>
              <div className="fact-main"><strong>
                {fact.subject_kind.replaceAll('_', ' ')} · {fact.subject_id} · {fact.predicate.replaceAll('_', ' ')}
              </strong>
                <span>{typeof fact.value === 'string' ? fact.value : JSON.stringify(fact.value)}</span></div>
              <div className="fact-source">{fact.kind} · {fact.source} · learned {formatSimulationTime(fact.learned_at)} · refers to {formatSimulationTime(fact.effective_at)}{fact.source_event_sequence ? ` · event ${fact.source_event_sequence}` : ''}{fact.corrects_event_sequence ? ` · corrects event ${fact.corrects_event_sequence}` : ''}</div>
            </article>)}</div>}
      <h3>Pressure deferrals</h3>
      {!detail ? <p className="muted">Loading pressure state…</p>
        : Object.keys(detail.pressure_deferrals || {}).length === 0
          ? <p className="muted">No active pressure deferrals.</p>
          : <div className="fact-list">{Object.entries(detail.pressure_deferrals).map(([pressure, state]) =>
            <article className="fact-card" key={pressure}>
              <div className="fact-main"><strong>{pressure.replaceAll('_', ' ')}</strong>
                <span>{state.review_at == null ? 'Review due' : `Review at ${formatSimulationTime(state.review_at)}`}</span></div>
              <div className="fact-source">Deferred {state.repeat_count} time{state.repeat_count === 1 ? '' : 's'}</div>
            </article>)}</div>}
      <h3>Decision and activity trail</h3>
      {!detail ? null : <div className="fact-list">
        {detail.decision_history.slice(-visibleHistoryCount.decision_history).reverse().map((item, index) => {
          const evidence = item.provider_evidence
          const rawAttempts = evidence?.attempts
          const attempts = Array.isArray(rawAttempts)
            ? rawAttempts.filter((attempt) => attempt && typeof attempt.provider === 'string'
              && attempt.provider.trim() && typeof attempt.outcome === 'string' && attempt.outcome.trim())
            : []
          const winner = evidence?.winner
          const winnerProvider = typeof winner?.provider === 'string' && winner.provider.trim()
            ? winner.provider
            : null
          const winnerTitle = evidence?.resolution === 'engine_sole_option'
            ? 'Engine resolved the sole eligible option (100%)'
            : winnerProvider
              ? `Selected by ${winnerProvider}${typeof winner?.model === 'string' && winner.model ? ` · ${winner.model}` : ''}`
              : Array.isArray(rawAttempts) && rawAttempts.length > 0 && attempts.length !== rawAttempts.length
                ? 'Provider evidence incomplete'
                : rawAttempts === undefined || Array.isArray(rawAttempts)
                  ? 'Provider attempts'
                  : 'Provider evidence unavailable'
          return <article className="fact-card" key={`d-${item.id ?? index}`}>
            <div className="fact-main"><strong>{item.selected_option?.label || item.answer?.option_id || 'Choice pending'}</strong>
              <span>{item.status} · {item.time}s</span></div>
            <div className="fact-source">{item.reasons?.join(' · ')}</div>
            {evidence && <div className="provider-attempt-list">
              <strong>{winnerTitle}</strong>
              {rawAttempts === undefined || (Array.isArray(rawAttempts) && rawAttempts.length === 0)
                ? <span>No provider attempt recorded</span>
                : !Array.isArray(rawAttempts)
                  ? <span>Provider attempt details unavailable</span>
                  : <>
                    {attempts.map((attempt, attemptIndex) => <span key={`${attempt.provider}-${attemptIndex}`}>
                      {attempt.provider}{typeof attempt.model === 'string' && attempt.model ? ` · ${attempt.model}` : ''} · {attempt.outcome}
                      {Number.isFinite(attempt.elapsed_ms) ? ` · ${attempt.elapsed_ms}ms` : ''}
                      {attempt.usage && Number.isFinite(attempt.usage.input_tokens) && Number.isFinite(attempt.usage.output_tokens)
                        ? ` · ${attempt.usage.input_tokens} in / ${attempt.usage.output_tokens} out` : ''}
                    </span>)}
                    {attempts.length !== rawAttempts.length && <span>Some provider attempt details are unavailable</span>}
                  </>}
            </div>}
          </article>
        })}
        {detail.activities.slice(-visibleHistoryCount.activities).reverse().map((item, index) => <article className="fact-card" key={`a-${item.id ?? index}`}>
          <div className="fact-main"><strong>{item.activity_code || item.kind}</strong><span>{item.status}</span></div>
          <div className="fact-source">Started {item.started_at}s · caused by decision {item.causal_decision_id || '—'}</div>
        </article>)}
        {detail.events.slice(-visibleHistoryCount.events).reverse().map((item) =>
          <article className="fact-card" key={`person-event-${item.sequence}`}>
          <div className="fact-main"><strong>{item.kind?.replaceAll('_', ' ')}</strong>
              <span>{formatSimulationTime(item.time)}</span></div>
            <div className="fact-source">Recorded event involving this person
              {item.is_staff_task_offer_event ? ' · staff-work offer event' : ''}
              {item.is_pressure_deferral_event ? ' · pressure deferral event' : ''}
              {item.causal_event_sequence ? ` · follows event ${item.causal_event_sequence}` : ''}
              {item.causal_decision_id ? ` · decision ${item.causal_decision_id}` : ''}</div>
          </article>)}
        {(detail.history_has_older?.decision_history
          || visibleHistoryCount.decision_history < detail.decision_history.length) && <button className="control-button"
          disabled={historyLoading.decisions} onClick={() => onLoadOlder('decisions')}>
          {historyLoading.decisions ? 'Loading older decisions…' : 'Load older decisions'}
        </button>}
        {(detail.history_has_older?.activities
          || visibleHistoryCount.activities < detail.activities.length) && <button className="control-button"
          disabled={historyLoading.activities} onClick={() => onLoadOlder('activities')}>
          {historyLoading.activities ? 'Loading older activities…' : 'Load older activities'}
        </button>}
        {(detail.history_has_older?.events
          || visibleHistoryCount.events < detail.events.length) && <button className="control-button"
          disabled={historyLoading.events} onClick={() => onLoadOlder('events')}>
          {historyLoading.events ? 'Loading older recorded events…' : 'Load older recorded events involving this person'}
        </button>}
        {historyError && <p className="error-message">{historyError}</p>}
      </div>}
      {detail && detail.room_visits.length > 0 && <>
        <h3>Housekeeping visits</h3>
        <div className="fact-list">{[...detail.room_visits].reverse().map((visit, index) =>
          <article className="fact-card" key={`${visit.id}-${visit.role}-${index}`}>
            <div className="fact-main"><strong>{visit.room} · {visit.status.replaceAll('_', ' ')}</strong>
              <span>{visit.role === 'occupant' ? visit.response.replaceAll('_', ' ') : 'Requester'}</span></div>
            <div className="fact-source">Requested {formatSimulationTime(visit.requested_at)}
              {visit.latest_outcome && ` · ${visit.latest_outcome.outcome.replaceAll('_', ' ')} at ${formatSimulationTime(visit.latest_outcome.time)}`}
            </div>
          </article>)}</div>
      </>}
    </div>
  )
}
