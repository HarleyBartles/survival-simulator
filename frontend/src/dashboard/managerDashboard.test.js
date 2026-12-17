import assert from 'node:assert/strict'
import { build } from 'esbuild'
import { JSDOM } from 'jsdom'
import test from 'node:test'
import { mkdir, mkdtemp, rm } from 'node:fs/promises'
import path from 'node:path'
import { pathToFileURL } from 'node:url'

const fixtureRun = (status = 'running') => ({
  id: 7,
  status,
  scenario: 'storm_hotel',
  seed: 17,
  bootstrap_ruleset: 'v2',
  provider: 'heuristic',
  meal_slot_capacity: 4,
  meal_preparation_seconds: 900,
  clock: '18:00',
  day: 1,
  simulation_time: 0,
  revision: 1,
  counts: { people: 0, events: 0, activities: 0, evidence: 0 },
  pending_decisions: [],
  people: [],
  locations: [{ id: 'room', floor: 0 }],
  connections: [],
  events: [],
  staff_tasks: [],
  decision_input_signals: [],
})

const snapshot = {
  generated_at: '2026-12-17T10:00:00Z',
  roadmap: { available: true, source: 'Fetched origin/main', revision: 'a'.repeat(40), stages: [{
    stage_id: '1', stage: '1. Establish the hotel', scope: 'Current stage scope', evidence: 'Active: current work',
    status: 'active', stage_status: 'active', status_counts: {}, slice_counts: { active: 1, pending: 0, blocked: 0, done: 0 },
    slices: [{ slice_id: 'slice-1', sub_slice: 'Stage one slice', status: 'active', current_goal: 'Keep the live goal', assigned_session: 'Session 1', blocker: '', evidence: '' }],
  }], status_counts: { active: 1, pending: 0, blocked: 0, done: 0 }, warnings: [] },
  work_slices: { available: true, items: [], freshness: '2026-12-17T09:59:00Z', status_counts: { active: 1, queued: 0, blocked: 0, done: 0 }, warnings: [{ code: 'invalid_row', message: 'One malformed slice row was excluded.' }] },
  sessions: { available: true, summary: '1 session · 1 working', items: [{ session: 'Session 1', status: 'active', focus: 'Stage 1: Current task', verified_at: '2026-12-17T10:00:00Z' }], freshness: '2026-12-17T10:00:00Z', warnings: [{ code: 'owner_card_missing', message: 'A rostered owner card is missing.' }] },
  manager_queue: { available: true, status_counts: { active: 1, queued: 0, blocked: 0, done: 1 }, items: [{ status: 'active', work_item: 'Review the dashboard', why_it_matters: 'Preserve manager handoff', next_action: 'Review', clears_when: 'Checks pass' }], completed: [{ work_item: 'Earlier work', verified_at: '2026-12-16T10:00:00Z' }], warnings: [] },
  design_questions: { available: true, items: [{ details: 'Question context', question: 'Which stage is next?', consequence: 'Changes priorities', recommendation: 'Keep the current roadmap' }], warnings: [] },
  sources: { sessions_roster_modified_at: '2026-12-17T09:58:00Z' },
}

async function mountApp({ runStatus = 'running' } = {}) {
  const tempRoot = path.resolve('node_modules/.cache')
  await mkdir(tempRoot, { recursive: true })
  const temp = await mkdtemp(path.join(tempRoot, 'manager-dashboard-test-'))
  const bundlePath = path.join(temp, 'App.mjs')
  await build({
    entryPoints: [path.resolve('src/App.jsx')],
    outfile: bundlePath,
    bundle: true,
    format: 'esm',
    platform: 'node',
    packages: 'external',
    loader: { '.css': 'empty' },
    jsx: 'automatic',
  })

  const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', {
    url: 'http://localhost/',
    pretendToBeVisual: true,
  })
  const previous = Object.fromEntries(['window', 'document', 'navigator', 'HTMLElement', 'Event', 'IS_REACT_ACT_ENVIRONMENT', 'fetch', 'ResizeObserver']
    .map((key) => [key, globalThis[key]]))
  for (const [key, value] of Object.entries({
    window: dom.window,
    document: dom.window.document,
    navigator: dom.window.navigator,
    HTMLElement: dom.window.HTMLElement,
    Event: dom.window.Event,
    IS_REACT_ACT_ENVIRONMENT: true,
  })) Object.defineProperty(globalThis, key, { configurable: true, writable: true, value })
  globalThis.ResizeObserver = class { observe() {} disconnect() {} }

  const calls = []
  const intervals = new Map()
  let nextInterval = 1
  dom.window.setInterval = (callback, delay) => {
    const id = nextInterval++
    intervals.set(id, { callback, delay })
    return id
  }
  dom.window.clearInterval = (id) => intervals.delete(id)
  globalThis.fetch = async (url, options = {}) => {
    const pathName = String(url)
    const method = options.method || 'GET'
    calls.push({ path: pathName, method })
    if (pathName === '/api/runs/' && method === 'GET') return response({ runs: [{ id: 7, clock: '18:00', status: runStatus }] })
    if (pathName === '/api/decision-providers/') return response({ default_provider: 'heuristic', providers: [] })
    if (pathName === '/api/scenario-configuration/') return response({ scenarios: [] })
    if (pathName === '/api/runs/7/' && method === 'GET') return response(fixtureRun(runStatus))
    if (pathName === '/api/runs/7/advance/' && method === 'POST') return response({})
    if (pathName === '/api/manager-dashboard/') return response(snapshot)
    throw new Error(`Unexpected request: ${method} ${pathName}`)
  }

  const React = await import('react')
  const { createRoot } = await import('react-dom/client')
  const { default: App } = await import(pathToFileURL(bundlePath).href)
  const { act } = React
  const root = createRoot(document.getElementById('root'))
  await act(async () => root.render(React.createElement(App)))
  await act(async () => settle())
  const select = document.querySelector('#run-select')
  await act(async () => {
    Object.getOwnPropertyDescriptor(dom.window.HTMLSelectElement.prototype, 'value').set.call(select, '7')
    select.dispatchEvent(new dom.window.Event('input', { bubbles: true }))
    select.dispatchEvent(new dom.window.Event('change', { bubbles: true }))
  })
  await act(async () => settle())

  return {
    calls,
    intervals,
    root,
    act,
    async click(label) {
      const control = [...document.querySelectorAll('a,button')].find((item) => item.textContent.trim() === label)
      assert.ok(control, `expected control “${label}”`)
      await act(async () => control.click())
    },
    async close() {
      await act(async () => root.unmount())
      dom.window.close()
      for (const [key, value] of Object.entries(previous)) {
        if (value === undefined) delete globalThis[key]
        else Object.defineProperty(globalThis, key, { configurable: true, writable: true, value })
      }
      await rm(temp, { recursive: true, force: true })
    },
  }
}

