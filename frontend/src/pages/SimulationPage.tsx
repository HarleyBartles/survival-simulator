import { useEffect, useMemo, useRef, useState, type Dispatch, type SetStateAction } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { PlaybackEvent } from '../eventPlayback'
import { floorOptions } from '../floorUtils'
import { createPlaybackRequestFence, historicalPersonStateView, personHistoryCode, personStateAtUrl, personStatePlaybackKey, requestHistoricalPersonState, type HistoricalProjection, type ProjectionResult } from '../personStatePlayback'
import { getHistoricalPersonState, getPersonHistoryPage } from '../app/simulationApi'
import type { ProviderDefinition } from '../app/simulationApi'
import type { Decision, EventHistory, HistoryRecord, Person, PersonDetail, SimulationRun } from '../app/simulationTypes'
import HotelMap from '../features/simulation/HotelMap'
import PersonHistoryDetails from '../features/simulation/PersonHistoryDetails'
import PlaybackPersonStatePanel from '../features/simulation/PlaybackPersonStatePanel'
import { playbackPersonStateContent } from '../features/simulation/playbackPersonStateContent'
import SimulationPageFrame from './SimulationPage.styles'

function errorMessage(reason: unknown): string {
  return reason instanceof Error ? reason.message : 'The request failed.'
}
function displayPressure(value: number) {
  return `${Math.round(value * 100)}%`
}

function formatClock(value: number | undefined | null) {
  const total = Math.max(0, Math.floor(value || 0))
  const day = Math.floor(total / 86400) + 1
  const withinDay = total % 86400
  const hour = Math.floor(withinDay / 3600)
  const minute = Math.floor((withinDay % 3600) / 60)
  const second = withinDay % 60
  return `Day ${day} · ${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}:${String(second).padStart(2, '0')}`
}

function formatSimulationTime(value: number | null | undefined) {
  const time = value ?? 0
  const day = Math.floor(time / 86400) + 1
  const secondsIntoDay = ((time % 86400) + 86400) % 86400
  const hour = Math.floor(secondsIntoDay / 3600)
  const minute = Math.floor((secondsIntoDay % 3600) / 60)
  const second = secondsIntoDay % 60
  return `Day ${day} ${[hour, minute, second].map((part) => String(part).padStart(2, '0')).join(':')}`
}

function PlaybackPersonState({ runId, person, event, isPlaying, locations }: {
  runId: number
  person?: SimulationRun['people'][number]
  event: PlaybackEvent
  isPlaying: boolean
  locations: SimulationRun['locations']
}) {
  const [projection, setProjection] = useState<ProjectionResult | null>(null)
  const queryClient = useQueryClient()
  const requestFence = useMemo(() => createPlaybackRequestFence(), [])
  const personCode = personHistoryCode(person)
  const requestKey = personStatePlaybackKey(runId, personCode, event, isPlaying)
  const requestUrl = personStateAtUrl(runId, personCode, event)

  useEffect(() => {
    return requestHistoricalPersonState({
      requestUrl, requestKey, isPlaying,
      api: (url) => queryClient.fetchQuery({ queryKey: ['historical-person-state', url], queryFn: () => getHistoricalPersonState(url), staleTime: Infinity }),
      requestFence, onProjection: setProjection,
    })
  }, [event, isPlaying, queryClient, requestFence, requestKey, requestUrl])

  if (!event) return null
  const currentProjection = projection?.key === requestKey ? projection : null
  const view = currentProjection?.status === 'loaded'
    ? historicalPersonStateView(currentProjection.value as HistoricalProjection, locations) : null
  const content = playbackPersonStateContent({
    personCode, isPlaying, requestUrl, projection: currentProjection, view,
  })

  return <PlaybackPersonStatePanel
    cursorLabel={`${formatClock(event.time ?? 0)} · through sequence ${event.sequence}`}
    content={content}
  />
}

