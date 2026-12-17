import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { spawnSync } from 'node:child_process'

const dependencyFields = ['dependencies', 'devDependencies', 'optionalDependencies']

function sameMap(left, right) {
  const leftEntries = Object.entries(left ?? {}).sort(([a], [b]) => a.localeCompare(b))
  const rightEntries = Object.entries(right ?? {}).sort(([a], [b]) => a.localeCompare(b))
  return JSON.stringify(leftEntries) === JSON.stringify(rightEntries)
}

function platformAllows(values, current) {
  if (!Array.isArray(values) || values.length === 0) return true

  const normalized = values.map((value) => value.toLowerCase())
  if (normalized.includes(`!${current}`)) return false

  const allowed = normalized.filter((value) => !value.startsWith('!'))
  return allowed.length === 0 || allowed.includes(current)
}

function optionalPackageApplies(entry, platform, arch) {
  if (!entry.optional) return true
  if (!entry.os && !entry.cpu) return false
  return platformAllows(entry.os, platform) && platformAllows(entry.cpu, arch)
}

export function inspectDependencyInstall({
  manifest,
  lock,
  installedLock,
  nodeModulesPath,
  platform = process.platform,
  arch = process.arch,
}) {
  const problems = []
  let repairable = true
  const lockedRoot = lock.packages?.['']

  if (!lock.packages || typeof lock.packages !== 'object') {
    problems.push('package-lock.json does not contain npm package metadata')
    repairable = false
  }
  if (!lockedRoot) {
    problems.push('package-lock.json has no root package entry')
    repairable = false
  } else {
    for (const field of dependencyFields) {
      if (!sameMap(manifest[field], lockedRoot[field])) {
        problems.push(`package.json and package-lock.json differ in ${field}`)
        repairable = false
      }
    }
  }

  const expectedPackages = lock.packages ?? {}
  if (!installedLock || !installedLock.packages || typeof installedLock.packages !== 'object') {
    problems.push(!installedLock ? 'node_modules/.package-lock.json is missing' : 'installed npm package metadata is missing or unreadable')
    return { problems, repairable }
  }
  const actualPackages = installedLock.packages

  for (const [packagePath, expected] of Object.entries(expectedPackages)) {
    if (!packagePath) continue

    const actual = actualPackages[packagePath]
    if (!actual) {
      if (optionalPackageApplies(expected, platform, arch)) {
        problems.push(`${packagePath} is missing from the installed dependency tree`)
      }
      continue
    }

    for (const field of ['version', 'resolved', 'integrity']) {
      if (expected[field] !== undefined && actual[field] !== expected[field]) {
        problems.push(`${packagePath} has stale ${field} metadata`)
        break
      }
    }

    if (!existsSync(path.join(path.dirname(nodeModulesPath), packagePath))) {
      problems.push(`${packagePath} is recorded as installed but its directory is missing`)
    }
  }

  for (const packagePath of Object.keys(actualPackages)) {
    if (packagePath && !Object.hasOwn(expectedPackages, packagePath)) {
      problems.push(`${packagePath} is installed but absent from package-lock.json`)
    }
  }

  for (const field of dependencyFields) {
    for (const name of Object.keys(manifest[field] ?? {})) {
      if (!Object.hasOwn(expectedPackages, `node_modules/${name}`)) {
        problems.push(`${name} is declared in package.json but absent from package-lock.json`)
        repairable = false
      }
    }
  }

  return { problems, repairable }
}

function readJson(filePath) {
  return JSON.parse(readFileSync(filePath, 'utf8'))
}

export function checkDependencyInstall(root = process.cwd()) {
  const nodeModulesPath = path.join(root, 'node_modules')
  const installedLockPath = path.join(nodeModulesPath, '.package-lock.json')
  return inspectDependencyInstall({
    manifest: readJson(path.join(root, 'package.json')),
    lock: readJson(path.join(root, 'package-lock.json')),
    installedLock: existsSync(installedLockPath) ? readJson(installedLockPath) : null,
    nodeModulesPath,
  })
}

export function runNpmCi(root, env = process.env) {
  const npmCli = env.npm_execpath
  const command = npmCli ? process.execPath : process.platform === 'win32' ? 'npm.cmd' : 'npm'
  const args = npmCli ? [npmCli, 'ci'] : ['ci']
  return {
    command,
    args,
    cwd: root,
    env,
    stdio: 'inherit',
    shell: !npmCli && process.platform === 'win32',
  }
}

export function ensureDependencyInstall(root = process.cwd(), { env = process.env, spawn = spawnSync, log = console } = {}) {
  let status = checkDependencyInstall(root)
  if (status.problems.length === 0) return

  if (!status.repairable) {
    throw new Error(`Frontend dependency files disagree: ${status.problems.join('; ')}. Run npm install and commit the updated package-lock.json.`)
  }

  log.warn(`Frontend dependencies do not match package-lock.json:\n- ${status.problems.join('\n- ')}\nRunning npm ci before starting Vite.`)
  const install = runNpmCi(root, env)
  const result = spawn(install.command, install.args, install)
  if (result.error || result.status !== 0) {
    throw new Error(`npm ci could not repair frontend dependencies${result.error ? `: ${result.error.message}` : ` (exit ${result.status})`}. Stop any other Vite server using this checkout, then run npm ci and npm run dev again.`)
  }

  status = checkDependencyInstall(root)
  if (status.problems.length > 0) {
    throw new Error(`Frontend dependencies still do not match package-lock.json after npm ci:\n- ${status.problems.join('\n- ')}`)
  }
  log.info('Frontend dependencies now match package-lock.json.')
}
