import { fileURLToPath } from 'node:url'
import path from 'node:path'
import { ensureDependencyInstall } from './dependency-integrity.mjs'

const frontendRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')

try {
  ensureDependencyInstall(frontendRoot)
} catch (error) {
  console.error(`Cannot start Vite: ${error.message}`)
  process.exitCode = 1
}
