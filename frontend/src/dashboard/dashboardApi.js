export async function fetchManagerDashboard() {
  const response = await fetch('/api/manager-dashboard/', { headers: { Accept: 'application/json' } })
  const body = await response.json()
  if (!response.ok) throw new Error(body.message || `Dashboard request failed (${response.status})`)
  return body
}
