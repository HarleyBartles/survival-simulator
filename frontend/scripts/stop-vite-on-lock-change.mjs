import path from 'node:path'

export function stopViteOnDependencyChange(frontendRoot) {
  const dependencyFiles = new Set([
    path.resolve(frontendRoot, 'package.json'),
    path.resolve(frontendRoot, 'package-lock.json'),
  ])

  return {
    name: 'stop-vite-on-dependency-lock-change',
    configureServer(server) {
      server.watcher.add([...dependencyFiles])
      let stopping = false

      server.watcher.on('all', (_event, changedPath) => {
        if (stopping || !dependencyFiles.has(path.resolve(changedPath))) return
        stopping = true
        console.error('Frontend dependency files changed while Vite was running. Vite is stopping. Restart with npm run dev to verify or repair node_modules first.')
        void Promise.resolve(server.close()).catch((error) => {
          console.error(`Vite could not stop cleanly: ${error.message}`)
        })
      })
    },
  }
}
