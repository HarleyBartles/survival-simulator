import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, Navigate, Route, Routes, useLocation } from 'react-router'
import { advancePlayback, freezeEventWindow, movePlaybackCursor } from './eventPlayback'
import { floorOptions, floorView } from './floorUtils'
import {
  createPlaybackRequestFence,
  historicalPersonStateView,
  personHistoryCode,
  personStateAtUrl,
  personStatePlaybackKey,
  requestHistoricalPersonState,
} from './personStatePlayback'
import { buildRunCreationRequest, scenarioPopulationForDisplay } from './scenarioSelection'
import ManagerDashboard from './dashboard/ManagerDashboard'
import SimulationPage from './pages/SimulationPage'
import GlobalStyle from './app/styles'
import { advanceRun as advanceRunRequest, createRun as createRunRequest, getEventHistoryPage, getHistoricalPersonState,
  getPersonDetail, getPersonHistoryPage, getRun, getScenarioConfiguration, listDecisionProviders, listRuns,
  resolveRun as resolveRunRequest, setRunPaused } from './app/simulationApi'
import type { HistoryRecord, MapGeometry, MarkerGrid, Person, PersonDetail, SimulationLocation, SimulationRun } from './app/simulationTypes'
import type { PlaybackEvent } from './eventPlayback'
import type { ProjectionResult } from './personStatePlayback'
import type { HistoricalProjection } from './personStatePlayback'

interface EventHistory {
  runId: number | null
  events: PlaybackEvent[]
  limit: number
  hasOlder: boolean | null
  loading: boolean
}

interface EventPlayback {
  runId: number | null
  events: readonly PlaybackEvent[]
  cursorSequence: number | null
  playing: boolean
}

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

function floorWithMostPeople(run: SimulationRun): number {
  const counts = new Map()
  for (const person of run.people) counts.set(person.floor, (counts.get(person.floor) || 0) + 1)
  return [...counts].sort((a, b) => b[1] - a[1] || a[0] - b[0])[0]?.[0] ?? 0
}

function hasDimensionedMap(location: SimulationLocation): location is SimulationLocation & { map_geometry: MapGeometry; marker_grid: MarkerGrid } {
  const { map_geometry: geometry, marker_grid: grid } = location
  return Boolean(geometry && grid && Array.isArray(grid.slots)
    && [geometry.x, geometry.y, geometry.width, geometry.height].every(Number.isFinite))
}

