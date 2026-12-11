export function floorOptions(locations) {
  return [...new Set(locations.map((location) => location.floor))]
    .sort((a, b) => a - b)
    .map((floor) => ({ value: floor, label: `Floor ${floor}` }))
}

export function floorView(run, floor) {
  const locationsById = new Map(run.locations.map((location) => [location.id, location]))
  const visibleLocations = run.locations.filter((location) => location.floor === floor)
  const visibleConnections = run.connections.filter((edge) => {
    const from = locationsById.get(edge.origin)
    const to = locationsById.get(edge.destination)
    return from && to && from.floor === floor && to.floor === floor && edge.origin < edge.destination
  })
  return { visibleLocations, visibleConnections }
}