function PersonPanel({ person, detail, onClose, runId, onDetailUpdate, onHousekeepingResponse,
  executionVersion, busy }: {
  person?: SimulationRun['people'][number]
  detail: PersonDetail | null
  onClose: () => void
  runId: number
  executionVersion?: SimulationRun['execution_version']
  onDetailUpdate: (updater: React.SetStateAction<PersonDetail | null>) => void
  onHousekeepingResponse: (visitId: number, personId: number,
    response: 'allow' | 'refuse' | 'ignore') => Promise<void>
  busy: boolean
}) {
  const queryClient = useQueryClient()
  const [historyLoading, setHistoryLoading] = useState<Record<string, boolean>>({})
  const [historyError, setHistoryError] = useState('')
  const [visibleHistoryCount, setVisibleHistoryCount] = useState<Record<string, number>>({
    decision_history: 6, activities: 6, events: 8,
  })
  const selectedPersonKey = `${runId}:${person?.id || ''}`
  const selectedPersonKeyRef = useRef(selectedPersonKey)
  useEffect(() => { selectedPersonKeyRef.current = selectedPersonKey }, [selectedPersonKey])

  const loadOlder = async (stream: 'decisions' | 'activities' | 'events') => {
    if (!detail || !person || historyLoading[stream]) return
    const field: 'decision_history' | 'activities' | 'events' = stream === 'decisions'
      ? 'decision_history' : stream
    const records = detail[field]
    const pageSize = stream === 'events' ? 8 : 6
    const visibleCount = visibleHistoryCount[field] || pageSize
    if (visibleCount < records.length) {
      setVisibleHistoryCount((previous) => ({ ...previous, [field]: visibleCount + pageSize }))
      return
    }
    const first = records[0]
    if (!first || !detail.history_has_older?.[field]) return

    const query = new URLSearchParams({ limit: '50' })
    if (stream === 'decisions') query.set('before_id', String(first.id))
    if (stream === 'activities') {
      query.set('before_created_sequence', String(first.created_sequence))
      query.set('before_id', String(first.id))
    }
    if (stream === 'events') query.set('before_sequence', String(first.sequence))

    const requestKey = selectedPersonKey
    setHistoryLoading((previous) => ({ ...previous, [stream]: true }))
    setHistoryError('')
    try {
      const page = await queryClient.fetchQuery({
        queryKey: ['person-history-page', runId, person.id, stream, query.toString()],
        queryFn: () => getPersonHistoryPage(runId, person.id, stream, query), staleTime: Infinity,
      })
      if (selectedPersonKeyRef.current !== requestKey) return
      onDetailUpdate((previous) => {
        if (!previous || previous.id !== person.id) return previous
        const previousRecords = previous[field]
        const keyFor = (record: HistoryRecord) => stream === 'decisions' ? record.id
          : stream === 'activities' ? record.id : record.sequence
        const seen = new Set(previousRecords.map(keyFor))
        const merged = [...page.records.filter((record) => !seen.has(keyFor(record))), ...previousRecords]
        merged.sort((left, right) => {
          if (stream === 'decisions') return Number(left.id) - Number(right.id)
          if (stream === 'activities') return Number(left.created_sequence) - Number(right.created_sequence) || Number(left.id) - Number(right.id)
          return Number(left.sequence) - Number(right.sequence)
        })
        return {
          ...previous,
          [field]: merged,
          history_has_older: { ...previous.history_has_older, [field]: page.has_older },
        }
      })
      setVisibleHistoryCount((previous) => ({ ...previous, [field]: visibleCount + page.records.length }))
    } catch (reason: unknown) {
      if (selectedPersonKeyRef.current === requestKey) setHistoryError(errorMessage(reason))
    } finally {
      if (selectedPersonKeyRef.current === requestKey) {
        setHistoryLoading((previous) => ({ ...previous, [stream]: false }))
      }
    }
  }

  if (!person) return <section className="panel person-panel empty-panel">
    <div className="empty-icon">◌</div><h2>Select a person</h2>
    <p>Inspect their current needs, intention, activity and the facts they personally know.</p>
  </section>

  const party = person.party_code ? person.party_code.replace('party-', 'Party ') : null
  const activity = person.activity
  const roomVisit = executionVersion === 'v3' ? detail?.room_visit : person.room_visit
  const roomVisitId = roomVisit?.visit_id
  const roomVisitPersonId = roomVisit?.person_id
  const mealSeatWait = detail?.meal_seat_wait
  const mealServiceWait = detail?.meal_service_wait
  const staffSchedule = person.staff_schedule
  const waitLabel = {
    seating: 'Waiting for a meal seat',
    meal_preparation: 'Waiting for food preparation',
  }[activity?.wait_reason || ''] || activity?.wait_reason?.replaceAll('_', ' ')
  const dutyStateLabel = {
    on_shift: 'On shift', off_shift: 'Off shift', break_available: 'Break window open',
  }[staffSchedule?.duty_state || '']
  const checkIn = detail?.guest_check_in
  const checkInLabel = checkIn ? ({
    arrived: 'Arrived in the lobby', waiting: 'Waiting for reception',
    servicing: 'Being checked in', paused: 'Check-in paused', travelling: 'Travelling to the assigned room',
    checked_in: 'Checked in', expired: 'Check-in request expired',
  }[checkIn.status]) : null
  const checkInDeadline = checkIn?.wait_deadline ?? checkIn?.service_deadline ?? checkIn?.travel_deadline

  return <section className="panel person-panel">
    <div className="panel-heading">
      <div><div className="eyebrow">{person.role === 'staff' ? person.staff_profile?.title : 'Hotel guest'}</div>
        <h2>{person.name}</h2></div>
      <button className="icon-button" onClick={onClose} aria-label="Close person details">×</button>
    </div>
    <div className="profile-tags">
      <span>{person.age} years</span>{party && <span>{party}</span>}
      {person.staff_profile?.department && <span>{person.staff_profile.department.replaceAll('_', ' ')}</span>}
      {person.staff_profile?.reports_to && <span>Reports to {person.staff_profile.reports_to.name}</span>}
      {person.conditions?.wet && <span className="wet-tag">Wet from the storm</span>}
      <span>{person.location_name}</span>
    </div>
    {checkIn && <div className="work-task-card guest-checkin-card">
      <div className="eyebrow">Arrival and check-in</div>
      <strong>{checkInLabel}</strong>
      {checkInDeadline !== undefined && <span>
        {checkIn.status === 'waiting' ? 'Patience deadline' : checkIn.status === 'servicing' ? 'Service due'
            : checkIn.status === 'travelling' ? 'Room arrival due' : 'Boundary'} · {formatClock(checkInDeadline)}
      </span>}
    </div>}
    {staffSchedule && <div className="staff-schedule-card">
      <div className="eyebrow">{staffSchedule.shift_label} · {dutyStateLabel}</div>
      <span>{staffSchedule.break_available ? 'Break window open until' : 'Next break window'} · {formatClock(staffSchedule.break_available
        ? staffSchedule.next_break_end : staffSchedule.next_break_start)}
        {!staffSchedule.break_available && ` to ${formatClock(staffSchedule.next_break_end)}`}</span>
    </div>}
    <h3>Pressure</h3>
    <div className="pressure-grid">
      {Object.entries(person.needs).filter(([name]) => name !== 'danger').map(([name, value]) =>
        <div className="pressure" key={name}>
          <div className="pressure-label"><span>{name}</span><b>{displayPressure(value)}</b></div>
          <div className="pressure-track"><div className={`pressure-fill ${name}`} style={{ width: displayPressure(value) }} /></div>
        </div>)}
      <div className="pressure danger-pressure">
        <div className="pressure-label"><span>perceived danger</span><b>{displayPressure(person.needs.danger)}</b></div>
        <div className="pressure-track"><div className="pressure-fill danger" style={{ width: displayPressure(person.needs.danger) }} /></div>
      </div>
    </div>
    {person.water_journey && <div className="work-task-card">
      <div className="eyebrow">Water journey</div>
      <strong>{person.water_journey.status.replaceAll('_', ' ')}</strong>
      <span>Water source · {person.water_journey.source_location_code}</span>
      {person.water_journey.deadline_at !== null && person.water_journey.deadline_at !== undefined
        && <span>{person.water_journey.remaining_seconds}s remaining</span>}
    </div>}
    {mealServiceWait && <div className="work-task-card">
      <div className="eyebrow">Meal service journey</div>
      <strong>{mealServiceWait.status === 'travelling'
        ? 'Travelling to the restaurant' : 'Waiting for meal service to open'}</strong>
      <span>{mealServiceWait.status === 'travelling'
        ? `At ${person.location_name} · planned for the restaurant`
        : 'At the restaurant · no meal has been ordered'}</span>
      <span>{mealServiceWait.status === 'travelling' ? 'Arrival' : 'Service opens'} ·
        {' '}{formatClock(mealServiceWait.deadline_at)}</span>
    </div>}
    {!person.water_journey && person.latest_water_outcome && <div className="work-task-card">
      <div className="eyebrow">Last water journey</div>
      <strong>{person.latest_water_outcome.status.replaceAll('_', ' ')}</strong>
      <span>Water source · {person.latest_water_outcome.source_location_code}</span>
    </div>}
    {person.recreation_episode && <div className="work-task-card">
      <div className="eyebrow">Personal recreation</div>
      <strong>{person.recreation_episode.status === 'travelling'
        ? 'Travelling to your assigned room' : 'Watching TV'}</strong>
      <span>Guest room · {person.recreation_episode.room_code}</span>
      <span>{person.recreation_episode.remaining_seconds}s remaining</span>
    </div>}
    {!person.recreation_episode && person.latest_recreation_outcome && <div className="work-task-card">
      <div className="eyebrow">Last personal recreation</div>
      <strong>Watched TV</strong>
      <span>Guest room · {person.latest_recreation_outcome.room_code}</span>
    </div>}
    {detail?.fatigue_profile && <div className="staff-schedule-card sleep-card">
      <div className="eyebrow">Personal fatigue profile</div>
      <span>Sleep tolerance {Math.round(detail.fatigue_profile.tolerance * 100)}% · grows
        {' '}{(detail.fatigue_profile.growth_per_hour * 100).toFixed(2)} points per simulated hour</span>
    </div>}
    {detail?.sleep && <div className="staff-schedule-card sleep-card">
      <div className="eyebrow">{detail.sleep.status === 'sleeping' ? 'Sleeping' : 'Last sleep'}</div>
      <span>{detail.sleep.kind === 'nap' ? 'Nap' : 'Natural sleep'} ·
        {' '}{detail.sleep.status.replaceAll('_', ' ')}</span>
      {detail.sleep.status !== 'complete' && <span>Predicted wake · {formatClock(detail.sleep.predicted_wake_at)}</span>}
      {detail.sleep.wake_at !== null && <span>Woke · {formatClock(detail.sleep.wake_at)}</span>}
      {detail.sleep.status === 'sleeping' && detail.sleep.door_dnd &&
        <span>Do not disturb is on; housekeeping will skip this room.</span>}
    </div>}
    <div className="intent-card">
      <div className="eyebrow">Current intention</div>
      <strong>{person.intention_label || 'None'}</strong>
      {person.staff_task && <div className="work-task-card">
        <div className="eyebrow">Owned staff task</div>
        <strong>{person.staff_task.meaning}</strong>
        <span>{person.staff_task.status} · {person.staff_task.target}</span>
        {person.staff_task.review_at && <span>Review at {formatClock(person.staff_task.review_at)}</span>}
      </div>}
      {person.staff_task_offers?.map((offer) => <div className="work-task-card offered-task-card" key={offer.id}>
        <div className="eyebrow">Work offered to you</div>
        <strong>{offer.meaning}</strong>
        <span>From {offer.offered_by_name} · expires {formatClock(offer.offer_expires_at)}</span>
        {offer.target
          ? <span>Task at {offer.target}</span>
          : <span>{offer.candidate_count} eligible tasks · room selected after acceptance</span>}
      </div>)}
      {activity && <div className="activity-line">
        <span className={`activity-state ${activity.stage}`}>{activity.kind === 'staff_task' ? 'Staff work' : activity.stage === 'travel' ? 'Moving' : activity.status}</span>
        <span>{activity.stage === 'travel' ? `At ${person.location_name} · planned for ${activity.target}` : activity.target}</span>
        <span>{activity.remaining_seconds}s left in this step</span>
        {waitLabel && <span>{waitLabel}</span>}
      </div>}
      {mealSeatWait && <div className="work-task-card meal-seat-wait-card">
        <div className="eyebrow">Your meal seat wait</div>
        <strong>{mealSeatWait.people_ahead === 0
          ? 'No one was ahead when you joined'
          : `${mealSeatWait.people_ahead} ${mealSeatWait.people_ahead === 1 ? 'person' : 'people'} ahead when you joined`}</strong>
        <span>Patience deadline · {formatSimulationTime(mealSeatWait.deadline_at)}</span>
        <span>{mealSeatWait.remaining_seconds}s of your wait budget remaining</span>
      </div>}
      {roomVisit && <div className="work-task-card room-visit-card">
        <div className="eyebrow">{roomVisit.role === 'requester' ? 'Housekeeping room visit' : 'Housekeeping request'}</div>
        <strong>{roomVisit.role === 'requester' ? roomVisit.room : `At ${roomVisit.room}`}</strong>
        <span>{roomVisit.role === 'requester'
          ? `${roomVisit.status.replaceAll('_', ' ')} · deadline ${formatClock(roomVisit.deadline_at)}`
          : `${(roomVisit.response || roomVisit.status).replaceAll('_', ' ')} · from ${roomVisit.requester_name}`}</span>
        {roomVisit.role === 'occupant' && roomVisit.status === 'access_pending'
          && ['pending', 'ignored'].includes(roomVisit.response || '')
          && <div className="room-visit-actions">
            {executionVersion === 'v3' && roomVisitId !== undefined && roomVisitPersonId !== undefined
              ? <>
                <span>The housekeeper is asking to enter. Choose whether to allow access.</span>
                <button onClick={() => onHousekeepingResponse(roomVisitId, roomVisitPersonId, 'allow')}
                  disabled={busy}>Allow entry</button>
                <button onClick={() => onHousekeepingResponse(roomVisitId, roomVisitPersonId, 'refuse')}
                  disabled={busy}>Refuse entry</button>
                <button onClick={() => onHousekeepingResponse(roomVisitId, roomVisitPersonId, 'ignore')}
                  disabled={busy}>Ignore for now</button>
              </>
              : <span>This {executionVersion === 'v2' ? 'historical ' : ''}
                housekeeping request is read only.</span>}
          </div>}
        {roomVisit.role === 'occupant' && roomVisit.status === 'cleaning'
          && <div className="room-visit-actions">
            <span>Cleaning is underway. Your guest's next person choice can ask the housekeeper to leave or let them finish. Use Resolve next person choice to apply it.</span>
          </div>}
        {roomVisit.role === 'occupant' && ['exiting', 'dnd_exiting'].includes(roomVisit.status)
          && <span>The housekeeper is leaving. Your room is available after they exit.</span>}
        {roomVisit.latest_outcome && <span>Latest outcome: {roomVisit.latest_outcome.outcome.replaceAll('_', ' ')}</span>}
      </div>}
    </div>
    <PersonHistoryDetails
      detail={detail}
      visibleHistoryCount={visibleHistoryCount}
      historyLoading={historyLoading}
      historyError={historyError}
      formatSimulationTime={formatSimulationTime}
      onLoadOlder={loadOlder}
    />
  </section>
}