function HotelMap({ run, floor, onSelectPerson, selectedId }: {
  run: SimulationRun
  floor: number
  onSelectPerson: (id: number | string) => void
  selectedId: number | string | null
}) {
  const mapScrollRef = useRef(null)
  const [containerWidth, setContainerWidth] = useState(800)
  const [zoom, setZoom] = useState<number | null>(null)
  const locations = useMemo(() => new Map(run.locations.map((item) => [item.id, item])), [run.locations])
  const { visibleLocations, visibleConnections: visibleEdges } = floorView(run, floor)
  const mapLocations = visibleLocations.filter(hasDimensionedMap)
  const mapReady = mapLocations.length > 0 && mapLocations.length === visibleLocations.length
  const membersByLocation = useMemo(() => {
    const groups = new Map()
    for (const person of run.people) {
      const list = groups.get(person.location_id) || []
      list.push(person)
      groups.set(person.location_id, list)
    }
    return groups
  }, [run.people])
  useEffect(() => {
    if (!mapReady) return undefined
    const element = mapScrollRef.current
    if (!element) return undefined
    const observer = new ResizeObserver(([entry]) => setContainerWidth(entry.contentRect.width))
    observer.observe(element)
    return () => observer.disconnect()
  }, [mapReady])
  if (!mapReady) {
    return <div className="map-unavailable" role="status">
      This run predates the dimensioned floor plan. Create a new run to view its hotel layout.
    </div>
  }
  const bounds = mapLocations.map(({ map_geometry: box }) => box)
  const minX = Math.min(...bounds.map((box) => box.x))
  const minY = Math.min(...bounds.map((box) => box.y))
  const maxX = Math.max(...bounds.map((box) => box.x + box.width))
  const maxY = Math.max(...bounds.map((box) => box.y + box.height))
  const padding = 40
  const viewWidth = maxX - minX + padding * 2
  const viewHeight = maxY - minY + padding * 2
  const fitScale = Math.min(1, containerWidth / viewWidth)
  const scale = zoom ?? fitScale
  const selectedPerson = run.people.find((person) => person.id === selectedId)
  const routeSegments: Array<{ from: SimulationRun['locations'][number]; to: SimulationRun['locations'][number]; door: SimulationRun['connections'][number]['door']; current: boolean }> = []
  const stairTransitions: Array<{ location: SimulationRun['locations'][number]; label: string }> = []
  const selectedActivity = selectedPerson?.activity
  if (selectedPerson && selectedActivity?.stage === 'travel' && Array.isArray(selectedActivity.route)) {
    let fromId = selectedPerson.location_id
    selectedActivity.route.slice(selectedActivity.route_index).forEach((segment, index) => {
      const from = locations.get(fromId)
      const to = locations.get(segment.to)
      if (!from || !to) return
      if (from.floor === floor && to.floor === floor) {
        const connection = run.connections.find((edge) => edge.origin === fromId && edge.destination === to.id)
        if (connection) routeSegments.push({ from, to, door: connection.door, current: index === 0 })
      } else if (from.floor !== to.floor) {
        if (from.floor === floor) stairTransitions.push({ location: from, label: `↑ Floor ${to.floor}` })
        if (to.floor === floor) stairTransitions.push({ location: to, label: `↓ from Floor ${from.floor}` })
      }
      fromId = segment.to
    })
  }
  return (
    <>
      <div className="map-tools" aria-label="Floor plan zoom controls">
        <button type="button" onClick={() => setZoom(null)} aria-label="Fit floor plan to container">Fit</button>
        <button type="button" onClick={() => setZoom(Math.max(fitScale, scale / 1.25))} aria-label="Zoom out">−</button>
        <output aria-live="polite">{Math.round(scale * 100)}%</output>
        <button type="button" onClick={() => setZoom(Math.min(2.5, scale * 1.25))} aria-label="Zoom in">+</button>
        <button type="button" onClick={() => setZoom(1)} aria-label="Show floor plan at full scale">100%</button>
      </div>
      <div className="map-scroll" ref={mapScrollRef}>
      <svg className="hotel-map" width={viewWidth * scale} height={viewHeight * scale}
        viewBox={`${minX - padding} ${minY - padding} ${viewWidth} ${viewHeight}`}
        role="img" aria-label={`Top-down hotel floor ${floor}`}>
        <defs>
          <pattern id="grid" width="48" height="48" patternUnits="userSpaceOnUse">
            <circle cx="1" cy="1" r="1" fill="#d8e0e5" opacity=".55" />
          </pattern>
        </defs>
        <rect x={minX - padding} y={minY - padding} width={viewWidth} height={viewHeight} fill="url(#grid)" />
        {mapLocations.map((location) => {
          const box = location.map_geometry
          const occupants = membersByLocation.get(location.id) || []
          const grid = location.marker_grid
          return <g key={location.id}>
            <rect x={box.x} y={box.y} width={box.width} height={box.height}
              className={`space-footprint ${(location.activities || []).length ? 'service-space' : ''} ${location.id.includes('corridor') ? 'corridor-space' : ''}`} />
            <text x={box.x + 12} y={box.y + 20} className="space-label">
              {location.id.startsWith('stairs-') ? 'Stairs' : location.name}
            </text>
            <text x={box.x + box.width - 12} y={box.y + 20} textAnchor="end"
              className={`occupancy-label ${occupants.length > location.occupant_capacity ? 'over-capacity' : ''}`}>
              {occupants.length}/{location.occupant_capacity}
            </text>
            {grid.overflow_count > 0 && <text x={box.x + box.width - 12} y={box.y + 32} textAnchor="end"
              className="occupancy-label over-capacity">{grid.overflow_count} markers exceed footprint</text>}
            {(location.activities || []).length > 0 && <text x={box.x + 12} y={box.y + box.height - 12}
              className="activity-label">{(location.activities || []).join(' · ')}</text>}
          </g>
        })}
        {visibleEdges.map((edge) => {
          const door = edge.door
          const from = locations.get(edge.origin)
          if (!from?.map_geometry) return null
          const fromGeometry = from.map_geometry
          const inwardX = fromGeometry.x + fromGeometry.width / 2 > door.x ? -1 : 1
          const inwardY = fromGeometry.y + fromGeometry.height / 2 > door.y ? -1 : 1
          return <g key={`door-${edge.origin}-${edge.destination}`}>
            <line x1={door.x - (door.axis === 'horizontal' ? 10 : 0)}
              y1={door.y - (door.axis === 'vertical' ? 10 : 0)}
              x2={door.x + (door.axis === 'horizontal' ? 10 : 0)}
              y2={door.y + (door.axis === 'vertical' ? 10 : 0)} className="door-gap" />
            <line x1={door.x} y1={door.y}
              x2={door.x + (door.axis === 'vertical' ? inwardX * 18 : 0)}
              y2={door.y + (door.axis === 'horizontal' ? inwardY * 18 : 0)} className="door-leaf" />
          </g>
        })}
        {routeSegments.map(({ from, to, door, current }, index) => {
          const fromGeometry = from.map_geometry!
          const toGeometry = to.map_geometry!
          return <path key={`planned-route-${index}`}
            d={`M ${fromGeometry.x + fromGeometry.width / 2} ${fromGeometry.y + fromGeometry.height / 2} L ${door.x} ${door.y} L ${toGeometry.x + toGeometry.width / 2} ${toGeometry.y + toGeometry.height / 2}`}
            className={`planned-route${current ? ' current-leg' : ''}`} />
        })}
        {stairTransitions.map(({ location, label }, index) => {
          const box = location.map_geometry!
          return <text key={`planned-stair-${index}`} x={box.x + box.width / 2}
            y={box.y + box.height + 16} textAnchor="middle" className="planned-stair-label">{label}</text>
        })}
        {mapLocations.map((location) => {
          const grid = location.marker_grid
          const occupants = membersByLocation.get(location.id) || []
          return occupants.slice(0, grid.display_count).map((person: Person, index: number) => {
            const slot = grid.slots[index]
            if (!slot) return null
            const { x: cx, y: cy } = slot
            return <g key={person.id} className="person-marker" role="button" tabIndex={0}
              aria-label={`${person.name}, ${person.role === 'staff' ? person.staff_profile?.title || 'Staff' : 'Guest'}, ${person.activity?.stage || person.intention_label || 'available'}`}
              onClick={() => onSelectPerson(person.id)}
              onKeyDown={(event) => event.key === 'Enter' && onSelectPerson(person.id)}>
              <title>{person.name} · {person.role === 'staff' ? person.staff_profile?.title : 'Guest'} · At {person.location_name}
                {person.activity?.stage === 'travel' ? ` · Going to ${person.activity.target}` : ''}
                {person.intention_label ? ` · ${person.intention_label}` : ' · No current intention'}</title>
              <circle cx={cx} cy={cy} r={selectedId === person.id ? grid.selected_marker_radius : grid.marker_radius}
                className={`marker-ring ${person.role} ${person.activity?.stage === 'travel' ? 'moving' : person.activity ? 'working' : 'idle'}`} />
              <circle cx={cx} cy={cy} r={grid.marker_radius * 0.6875} className={`marker-core ${person.role}`} />
            </g>
          })
        })}
        <text x={minX} y={minY - 16} className="floor-caption">FLOOR {floor} · DIMENSIONED SPACE · DOORS SHOWN AT WALL OPENINGS</text>
      </svg>
      </div>
    </>
  )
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

  return <section className="historical-person-state" aria-label="Historical person state">
    <div className="historical-person-state-head">
      <strong>Selected person at this event</strong>
      <small>{formatClock(event.time ?? 0)} · through sequence {event.sequence}</small>
    </div>
    {!personCode ? <p>Select a person to inspect their covered historical state.</p>
              : isPlaying ? <p>Pause playback to inspect the selected person at this cursor.</p>
                : !requestUrl ? <p role="status">The selected event has no valid history cursor.</p>
                : currentProjection?.status === 'error' ? <p role="status">Historical state unavailable: {currentProjection.message}</p>
                  : !currentProjection ? <p role="status">Loading covered history…</p>
                    : !view ? <p role="status">Historical state unavailable.</p>
                      : !view.known ? <p role="status">Historical state unknown: {view.reason}.</p>
                        : <div className="historical-person-state-facts" aria-live="polite">
                        <span><small>LOCATION</small><strong>{view.location}</strong></span>
                        <span><small>ACTIVITY</small><strong>{view.activity}</strong></span>
                        {view.coverage && <small className="historical-person-state-coverage">
                          Contract {view.coverage.contract_version}; covered simulation seconds {view.coverage.from}
                          {' through '}{view.coverage.through}.
                        </small>}
                      </div>}
    <p className="historical-person-state-boundary">
      This projection uses source-linked history at the selected cursor. The map and person panel remain on current run state.
    </p>
  </section>
}

