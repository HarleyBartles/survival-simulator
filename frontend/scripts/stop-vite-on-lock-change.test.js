import os from 'node:os'
import path from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { stopViteOnDependencyChange } from './stop-vite-on-lock-change.mjs'

describe('stop Vite when dependency files change', () => {
  it('stops the running server when package metadata changes, but ignores source edits', () => {
    let onEvent
    const close = vi.fn(() => Promise.resolve())
    const server = {
      watcher: {
        add: vi.fn(),
        on: vi.fn((eventName, callback) => {
          if (eventName === 'all') onEvent = callback
        }),
      },
      close,
    }
    const error = vi.spyOn(console, 'error').mockImplementation(() => {})
    const frontendRoot = path.join(os.tmpdir(), 'project', 'frontend')

    stopViteOnDependencyChange(frontendRoot).configureServer(server)
    onEvent('change', path.join(frontendRoot, 'src', 'App.tsx'))
    expect(close).not.toHaveBeenCalled()

    onEvent('change', path.join(frontendRoot, 'package-lock.json'))
    onEvent('change', path.join(frontendRoot, 'package-lock.json'))

    expect(server.watcher.add).toHaveBeenCalledWith([
      path.resolve(frontendRoot, 'package.json'),
      path.resolve(frontendRoot, 'package-lock.json'),
    ])
    expect(close).toHaveBeenCalledTimes(1)
    expect(error).toHaveBeenCalledWith(expect.stringContaining('dependency files changed'))
  })
})
