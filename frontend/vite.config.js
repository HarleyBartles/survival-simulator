import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { stopViteOnDependencyChange } from './scripts/stop-vite-on-lock-change.mjs'

const frontendRoot = path.dirname(fileURLToPath(import.meta.url))

export default defineConfig(({ mode }) => {
  const repoEnv = loadEnv(mode, path.resolve(process.cwd(), '..'), '')
  const env = { ...repoEnv, ...process.env }
  const apiTarget = env.VITE_API_TARGET || `http://127.0.0.1:${env.DJANGO_PORT || 8011}`
  return {
    plugins: [react(), stopViteOnDependencyChange(frontendRoot)],
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/testSetup.ts'],
      restoreMocks: true,
      clearMocks: true,
    },
    server: {
      host: '127.0.0.1',
      port: Number(env.VITE_PORT || 5175),
      strictPort: true,
      proxy: { '/api': apiTarget },
    },
  }
})