function PersonPanel({ person, detail, onClose, runId, onDetailUpdate }: {
  person?: SimulationRun['people'][number]
  detail: PersonDetail | null
  onClose: () => void
  runId: number
  onDetailUpdate: (updater: React.SetStateAction<PersonDetail | null>) => void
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
  const roomVisit = person.room_visit
  const mealSeatWait = detail?.meal_seat_wait
  const staffSchedule = person.staff_schedule
  const waitLabel = {
    seating: 'Waiting for a meal seat',
    meal_preparation: 'Waiting for food preparation',
  }[activity?.wait_reason || ''] || activity?.wait_reason?.replaceAll('_', ' ')
  const dutyStateLabel = {
    on_shift: 'On shift', off_shift: 'Off shift', break_available: 'Break window open',
  }[staffSchedule?.duty_state || '']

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
          : `${roomVisit.response.replaceAll('_', ' ')} · from ${roomVisit.requester_name}`}</span>
        {roomVisit.latest_outcome && <span>Latest outcome: {roomVisit.latest_outcome.outcome.replaceAll('_', ' ')}</span>}
      </div>}
    </div>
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
          disabled={historyLoading.decisions} onClick={() => loadOlder('decisions')}>
          {historyLoading.decisions ? 'Loading older decisions…' : 'Load older decisions'}
        </button>}
        {(detail.history_has_older?.activities
          || visibleHistoryCount.activities < detail.activities.length) && <button className="control-button"
          disabled={historyLoading.activities} onClick={() => loadOlder('activities')}>
          {historyLoading.activities ? 'Loading older activities…' : 'Load older activities'}
        </button>}
        {(detail.history_has_older?.events
          || visibleHistoryCount.events < detail.events.length) && <button className="control-button"
          disabled={historyLoading.events} onClick={() => loadOlder('events')}>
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
  </section>
}