function response(body) {
  return { ok: true, status: 200, json: async () => body, text: async () => JSON.stringify(body) }
}

const settle = async () => {
  await new Promise((resolve) => setImmediate(resolve))
  await new Promise((resolve) => setImmediate(resolve))
}

test('dashboard navigation keeps one App playback scheduler and never mutates from the dashboard', async () => {
  const mounted = await mountApp()
  try {
    const { calls, intervals, act } = mounted
    const initialMutations = calls.filter((call) => call.method !== 'GET').length
    await mounted.click('▶ Auto-advance simulation')
    const dashboardLink = [...document.querySelectorAll('a')].find((link) => link.textContent.trim() === 'Dashboard')
    assert.ok(dashboardLink, 'the simulation view exposes Dashboard navigation')
    await act(async () => dashboardLink.click())
    await settle()

    assert.equal(document.querySelector('a[aria-current="page"]')?.textContent.trim(), 'Dashboard')
    assert.match(document.body.textContent, /1\. Establish the hotel/)
    assert.match(document.body.textContent, /Stage one slice/)
    assert.match(document.body.textContent, /One malformed slice row was excluded/)
    assert.equal([...intervals.values()].filter((timer) => timer.delay === 450 || timer.delay === 650).length, 1)
    assert.equal([...intervals.values()].filter((timer) => timer.delay === 30000).length, 1)
    assert.equal(calls.filter((call) => call.method !== 'GET').length, initialMutations)
    assert.ok(document.body.textContent.includes('Snapshot refreshed 2026-12-17T10:00:00Z'))
    assert.ok(document.body.textContent.includes('2026-12-17T09:59:00Z'))
    assert.ok(document.body.textContent.includes('2026-12-17T09:58:00Z'))

    await mounted.click('Sessions')
    assert.match(document.body.textContent, /Session 1/)
    assert.match(document.body.textContent, /A rostered owner card is missing/)
    assert.match(document.body.textContent, /Review the dashboard/)
    assert.match(document.body.textContent, /Which stage is next\?/)
    assert.match(document.body.textContent, /Completed manager work \(1\)/)
    await mounted.click('Stages')

    const simulationTimer = [...intervals.values()].find((timer) => timer.delay === 450 || timer.delay === 650)
    await act(async () => simulationTimer.callback())
    await settle()
    assert.equal(calls.filter((call) => call.path.endsWith('/advance/') || call.path.endsWith('/resolve/')).length, 1)
    assert.ok(calls.filter((call) => call.path === '/api/manager-dashboard/').every((call) => call.method === 'GET'))

    const dashboardPolls = calls.filter((call) => call.path === '/api/manager-dashboard/').length
    const dashboardTimer = [...intervals.values()].find((timer) => timer.delay === 30000)
    await act(async () => dashboardTimer.callback())
    await settle()
    assert.equal(calls.filter((call) => call.path === '/api/manager-dashboard/').length, dashboardPolls + 1)
    assert.equal(calls.filter((call) => call.method !== 'GET').length, initialMutations + 1)

    await mounted.click('Simulation')
    assert.equal(document.querySelector('a[aria-current="page"]')?.textContent.trim(), 'Simulation')
    assert.ok(document.querySelector('button.play-button')?.textContent.includes('Pause auto-advance'))
    assert.equal([...intervals.values()].filter((timer) => timer.delay === 450 || timer.delay === 650).length, 1)
  } finally {
    await mounted.close()
  }
})

test('switching a paused run to the dashboard never starts playback', async () => {
  const mounted = await mountApp({ runStatus: 'paused' })
  try {
    const { calls, intervals } = mounted
    await mounted.click('Dashboard')
    assert.equal([...intervals.values()].filter((timer) => timer.delay === 450 || timer.delay === 650).length, 0)
    assert.equal(calls.filter((call) => call.method !== 'GET').length, 0)
    assert.ok(calls.filter((call) => call.path === '/api/manager-dashboard/').every((call) => call.method === 'GET'))
    await mounted.click('Simulation')
    assert.equal([...intervals.values()].filter((timer) => timer.delay === 450 || timer.delay === 650).length, 0)
  } finally {
    await mounted.close()
  }
})
