import assert from 'node:assert/strict'
import { build } from 'esbuild'
import test from 'node:test'
import { mkdir, mkdtemp, rm } from 'node:fs/promises'
import path from 'node:path'
import { pathToFileURL } from 'node:url'

async function loadStageDashboard() {
  const tempRoot = path.resolve('node_modules/.cache')
  await mkdir(tempRoot, { recursive: true })
  const temp = await mkdtemp(path.join(tempRoot, 'stage-dashboard-test-'))
  const bundlePath = path.join(temp, 'StageDashboard.mjs')
  await build({
    entryPoints: [path.resolve('src/dashboard/StageDashboard.jsx')],
    outfile: bundlePath,
    bundle: true,
    format: 'esm',
    platform: 'node',
    packages: 'external',
    jsx: 'automatic',
  })
  const component = await import(pathToFileURL(bundlePath).href)
  return { component: component.default, cleanup: () => rm(temp, { recursive: true, force: true }) }
}

const statuses = ['active', 'pending', 'blocked', 'done']

test('cross-stage slices render their status badge', async () => {
  const { component: StageDashboard, cleanup } = await loadStageDashboard()
  try {
    const React = await import('react')
    const { renderToStaticMarkup } = await import('react-dom/server')
    const snapshot = {
      roadmap: {
        available: true,
        source: 'Fetched origin/main',
        revision: 'a'.repeat(40),
        stages: [],
        status_counts: { active: 1, pending: 1, blocked: 1, done: 1 },
        cross_stage_slices: statuses.map((status) => ({
          slice_id: status,
          sub_slice: `${status} shared slice`,
          status,
          current_goal: `${status} shared goal`,
          assigned_session: 'Session 4',
        })),
        warnings: [],
      },
      work_slices: { available: true, warnings: [], cross_stage_items: [] },
    }
    const markup = renderToStaticMarkup(React.createElement(StageDashboard, { snapshot }))

    for (const status of statuses) {
      assert.match(markup, new RegExp(`<span class="dashboard-badge ${status}">${status === 'done' ? 'Done' : status[0].toUpperCase() + status.slice(1)}</span>`))
    }
  } finally {
    await cleanup()
  }
})