export default function App() {
  const location = useLocation()
  const queryClient = useQueryClient()
  const [run, setRun] = useState<SimulationRun | null>(null)
  const [selectedId, setSelectedId] = useState<number | string | null>(null)
  const [floor, setFloor] = useState(0)
  const { data: runs = [], error: runsError, refetch: refreshRuns } = useQuery({
    queryKey: ['runs'], queryFn: listRuns,
  })
  const { data: providerCatalog = null, error: providerCatalogError, refetch: refreshProviderCatalog } = useQuery({
    queryKey: ['decision-providers'], queryFn: listDecisionProviders,
  })
  const { data: scenarioConfiguration = null, error: scenarioConfigurationError } = useQuery({
    queryKey: ['scenario-configuration'], queryFn: getScenarioConfiguration,
  })
  const [providerOverride, setProviderOverride] = useState<string | null>(null)
  const [personCount, setPersonCount] = useState(12)
  const [scenarioCode, setScenarioCode] = useState('')
  const [staffRoomCount, setStaffRoomCount] = useState(0)
  const [staffRoomTimeSharingEnabled, setStaffRoomTimeSharingEnabled] = useState(false)
  const [mealSlotCapacity, setMealSlotCapacity] = useState<number | null>(null)
  const [mealPreparationSeconds, setMealPreparationSeconds] = useState<number | null>(null)
  const [seed, setSeed] = useState('')
  const [busy, setBusy] = useState(false)
  const [playing, setPlaying] = useState(false)
  const [eventPlayback, setEventPlayback] = useState<EventPlayback>({
    runId: null, events: [], cursorSequence: null, playing: false,
  })
  const [error, setError] = useState('')
  const createRunMutation = useMutation({
    mutationFn: createRunRequest,
    retry: false,
  })
  const advanceMutation = useMutation({
    mutationFn: advanceRunRequest,
    retry: false,
  })
  const resolveMutation = useMutation({
    mutationFn: resolveRunRequest,
    retry: false,
  })
  const pauseMutation = useMutation({
    mutationFn: ({ runId, action }: { runId: number; action: 'pause' | 'resume' }) =>
      setRunPaused(runId, action),
    retry: false,
  })
  const advanceRun = advanceMutation.mutateAsync
  const resolveRun = resolveMutation.mutateAsync
  const [eventHistory, setEventHistory] = useState<EventHistory>({
    runId: null, events: [], limit: 16, hasOlder: null, loading: false,
  })
  const playLock = useRef(false)
  const historyRunId = useRef<number | null>(null)
  const selectedPerson = run?.people.find((person) => person.id === selectedId)
  const runId = run?.id
  const personDetailQueryKey = ['person-detail', runId, selectedId, run?.revision] as const
  const { data: selectedPersonDetail = null, error: personDetailError } = useQuery({
    queryKey: personDetailQueryKey,
    queryFn: async () => {
      if (runId == null || selectedId == null) throw new Error('Select a person in an active run.')
      return { ...await getPersonDetail(runId, selectedId),
        _runId: runId, _personCode: selectedId }
    },
    enabled: runId != null && selectedId != null,
  })
  const updatePersonDetail: React.Dispatch<React.SetStateAction<PersonDetail | null>> = (updater) => {
    queryClient.setQueryData<PersonDetail>(personDetailQueryKey, (previous) => {
      const value = typeof updater === 'function' ? updater(previous ?? null) : updater
      return value ?? undefined
    })
  }
  const currentEventPlayback = eventPlayback.runId === runId ? eventPlayback : null
  const playbackEvents = currentEventPlayback?.events || []
  const selectedPlaybackEvent = playbackEvents.find((event) =>
    event.sequence === currentEventPlayback?.cursorSequence)
  const playbackCursorIndex = playbackEvents.findIndex((event) =>
    event.sequence === currentEventPlayback?.cursorSequence)
  const playbackAtStart = !playbackEvents.length
    || currentEventPlayback?.cursorSequence === playbackEvents[0]?.sequence
  const playbackAtEnd = !playbackEvents.length
    || currentEventPlayback?.cursorSequence === playbackEvents.at(-1)?.sequence
  const eventPlaybackActive = Boolean(currentEventPlayback?.playing)
  const currentEventHistory = eventHistory.runId === runId
    ? eventHistory
    : { runId, events: [], limit: 16, hasOlder: null, loading: false }
  const timelineEvents = run
    ? [...new Map([...run.events, ...currentEventHistory.events]
      .map((event) => [event.sequence, event])).values()]
      .sort((left, right) => left.sequence - right.sequence)
      .slice(-currentEventHistory.limit)
    : []
  const hasOlderEvents = currentEventHistory.hasOlder ?? Boolean(
    run && run.counts.events > timelineEvents.length,
  )

  const loadRun = useCallback(async (id: number) => {
    const value = await queryClient.fetchQuery({
      queryKey: ['run', id], queryFn: () => getRun(id), staleTime: 0,
    })
    setRun(value)
    setFloor(value.locations.some((item) => item.floor === floor) ? floor : 0)
    if (selectedId && !value.people.some((person) => person.id === selectedId)) setSelectedId(null)
    await refreshRuns()
  }, [floor, queryClient, refreshRuns, selectedId])

  const selectRun = async (id: string) => {
    if (!id) return
    const runId = Number(id)
    setError('')
    try {
      await loadRun(runId)
      historyRunId.current = runId
      setEventHistory({ runId, events: [], limit: 16, hasOlder: null, loading: false })
      setEventPlayback({ runId, events: [], cursorSequence: null, playing: false })
    }
    catch (reason: unknown) { setError(errorMessage(reason)) }
  }

  const createRun = async () => {
    setBusy(true); setError(''); setPlaying(false)
    try {
      const request = buildRunCreationRequest({
        provider, scenarioCode: activeScenarioCode, personCount, scenarioDefinition: selectedScenarioDefinition,
        mealSlotCapacity: activeMealSlotCapacity, mealPreparationSeconds: activeMealPreparationSeconds,
        staffRoomCount, staffRoomTimeSharingEnabled, seed,
      })
      const value = await createRunMutation.mutateAsync(request)
      queryClient.setQueryData(['run', value.id], value)
      setRun(value); setFloor(floorWithMostPeople(value)); setSelectedId(null)
      historyRunId.current = value.id
      setEventHistory({ runId: value.id, events: [], limit: 16, hasOlder: null, loading: false })
      setEventPlayback({ runId: value.id, events: [], cursorSequence: null, playing: false })
      await refreshRuns()
    } catch (reason: unknown) { setError(errorMessage(reason)) }
    finally { setBusy(false) }
  }

  const selectScenario = (code: string) => {
    setScenarioCode(code)
    setStaffRoomCount(0)
    setStaffRoomTimeSharingEnabled(false)
  }

  const resolve = async () => {
    if (!run) return
    setBusy(true); setError('')
    try {
      await resolveRun(run.id)
      await loadRun(run.id)
      if (run.provider === 'system_one') await refreshProviderCatalog().catch(() => {})
    } catch (reason: unknown) { setError(errorMessage(reason)) }
    finally { setBusy(false) }
  }

  const advance = async () => {
    if (!run) return
    setBusy(true); setError('')
    try {
      await advanceRun(run.id)
      await loadRun(run.id)
    } catch (reason: unknown) { setError(errorMessage(reason)) }
    finally { setBusy(false) }
  }

  const pulse = useCallback(async () => {
    if (!run || playLock.current) return
    playLock.current = true
    try {
      let resolvedWave = false
      const decisions = run.pending_decisions
      const outstanding = decisions.some((decision) => ['pending', 'failed'].includes(decision.status) ||
        (decision.status === 'claimed' && decision.claim_is_stale))
      const allAnswered = decisions.length > 0 && decisions.every((decision) => decision.status === 'answered')
      const freshClaimed = decisions.some((decision) => decision.status === 'claimed' && !decision.claim_is_stale)
      if (outstanding || allAnswered) {
        await resolveRun(run.id)
        resolvedWave = true
      } else if (freshClaimed) {
        // A live provider call owns this boundary. Refresh its state without advancing simulation time.
      } else {
        const result = await advanceRun(run.id)
        if (result.no_future_work) setPlaying(false)
      }
      const value = await queryClient.fetchQuery({
        queryKey: ['run', run.id], queryFn: () => getRun(run.id), staleTime: 0,
      })
      setRun(value)
      await refreshRuns()
      if (resolvedWave && run.provider === 'system_one') await refreshProviderCatalog().catch(() => {})
    } catch (reason: unknown) { setError(errorMessage(reason)); setPlaying(false) }
    finally { playLock.current = false }
  }, [run, refreshRuns, refreshProviderCatalog, queryClient, resolveRun, advanceRun])

  useEffect(() => {
    if (!playing) return undefined
    const timer = window.setInterval(() => { if (!busy) pulse() }, run?.provider === 'jev' ? 650 : 450)
    return () => window.clearInterval(timer)
  }, [playing, busy, pulse, run?.provider])

  useEffect(() => {
    if (!eventPlaybackActive || !runId) return undefined
    const timer = window.setInterval(() => {
      setEventPlayback((previous) => {
        if (previous.runId !== runId || !previous.playing) return previous
        return { ...previous, ...advancePlayback(previous.events, previous.cursorSequence) }
      })
    }, 1000)
    return () => window.clearInterval(timer)
  }, [eventPlaybackActive, runId])

  const togglePause = async () => {
    if (!run) return
    const action = run.status === 'paused' ? 'resume' : 'pause'
    try { await pauseMutation.mutateAsync({ runId: run.id, action }); await loadRun(run.id) }
    catch (reason: unknown) { setError(errorMessage(reason)) }
  }

  const loadOlderEvents = async () => {
    if (!run || currentEventHistory.loading || !hasOlderEvents) return
    const activeRunId = run.id
    const cursor = timelineEvents[0]?.sequence
    if (!cursor) return
    setEventHistory({ ...currentEventHistory, runId: activeRunId, loading: true })
    try {
      const page = await queryClient.fetchQuery({
        queryKey: ['event-history-page', activeRunId, cursor],
        queryFn: () => getEventHistoryPage(activeRunId, cursor),
        staleTime: Infinity,
      })
      if (historyRunId.current !== activeRunId) return
      setEventHistory((previous) => {
        const existing = previous.runId === activeRunId ? previous.events : []
        const merged = new Map([...existing, ...page.events].map((event) => [event.sequence, event]))
        return {
          runId: activeRunId,
          events: [...merged.values()].sort((left, right) => left.sequence - right.sequence),
          limit: currentEventHistory.limit + page.events.length,
          hasOlder: page.has_older,
          loading: false,
        }
      })
    } catch (reason) {
      if (historyRunId.current !== activeRunId) return
      setEventHistory((previous) => ({ ...previous, runId: activeRunId, loading: false }))
      setError(errorMessage(reason))
    }
  }

  const capturePlaybackWindow = () => {
    if (!run || !timelineEvents.length) return
    const events = freezeEventWindow(timelineEvents)
    setEventPlayback({
      runId: run.id,
      events,
      cursorSequence: events[0]?.sequence ?? null,
      playing: false,
    })
  }

  const stepEventPlayback = (direction: number) => {
    if (!run) return
    setEventPlayback((previous) => {
      const events = previous.runId === run.id && previous.events.length
        ? previous.events : freezeEventWindow(timelineEvents)
      return {
        runId: run.id,
        events,
        cursorSequence: movePlaybackCursor(
          events,
          previous.runId === run.id ? previous.cursorSequence : null,
          direction,
        ),
        playing: false,
      }
    })
  }

  const toggleEventPlayback = () => {
    if (!run) return
    setEventPlayback((previous) => {
      if (previous.runId !== run.id || previous.events.length < 2) return previous
      if (previous.playing) return { ...previous, playing: false }
      if (previous.cursorSequence === previous.events.at(-1)?.sequence) {
        return {
          ...previous,
          cursorSequence: previous.events[0].sequence,
          playing: true,
        }
      }
      return { ...previous, playing: true }
    })
  }

  const selectPerson = (id: number | string) => { setSelectedId(id) }
  const decisions = run?.pending_decisions || []
  const pendingCount = decisions.filter((item) => item.status !== 'applied').length
  const retryableDecisionCount = decisions.filter((item) => ['pending', 'failed'].includes(item.status) ||
    (item.status === 'claimed' && item.claim_is_stale)).length
  const freshClaimedDecisions = decisions.filter((item) => item.status === 'claimed' && !item.claim_is_stale)
  const answeredDecisionCount = decisions.filter((item) => item.status === 'answered').length
  const canApplySavedAnswers = decisions.length > 0 && answeredDecisionCount === decisions.length
  const activities = run?.people.filter((person) => person.activity).length || 0
  const provider = providerOverride || providerCatalog?.default_provider || ''
  const providerDefinitions = providerCatalog?.providers || []
  const selectedProviderDefinition = providerDefinitions.find((item) => item.code === provider)
  const activeScenarioCode = scenarioCode || scenarioConfiguration?.scenarios?.find((item) => item.default)?.code || 'storm_hotel'
  const activeMealSlotCapacity = mealSlotCapacity ?? scenarioConfiguration?.default_meal_slot_capacity ?? 4
  const activeMealPreparationSeconds = mealPreparationSeconds ?? scenarioConfiguration?.default_meal_preparation_seconds ?? 900
  const selectedScenarioDefinition = scenarioConfiguration?.scenarios?.find(
    (item) => item.code === activeScenarioCode,
  )
  const displayedPersonCount = scenarioPopulationForDisplay(selectedScenarioDefinition, personCount)
  const runProviderDefinition = providerDefinitions.find((item) => item.code === run?.provider)
  const providerBlocked = selectedProviderDefinition
    && !['ready', 'not_loaded'].includes(selectedProviderDefinition.status)
    && !selectedProviderDefinition.fallback_ready
  const startupError = runsError || providerCatalogError || scenarioConfigurationError || personDetailError

  return <main className="app-shell">
    <GlobalStyle />
    <header className="topbar">
      <a className="brand" href="#top" aria-label="Hotel simulation">
        <span className="brand-mark">H</span><span>STORM HOTEL <small>SIMULATION LAB</small></span>
      </a>
      <div className="run-picker">
        <label htmlFor="run-select">RUN</label>
        <select id="run-select" value={run?.id || ''} onChange={(event) => selectRun(event.target.value)}>
          <option value="">Choose a run</option>
          {runs.map((item) => <option value={item.id} key={item.id}>Run {item.id} · {item.clock} · {item.status}</option>)}
        </select>
      </div>
      <div className="top-actions">
        <label className="select-wrap"><span>PROVIDER FOR NEW RUNS</span>
          <select value={provider} onChange={(event) => setProviderOverride(event.target.value)} disabled={!providerCatalog}>
            {providerDefinitions.map((item) => <option value={item.code} key={item.code}
              disabled={!['ready', 'not_loaded'].includes(item.status) && !item.fallback_ready}>
              {item.label}{item.default ? ' · default' : ''}{item.status !== 'ready' ? ` · ${item.status.replaceAll('_', ' ')}` : ''}
            </option>)}
          </select>
          {selectedProviderDefinition?.code === 'system_one' && <small className={`provider-readiness ${selectedProviderDefinition.status}`}>
            {selectedProviderDefinition.status === 'ready'
              ? `Local model ready · ${selectedProviderDefinition.model} · ${selectedProviderDefinition.loaded_context_tokens} tokens`
              : selectedProviderDefinition.status === 'not_loaded'
                ? `Local model will load on first decision · hosted fallback ${selectedProviderDefinition.fallback_ready ? 'ready' : 'unavailable'}`
                : `${selectedProviderDefinition.action} · hosted fallback ${selectedProviderDefinition.fallback_ready ? 'ready' : 'unavailable'}`}
          </small>}
        </label>
        <label className="select-wrap"><span>SCENARIO</span>
          <select value={activeScenarioCode} onChange={(event) => selectScenario(event.target.value)}
            disabled={!scenarioConfiguration}>
            {(scenarioConfiguration?.scenarios || []).map((item) =>
              <option value={item.code} key={item.code}>{item.label}</option>)}
          </select>
          {selectedScenarioDefinition?.person_count && <small>
            {selectedScenarioDefinition.guest_count} guests + {selectedScenarioDefinition.staff_count} staff
            {' '}· {selectedScenarioDefinition.schedule}
            {selectedScenarioDefinition.experimental ? ' · experimental' : ''}
          </small>}
        </label>
        <label className="count-wrap"><span>PEOPLE</span>
          <select value={displayedPersonCount}
            onChange={(event) => setPersonCount(Number(event.target.value))}
            disabled={Boolean(selectedScenarioDefinition?.person_count)}>
            <option value={12}>12</option><option value={30}>30</option>
            <option value={100}>100</option><option value={112}>112</option>
          </select>
          <small>{scenarioConfiguration?.population_guidance}</small>
        </label>
        {(selectedScenarioDefinition?.staff_room_count_options?.length || 0) > 1 &&
          <label className="count-wrap"><span>STAFF BEDROOMS</span>
            <select value={staffRoomCount} onChange={(event) => setStaffRoomCount(Number(event.target.value))}>
              {selectedScenarioDefinition?.staff_room_count_options?.map((count) =>
                <option value={count} key={count}>{count === 0 ? 'Standard allocation' : count}</option>)}
            </select>
          </label>}
        {selectedScenarioDefinition?.staff_room_time_sharing_supported && staffRoomCount === 6 &&
          <label className="count-wrap"><span>TIME-SHARE STAFF ROOMS</span>
            <input type="checkbox" checked={staffRoomTimeSharingEnabled}
              onChange={(event) => setStaffRoomTimeSharingEnabled(event.target.checked)} />
            <small>Experimental. Each logical sleeping place is shared only after both staff agree and a holder explicitly hands it over.</small>
          </label>}
        <label className="count-wrap"><span>COOK SLOTS</span>
          <select value={activeMealSlotCapacity} onChange={(event) => setMealSlotCapacity(Number(event.target.value))}
            disabled={!scenarioConfiguration}>
            {(scenarioConfiguration?.meal_slot_capacity_values || []).map((value) =>
              <option value={value} key={value}>{value} per cook</option>)}
          </select>
        </label>
        <label className="count-wrap"><span>PREP TIME</span>
          <select value={activeMealPreparationSeconds}
            onChange={(event) => setMealPreparationSeconds(Number(event.target.value))}
            disabled={!scenarioConfiguration}>
            {(scenarioConfiguration?.meal_preparation_duration_seconds || []).map((value) =>
              <option value={value} key={value}>{value / 60} min/order</option>)}
          </select>
        </label>
        <label className="seed-wrap"><span>SEED · blank is random</span>
          <input inputMode="numeric" type="number" min="0" max="2147483647" value={seed}
            onChange={(event) => setSeed(event.target.value)} placeholder="Random" />
        </label>
        <button className="primary-button" onClick={createRun} disabled={busy || !provider || providerBlocked}>New simulation <span>＋</span></button>
      </div>
    </header>

    <nav className="app-navigation" aria-label="Primary">
      <Link to="/" aria-current={location.pathname === '/' ? 'page' : undefined}>Simulation</Link>
      <Link to="/dashboard" aria-current={location.pathname === '/dashboard' ? 'page' : undefined}>Dashboard</Link>
    </nav>

    {startupError && <div className="error-banner" role="alert">{errorMessage(startupError)}</div>}

    <Routes>
      <Route path="/dashboard" element={<ManagerDashboard />} />
      <Route path="/" element={<SimulationPage>{!run ? <section className="welcome panel">
      <div className="eyebrow">DISCRETE EVENT HOTEL MODEL</div>
      <h1>A small world,<br />under pressure.</h1>
      <p>Build a procedurally generated hotel, seed the start-of-evening history, and inspect what each person knows and chooses.</p>
      <button className="primary-button" onClick={createRun} disabled={busy || !provider || providerBlocked}>Create a 12-person run <span>→</span></button>
      <div className="welcome-notes"><span>SIMPY EVENT LOOP</span><span>DJANGO + MYSQL STATE</span><span>LOCAL SYSTEM ONE · HOSTED JEV FALLBACK</span></div>
    </section> : <>
      <section className="run-strip">
        <div className="run-title"><div className="eyebrow">{run.scenario.replaceAll('_', ' ').toUpperCase()} · RUN {run.id} · SEED {run.seed} · {run.bootstrap_ruleset} · {runProviderDefinition?.label || run.provider} · {run.meal_slot_capacity} SLOTS · {run.meal_preparation_seconds / 60} MIN/ORDER</div>
          <h1>Storm shelter</h1></div>
        <div className="time-readout"><span>SIMULATION CLOCK</span><strong>{run.clock}</strong><small>DAY {run.day} · {run.simulation_time.toLocaleString()}s elapsed</small></div>
        <div className="run-status"><i className={`status-light ${run.status}`} />{run.status}</div>
        <div className="run-controls">
          <button className="control-button play-button" onClick={() => setPlaying(!playing)} disabled={busy || run.status === 'complete'}>
            {playing ? 'Ⅱ Pause auto-advance' : '▶ Auto-advance simulation'}
          </button>
          <button className="control-button" onClick={togglePause} disabled={busy}>{run.status === 'paused' ? 'Resume' : 'Pause'}</button>
          <button className="control-button" onClick={pendingCount ? resolve : advance}
            disabled={busy || playing || (pendingCount > 0 && retryableDecisionCount === 0 && !canApplySavedAnswers)}>
            {busy ? 'Working…' : retryableDecisionCount ? `Resolve ${retryableDecisionCount} decisions`
              : canApplySavedAnswers ? 'Apply saved answers' : freshClaimedDecisions.length
                ? 'Decision response in progress' : 'Next boundary →'}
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
            <div className="board-meta"><span>{run.counts.people} people</span><span>{activities} in activity</span>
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
              </>}
              <div className="section-head"><div><div className="eyebrow">SERVICE STATE</div><h2>Reception service</h2></div>
                <span className="count-pill">{run.reception_service?.queued || 0} waiting</span></div>
              {!run.reception_service ? <p className="muted">No reception service data.</p> : <div className="meal-status-grid">
                <div><strong>{run.reception_service.in_service}</strong><span>in service</span></div>
                <div><strong>{run.reception_service.capacity}</strong><span>desk slots</span></div>
                <div><strong>{run.reception_service.service_seconds}s</strong><span>service duration</span></div>
              </div>}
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
          <PersonPanel key={`${run.id}:${selectedId}`} runId={run.id} person={selectedPerson}
            detail={selectedPersonDetail} onDetailUpdate={updatePersonDetail}
            onClose={() => setSelectedId(null)} />
        </aside>
      </div>
      <footer className="app-footer"><span>SIMPY CLOCK · {run.simulation_time}s</span>
        <span>REVISION {run.revision} · {run.counts.activities} recorded activities · {run.counts.evidence} evidence records</span>
      </footer>
    </>}</SimulationPage>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  </main>
}