interface SimulationPageProps {
  run: SimulationRun | null
  createRun: () => Promise<void>
  busy: boolean
  provider: string
  providerBlocked: boolean | undefined
  runProviderDefinition: ProviderDefinition | undefined
  playing: boolean
  setPlaying: Dispatch<SetStateAction<boolean>>
  transitionRun: () => Promise<void>
  commandProgress: 'queued' | 'running' | null
  pendingCount: number
  resolve: () => Promise<void>
  advance: () => Promise<void>
  respondToRoomVisit: (visitId: number, personId: number,
    response: 'allow' | 'refuse' | 'ignore') => Promise<void>
  error: string
  setError: Dispatch<SetStateAction<string>>
  freshClaimedDecisions: Decision[]
  canApplySavedAnswers: boolean
  retryableDecisionCount: number
  decisions: Decision[]
  activities: number
  floor: number
  setFloor: Dispatch<SetStateAction<number>>
  selectPerson: (id: number | string) => void
  selectedId: number | string | null
  selectedPerson: Person | undefined
  selectedPersonDetail: PersonDetail | null
  updatePersonDetail: Dispatch<SetStateAction<PersonDetail | null>>
  closePerson: () => void
  eventPlaybackActive: boolean
  playbackEvents: readonly PlaybackEvent[]
  timelineEvents: PlaybackEvent[]
  selectedPlaybackEvent: PlaybackEvent | undefined
  playbackCursorIndex: number
  playbackAtStart: boolean
  playbackAtEnd: boolean
  capturePlaybackWindow: () => void
  stepEventPlayback: (direction: number) => void
  toggleEventPlayback: () => void
  hasOlderEvents: boolean
  currentEventHistory: EventHistory
  loadOlderEvents: () => Promise<void>
}
export default function SimulationPage(props: SimulationPageProps) {
  const { run, createRun, busy, provider, providerBlocked, runProviderDefinition,
    playing, setPlaying, transitionRun, commandProgress, pendingCount, resolve, advance, respondToRoomVisit,
    error, setError, freshClaimedDecisions,
    canApplySavedAnswers, retryableDecisionCount, decisions, activities, floor, setFloor, selectPerson, selectedId,
    selectedPerson, selectedPersonDetail, updatePersonDetail, closePerson, eventPlaybackActive, playbackEvents,
    timelineEvents, selectedPlaybackEvent, playbackCursorIndex, playbackAtStart, playbackAtEnd,
    capturePlaybackWindow, stepEventPlayback, toggleEventPlayback, hasOlderEvents, currentEventHistory,
    loadOlderEvents } = props
  return <SimulationPageFrame aria-label="Simulation">{!run ? <section className="welcome panel">
      <div className="eyebrow">DISCRETE EVENT HOTEL MODEL</div>
      <h1>A small world,<br />under pressure.</h1>
      <p>Start a seeded first hotel, then follow guest meals and housekeeping as people make choices and move through the day.</p>
      <button className="primary-button" onClick={createRun} disabled={busy || !provider || providerBlocked}>Create a first-hotel run <span>→</span></button>
      <div className="welcome-notes"><span>SIMPY EVENT LOOP</span><span>DJANGO + MYSQL STATE</span><span>LOCAL SYSTEM ONE · HOSTED JEV FALLBACK</span></div>
    </section> : <>
      <section className="run-strip">
        <div className="run-title"><div className="eyebrow">{run.scenario.replaceAll('_', ' ').toUpperCase()} · RUN {run.id} · SEED {run.seed} · {run.bootstrap_ruleset} · {runProviderDefinition?.label || run.provider} · {run.meal_slot_capacity} SLOTS · {run.meal_preparation_seconds / 60} MIN/ORDER · {run.meal_eating_seconds / 60} MIN EATING</div>
          <h1>First hotel</h1></div>
        <div className="time-readout"><span>SIMULATION CLOCK</span><strong>{run.clock}</strong><small>DAY {run.day} · {run.simulation_time.toLocaleString()}s elapsed</small></div>
        <div className="run-status"><i className={`status-light ${run.status}`} />{run.status}
          {run.worker_lease && <small>worker lease {run.worker_lease.status}</small>}
          {commandProgress && <small>lifecycle command {commandProgress}</small>}
        </div>
        <div className="run-controls">
          <button className="control-button play-button" onClick={() => setPlaying(!playing)}
            disabled={busy || run.status === 'complete' || run.status === 'paused' || run.execution_version !== 'v3'}>
            {playing ? 'Ⅱ Stop auto-advance' : '▶ Auto-advance simulation'}
          </button>
          <button className="control-button" onClick={transitionRun}
            disabled={busy || run.status === 'complete' || run.execution_version !== 'v3'}>
            {run.status === 'paused'
              ? run.observation_window_ended ? 'Continue without observation end' : 'Resume Run'
              : 'Pause Run'}
          </button>
          <button className="control-button" onClick={pendingCount || run.available_person_choice ? resolve : advance}
            disabled={busy || playing || run.execution_version !== 'v3'
              || (pendingCount > 0 && retryableDecisionCount === 0 && !canApplySavedAnswers)}>
            {busy ? 'Working…' : retryableDecisionCount ? `Resolve ${retryableDecisionCount} decisions`
              : canApplySavedAnswers ? 'Apply saved answers' : freshClaimedDecisions.length
                ? 'Decision response in progress' : run.available_person_choice
                  ? 'Resolve next person choice' : 'Next boundary →'}
          </button>
        </div>
      </section>

      {error && <div className="error-banner" role="alert"><span>{error}</span><button onClick={() => setError('')}>Dismiss</button></div>}
      {(run?.decision_input_signals || []).length > 0 && <section className="repeat-input-panel"
        aria-label="Repeated decision input">
        <div className="eyebrow">Repeated decision input</div>
        <p>An identical provider-visible decision input followed an applied choice at the same simulation time.
          This compares presentation only. It does not establish whether the earlier choice changed the world or
          whether the current choice is futile.</p>
        <ul>{run.decision_input_signals.map((signal) => <li key={signal.current_decision_id}>
          <strong>{signal.owner_name}</strong>
          <span>Previous decision {signal.previous_applied_decision_id} · current decision {signal.current_decision_id}
            {' '}· boundary {signal.boundary_sequence}</span>
        </li>)}</ul>
      </section>}
      {pendingCount > 0 && <section className="decision-banner">
        <span className="decision-icon">◇</span><div><strong>{pendingCount} frozen person decisions</strong>
          <small>{freshClaimedDecisions.length
            ? `${freshClaimedDecisions.length} decision response${freshClaimedDecisions.length === 1 ? '' : 's'} in progress. ` +
              `The oldest has been running for ${Math.max(...freshClaimedDecisions.map((item) => item.claim_age_seconds || 0))} seconds.`
            : canApplySavedAnswers ? 'Responses are saved and ready to apply.'
              : 'Each packet contains only that person’s profile, current pressures, own evidence and eligible options.'}</small></div>
        <details className="decision-status-details">
          <summary>Decision status details</summary>
          <div className="decision-status-list" role="region" aria-label="Decision statuses and retry attempts" tabIndex={0}>
            {decisions.filter((item) => item.status !== 'applied').map((item) => {
              const statusLabel = item.status === 'claimed'
                ? item.claim_is_stale ? 'Stale claim · retry ready'
                  : `Response in progress · ${item.claim_age_seconds ?? 0}s`
                : item.status === 'answered' ? 'Answer saved · ready to apply'
                  : item.status === 'failed' ? `Failed · ${item.error_code || 'provider error'}`
                    : item.status === 'pending' ? 'Waiting for a decision'
                      : item.status.replaceAll('_', ' ')
              return <div className="decision-status-row" key={item.id}>
                <strong>{item.person_name}</strong><span>{statusLabel}</span>
                <small>Attempts: {item.attempt_count}</small>
              </div>
            })}
          </div>
        </details>
        <button onClick={resolve} disabled={busy || (retryableDecisionCount === 0 && !canApplySavedAnswers)}>
          {busy ? 'Working…' : retryableDecisionCount ? `Ask ${runProviderDefinition?.label || run?.provider}`
            : canApplySavedAnswers ? 'Apply saved answers' : 'Decision response in progress'}
        </button>
      </section>}

      <div className="workspace">
        <section className="main-column">
          <div className="board-heading">
            <div><div className="eyebrow">LIVE FLOOR PLAN</div><h2>Where everyone is</h2></div>
            <div className="board-meta"><span>{run.guest_counts && run.guest_counts.pending_arrivals > 0
              ? `${run.guest_counts.present}/${run.guest_counts.expected} guests present · ${run.guest_counts.pending_arrivals} arriving`
              : `${run.counts.people} people`}</span><span>{activities} in activity</span>
              <select value={floor} onChange={(event) => setFloor(Number(event.target.value))} aria-label="Select hotel floor">
                {floorOptions(run.locations).map(({ value, label }) =>
                  <option value={value} key={value}>{label}</option>)}
              </select>
            </div>
          </div>
          <div className="panel map-panel">
            <div className="legend">
              <span><i className="legend-dot guest" />Guest</span><span><i className="legend-dot staff" />Staff</span>
              <span><i className="legend-ring idle" />Available</span><span><i className="legend-ring moving" />Moving</span>
              <span><i className="legend-ring working" />Working</span><span><i className="legend-ring danger" />Danger</span>
            </div>
            <HotelMap run={run} floor={floor} onSelectPerson={selectPerson} selectedId={selectedId} />
            <div className="map-caption"><span>Dots: current recorded location · Dashed path: selected person's planned route</span>
              <span>Rings: current activity</span></div>
          </div>

          <div className="lower-grid">
            <section className="panel people-panel">
              <div className="section-head"><div><div className="eyebrow">PEOPLE</div><h2>At the hotel</h2></div>
                <span className="count-pill">{run.people.length}</span></div>
              <div className="people-list">
                {run.people.map((person) => <button className={`person-row ${selectedId === person.id ? 'selected' : ''}`}
                  key={person.id} onClick={() => selectPerson(person.id)}>
                  <span className={`mini-person ${person.role}`}><i className={person.activity?.stage || 'idle'} /></span>
                  <span className="person-row-copy"><strong>{person.name}</strong>
                    <small>{person.role === 'staff' ? person.staff_profile?.title : person.party_code || 'Guest'} · {person.location_name}</small></span>
                  <span className="person-row-need">{Math.round(Math.max(...Object.values(person.needs)) * 100)}%</span>
                </button>)}
              </div>
            </section>
            <section className="panel tasks-panel">
              <div className="section-head"><div><div className="eyebrow">SERVICE STATE</div><h2>Meal service</h2></div>
                <span className="count-pill">{run.meal_service?.unresolved_orders || 0} active orders</span></div>
              {!run.meal_service ? <p className="muted">No meal service data.</p> : <>
                <div className="meal-status-grid">
                  <div><strong>{run.meal_service.orders.served}</strong><span>completed</span></div>
                  <div><strong>{run.meal_service.orders.cancelled}</strong><span>cancelled</span></div>
                  <div><strong>{run.meal_service.preparations.preparing}</strong><span>orders cooking</span></div>
                </div>
                <div className="meal-seat-list" aria-label="Restaurant and staff room occupancy and seat use">
                  {run.meal_service.seats.map((seat) => <div className="meal-seat-row" key={seat.location_code}>
                    <strong>{seat.location_name}</strong><span>{seat.occupants} present</span>
                    <span>{seat.in_use} / {seat.capacity} seats in use</span>
                  </div>)}
                </div>
                {run.meal_service.active_preparations.length > 0 && <div className="meal-preparation-list">
                  {run.meal_service.active_preparations.map((preparation) => <div className="meal-seat-row" key={preparation.code}>
                    <strong>{preparation.location} · {preparation.status.replaceAll('_', ' ')}</strong>
                    <span>Cook: {preparation.cook_name} · slot {preparation.slot_number}</span>
                    <span>{preparation.remaining_seconds}s remaining</span>
                  </div>)}
                </div>}
                {(run.meal_service.active_eating?.length || 0) > 0 && <div className="meal-preparation-list">
                  {run.meal_service.active_eating?.map((meal) => <div className="meal-seat-row" key={meal.code}>
                    <strong>{meal.person_name} · eating</strong>
                    <span>{meal.remaining_seconds}s remaining</span>
                  </div>)}
                </div>}
                {(run.meal_service.seated_wait_reviews?.length || 0) > 0 && <div className="meal-preparation-list">
                  {run.meal_service.seated_wait_reviews?.map((review) => <div className="meal-seat-row" key={review.code}>
                    <strong>{review.person_name} · seated</strong>
                    <span>Waiting {Math.floor(review.elapsed_seconds / 60)}m</span>
                    <span>{review.review_in_seconds}s until their choice</span>
                  </div>)}
                </div>}
              </>}
              <div className="section-head"><div><div className="eyebrow">SERVICE STATE</div><h2>Reception service</h2></div>
                <span className="count-pill">{run.reception_service?.queued || 0} waiting</span></div>
              {!run.reception_service ? <p className="muted">No reception service data.</p> : <div className="meal-status-grid">
                <div><strong>{run.reception_service.in_service}</strong><span>in service</span></div>
                <div><strong>{run.reception_service.capacity}</strong><span>desk slots</span></div>
                <div><strong>{run.reception_service.service_seconds}s</strong><span>service duration</span></div>
              </div>}
              {run.reception_service?.guest_check_in && <p className="muted">
                Guest check-in: {run.reception_service.guest_check_in.scheduled} scheduled · {run.reception_service.guest_check_in.arrived} arrived · {run.reception_service.guest_check_in.waiting} waiting · {run.reception_service.guest_check_in.servicing} in service · {run.reception_service.guest_check_in.paused} paused · {run.reception_service.guest_check_in.travelling} travelling · {run.reception_service.guest_check_in.checked_in} checked in
              </p>}
              <div className="section-head"><div><div className="eyebrow">WORK QUEUE</div><h2>Staff tasks</h2></div>
                <span className="count-pill">{run.staff_tasks?.length || 0}</span></div>
              {!run.staff_tasks?.length ? <p className="muted">No scheduled work.</p> :
                <div className="task-list">{run.staff_tasks.map((task) => <article className="task-row" key={task.id}>
                  <strong>{task.meaning}</strong>
                  <span>{task.status} · {task.target}</span>
                  {task.offered_to_id
                    ? <small>Offered by {task.offered_by_name} to {task.offered_to_name} · expires {formatClock(task.offer_expires_at)}</small>
                    : <small>{task.owner_name ? `Owned by ${task.owner_name}` : `Available ${formatClock(task.available_at)}`}</small>}
                </article>)}</div>}
            </section>
            <section className="panel timeline-panel">
              <div className="section-head"><div><div className="eyebrow">CAUSAL HISTORY</div><h2>Recent events</h2></div>
                <span className="count-pill">{run.counts.events}</span></div>
              <div className="recorded-playback" aria-label="Recorded event playback">
                <div>
                  <strong>Recorded event playback</strong>
                  <p>Step through saved events only. The map and person panel continue to show current run state.</p>
                </div>
                <div className="recorded-playback-controls" role="group" aria-label="Recorded event controls">
                  <button className="control-button" type="button" onClick={capturePlaybackWindow}
                    disabled={!timelineEvents.length}>
                    Freeze loaded events
                  </button>
                  <button className="control-button" type="button" onClick={() => stepEventPlayback(-1)}
                    disabled={!playbackEvents.length || playbackAtStart}>
                    Previous event
                  </button>
                  <button className="control-button" type="button" onClick={toggleEventPlayback}
                    disabled={playbackEvents.length < 2}
                    aria-pressed={eventPlaybackActive}>
                    {eventPlaybackActive ? 'Pause event playback'
                      : playbackAtEnd && playbackEvents.length > 1 ? 'Replay loaded events' : 'Play recorded events'}
                  </button>
                  <button className="control-button" type="button" onClick={() => stepEventPlayback(1)}
                    disabled={!playbackEvents.length || playbackAtEnd}>
                    Next event
                  </button>
                </div>
                {playbackEvents.length > 0 && <p className="recorded-playback-boundary">
                  Frozen window: {playbackEvents.length} events, sequence {playbackEvents[0].sequence}
                  {' to '}{playbackEvents.at(-1)?.sequence}.
                </p>}
                {selectedPlaybackEvent && <div className="recorded-playback-current" aria-live="polite">
                  <small>EVENT {playbackCursorIndex + 1} OF {playbackEvents.length} · SEQUENCE {selectedPlaybackEvent.sequence}</small>
                  <div className="timeline-top">
                    <strong>{selectedPlaybackEvent.kind.replaceAll('_', ' ')}</strong>
                    <time>{selectedPlaybackEvent.clock}</time>
                  </div>
                  <p>{selectedPlaybackEvent.actors.map((code) =>
                    run.people.find((person) => person.id === code)?.name || code).join(', ')
                    || selectedPlaybackEvent.location || 'World event'}</p>
                  {selectedPlaybackEvent.location && <small>Recorded location: {selectedPlaybackEvent.location}</small>}
                  {selectedPlaybackEvent.payload?.reason_code
                    && <small>{selectedPlaybackEvent.payload.reason_code.replaceAll('_', ' ')}</small>}
                  {selectedPlaybackEvent.causal_event_sequence
                    && <small>Follows event #{selectedPlaybackEvent.causal_event_sequence}</small>}
                  {selectedPlaybackEvent.causal_decision_id
                    && <small>From decision #{selectedPlaybackEvent.causal_decision_id}</small>}
                </div>}
                {selectedPlaybackEvent && <PlaybackPersonState
                  key={`${run.id}:${selectedId || 'none'}:${selectedPlaybackEvent.sequence}:${eventPlaybackActive}`}
                  runId={run.id} person={selectedPerson} event={selectedPlaybackEvent}
                  isPlaying={eventPlaybackActive} locations={run.locations} />}
                {hasOlderEvents && <p className="recorded-playback-note">
                  Earlier events are outside this loaded window. Load older events, then start a new playback window to include them.
                </p>}
              </div>
              <div className="timeline-list">
                {[...timelineEvents].reverse().map((event) => <article
                  className={`timeline-item ${selectedPlaybackEvent?.sequence === event.sequence ? 'playback-selected' : ''}`}
                  key={event.sequence}>
                  <div className="timeline-marker"><i className={event.kind.includes('decision') ? 'decision' : ''} /></div>
                  <div><div className="timeline-top"><strong>{event.kind.replaceAll('_', ' ')}</strong><time>{event.clock}</time></div>
                    <p>{event.actors.map((code) => run.people.find((person) => person.id === code)?.name || code).join(', ') || event.location || 'World event'}</p>
                    {event.payload?.reason_code && <small>{event.payload.reason_code.replaceAll('_', ' ')}</small>}
                    {event.causal_event_sequence && <small>Follows event #{event.causal_event_sequence}</small>}
                    {event.causal_decision_id && <small>From decision #{event.causal_decision_id}</small>}
                  </div>
                </article>)}
              </div>
              {hasOlderEvents && <button className="control-button" onClick={loadOlderEvents}
                disabled={currentEventHistory.loading}>
                {currentEventHistory.loading ? 'Loading recorded events…' : 'Load older recorded events'}
              </button>}
            </section>
          </div>
        </section>
        <aside className="side-column">
          <PersonPanel key={`${run.id}:${selectedId}`} runId={run.id} executionVersion={run.execution_version}
            person={selectedPerson}
            detail={selectedPersonDetail} onDetailUpdate={updatePersonDetail}
            onHousekeepingResponse={respondToRoomVisit}
            busy={busy} onClose={closePerson} />
        </aside>
      </div>
      <footer className="app-footer"><span>SIMPY CLOCK · {run.simulation_time}s</span>
        <span>REVISION {run.revision} · {run.counts.activities} recorded activities · {run.counts.evidence} evidence records</span>
      </footer>
    </>}</SimulationPageFrame>
}
