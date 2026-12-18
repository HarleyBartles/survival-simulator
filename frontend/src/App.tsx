import { useCallback, useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, Navigate, Route, Routes, useLocation } from 'react-router'
import { advancePlayback, freezeEventWindow, movePlaybackCursor } from './eventPlayback'
import { floorWithMostPeople } from './floorUtils'
import { buildRunCreationRequest, scenarioPopulationForDisplay } from './scenarioSelection'
import ManagerDashboard from './dashboard/ManagerDashboard'
import SimulationPage from './pages/SimulationPage'
import { AppFrame, GlobalStyle } from './app/styles'
import { advanceRun as advanceRunRequest, createRun as createRunRequest, getEventHistoryPage,
  getPersonDetail, getRun, getScenarioConfiguration, listDecisionProviders, listRuns,
  resolveRun as resolveRunRequest, setRunPaused, updateRunCleaningSetting,
  updateRunReceptionCapacity } from './app/simulationApi'
import type { EventHistory, EventPlayback, PersonDetail, SimulationRun } from './app/simulationTypes'

function errorMessage(reason: unknown): string {
  return reason instanceof Error ? reason.message : 'The request failed.'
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
  const [guestRoomCleaningSeconds, setGuestRoomCleaningSeconds] = useState<number | null>(null)
  const [receptionServiceCapacity, setReceptionServiceCapacity] = useState<number | null>(null)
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
    : { runId: runId ?? null, events: [], limit: 16, hasOlder: null, loading: false }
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
        guestRoomCleaningSeconds: activeGuestRoomCleaningSeconds,
        receptionServiceCapacity: activeReceptionServiceCapacity,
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

  const changeRunCleaningSetting = async (seconds: number) => {
    if (!run) return
    setBusy(true); setError('')
    try {
      const updated = await updateRunCleaningSetting(run.id, seconds)
      queryClient.setQueryData(['run', run.id], updated)
      setRun(updated)
      await refreshRuns()
    } catch (reason: unknown) { setError(errorMessage(reason)) }
    finally { setBusy(false) }
  }

  const changeRunReceptionCapacity = async (capacity: number) => {
    if (!run) return
    setBusy(true); setError('')
    try {
      const updated = await updateRunReceptionCapacity(run.id, capacity)
      queryClient.setQueryData(['run', run.id], updated)
      setRun(updated)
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
  const activeGuestRoomCleaningSeconds = guestRoomCleaningSeconds
    ?? scenarioConfiguration?.default_guest_room_cleaning_seconds ?? 600
  const activeReceptionServiceCapacity = receptionServiceCapacity
    ?? scenarioConfiguration?.default_reception_service_capacity ?? 1
  const selectedScenarioDefinition = scenarioConfiguration?.scenarios?.find(
    (item) => item.code === activeScenarioCode,
  )
  const displayedPersonCount = scenarioPopulationForDisplay(selectedScenarioDefinition, personCount)
  const runProviderDefinition = providerDefinitions.find((item) => item.code === run?.provider)
  const providerBlocked = selectedProviderDefinition
    && !['ready', 'not_loaded'].includes(selectedProviderDefinition.status)
    && !selectedProviderDefinition.fallback_ready
  const startupError = runsError || providerCatalogError || scenarioConfigurationError || personDetailError
  const simulationPage = <SimulationPage
    run={run} createRun={createRun} busy={busy} provider={provider} providerBlocked={providerBlocked}
    cleaningDurationOptions={scenarioConfiguration?.guest_room_cleaning_duration_seconds || []}
    updateCleaningSetting={changeRunCleaningSetting}
    receptionServiceCapacityOptions={scenarioConfiguration?.reception_service_capacity_values || []}
    updateReceptionServiceCapacity={changeRunReceptionCapacity}
    runProviderDefinition={runProviderDefinition} playing={playing} setPlaying={setPlaying} togglePause={togglePause}
    pendingCount={pendingCount} resolve={resolve} advance={advance} error={error} setError={setError}
    freshClaimedDecisions={freshClaimedDecisions} canApplySavedAnswers={canApplySavedAnswers}
    retryableDecisionCount={retryableDecisionCount} decisions={decisions} activities={activities} floor={floor}
    setFloor={setFloor} selectPerson={selectPerson} selectedId={selectedId} selectedPerson={selectedPerson}
    selectedPersonDetail={selectedPersonDetail} updatePersonDetail={updatePersonDetail}
    closePerson={() => setSelectedId(null)} eventPlaybackActive={eventPlaybackActive} playbackEvents={playbackEvents}
    timelineEvents={timelineEvents} selectedPlaybackEvent={selectedPlaybackEvent} playbackCursorIndex={playbackCursorIndex}
    playbackAtStart={playbackAtStart} playbackAtEnd={playbackAtEnd} capturePlaybackWindow={capturePlaybackWindow}
    stepEventPlayback={stepEventPlayback} toggleEventPlayback={toggleEventPlayback} hasOlderEvents={hasOlderEvents}
    currentEventHistory={currentEventHistory} loadOlderEvents={loadOlderEvents} />

  return <AppFrame className="app-shell">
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
        <label className="count-wrap"><span>ROOM CLEANING TIME</span>
          <select value={activeGuestRoomCleaningSeconds}
            onChange={(event) => setGuestRoomCleaningSeconds(Number(event.target.value))}
            disabled={!scenarioConfiguration}>
            {(scenarioConfiguration?.guest_room_cleaning_duration_seconds || []).map((value) =>
              <option value={value} key={value}>{value / 60} min/room</option>)}
          </select>
          <small>Default 10 minutes is a working assumption, not calibrated.</small>
        </label>
        <label className="count-wrap"><span>RECEPTION SERVICE SLOTS</span>
          <select value={activeReceptionServiceCapacity}
            onChange={(event) => setReceptionServiceCapacity(Number(event.target.value))}
            disabled={!scenarioConfiguration}>
            {(scenarioConfiguration?.reception_service_capacity_values || []).map((value) =>
              <option value={value} key={value}>{value}</option>)}
          </select>
          <small>Maximum concurrent services. Default is one.</small>
        </label>
        <label className="seed-wrap"><span>SEED · blank is random</span>
          <input inputMode="numeric" type="number" min="0" max="2147483647" value={seed}
            onChange={(event) => setSeed(event.target.value)} placeholder="Random" />
        </label>
        <button className="primary-button" onClick={createRun} disabled={busy || !provider || providerBlocked}>New simulation <span>＋</span></button>
      </div>
    </header>

    <nav className="app-navigation" aria-label="Primary">
      <Link to="/simulation" aria-current={location.pathname === '/' || location.pathname.startsWith('/simulation') ? 'page' : undefined}>Simulation</Link>
      <Link to="/dashboard/stages/" aria-current={location.pathname.startsWith('/dashboard') ? 'page' : undefined}>Dashboard</Link>
    </nav>

    {startupError && <div className="error-banner" role="alert">{errorMessage(startupError)}</div>}

    <Routes>
      <Route path="/dashboard/*" element={<ManagerDashboard />} />
      <Route path="/simulation" element={simulationPage} />
      <Route path="/" element={<Navigate to="/simulation" replace />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  </AppFrame>
}
