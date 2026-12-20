import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { ensureDependencyInstall, inspectDependencyInstall } from './dependency-integrity.mjs'

const temporaryRoots = []

function createInstallState() {
  const root = mkdtempSync(path.join(os.tmpdir(), 'frontend-dependency-integrity-'))
  temporaryRoots.push(root)
  const packagePath = 'node_modules/@tanstack/react-query'
  const packageEntry = {
    version: '5.108.7',
    resolved: 'https://registry.npmjs.org/@tanstack/react-query/-/react-query-5.108.7.tgz',
    integrity: 'sha512-test-integrity',
  }
  const manifest = {
    dependencies: { '@tanstack/react-query': '^5.108.7' },
    devDependencies: {},
    optionalDependencies: {},
  }
  const lock = {
    lockfileVersion: 3,
    packages: {
      '': {
        dependencies: { '@tanstack/react-query': '^5.108.7' },
        devDependencies: {},
        optionalDependencies: {},
      },
      [packagePath]: packageEntry,
      'node_modules/@esbuild/linux-x64': {
        version: '0.28.2',
        optional: true,
        os: ['linux'],
        cpu: ['x64'],
      },
    },
  }
  const installedLock = { lockfileVersion: 3, packages: {} }
  mkdirSync(path.join(root, 'node_modules'), { recursive: true })
  writeState(root, manifest, lock, installedLock)
  return { root, manifest, lock, installedLock, packagePath, packageEntry }
}

function writeState(root, manifest, lock, installedLock) {
  writeFileSync(path.join(root, 'package.json'), JSON.stringify(manifest))
  writeFileSync(path.join(root, 'package-lock.json'), JSON.stringify(lock))
  writeFileSync(path.join(root, 'node_modules', '.package-lock.json'), JSON.stringify(installedLock))
}

afterEach(() => {
  for (const root of temporaryRoots.splice(0)) rmSync(root, { recursive: true, force: true })
})

describe('frontend dependency install integrity', () => {
  it('detects a newly locked direct dependency missing from node_modules', () => {
    const state = createInstallState()
    const result = inspectDependencyInstall({
      ...state,
      nodeModulesPath: path.join(state.root, 'node_modules'),
      platform: 'win32',
      arch: 'x64',
    })

    expect(result.problems).toContain(`${state.packagePath} is missing from the installed dependency tree`)
  })

  it('ignores optional packages locked only for another platform', () => {
    const state = createInstallState()
    mkdirSync(path.join(state.root, state.packagePath), { recursive: true })
    state.installedLock.packages[state.packagePath] = state.packageEntry
    writeState(state.root, state.manifest, state.lock, state.installedLock)
    const result = inspectDependencyInstall({
      ...state,
      nodeModulesPath: path.join(state.root, 'node_modules'),
      platform: 'win32',
      arch: 'x64',
    })

    expect(result.problems).toEqual([])
  })

  it('runs npm ci and rechecks the installed tree when a locked dependency is missing', () => {
    const state = createInstallState()
    const log = { info: () => {}, warn: () => {} }
    let installCalls = 0

    ensureDependencyInstall(state.root, {
      env: { npm_execpath: 'npm-cli.js' },
      log,
      spawn: (command, args, options) => {
        installCalls += 1
        expect(command).toBe(process.execPath)
        expect(args).toEqual(['npm-cli.js', 'ci'])
        expect(options.cwd).toBe(state.root)
        mkdirSync(path.join(state.root, state.packagePath), { recursive: true })
        state.installedLock.packages[state.packagePath] = state.packageEntry
        const linuxX64PackagePath = 'node_modules/@esbuild/linux-x64'
        if (process.platform === 'linux' && process.arch === 'x64') {
          mkdirSync(path.join(state.root, linuxX64PackagePath), { recursive: true })
          state.installedLock.packages[linuxX64PackagePath] = state.lock.packages[linuxX64PackagePath]
        }
        writeState(state.root, state.manifest, state.lock, state.installedLock)
        return { status: 0 }
      },
    })

    expect(installCalls).toBe(1)
  })

  it('does not run npm ci when package.json and its lock disagree', () => {
    const state = createInstallState()
    state.manifest.dependencies['@tanstack/react-query'] = '^5.0.0'
    writeState(state.root, state.manifest, state.lock, state.installedLock)
    let installCalls = 0

    expect(() => ensureDependencyInstall(state.root, {
      env: { npm_execpath: 'npm-cli.js' },
      log: { info: () => {}, warn: () => {} },
      spawn: () => {
        installCalls += 1
        return { status: 0 }
      },
    })).toThrow('package.json and package-lock.json differ in dependencies')

    expect(installCalls).toBe(0)
  })

  it('fails startup with recovery guidance when npm ci cannot replace the stale tree', () => {
    const state = createInstallState()

    expect(() => ensureDependencyInstall(state.root, {
      env: { npm_execpath: 'npm-cli.js' },
      log: { info: () => {}, warn: () => {} },
      spawn: () => ({ status: 1 }),
    })).toThrow('Stop any other Vite server using this checkout')
  })
})
