export interface MapLocation {
  id: string
  floor: number
}

export interface MapConnection {
  origin: string
  destination: string
}

export interface FloorRun {
  locations: MapLocation[]
  connections: MapConnection[]
}

export function floorOptions<T extends MapLocation>(locations: T[]): Array<{ value: number; label: string }> {
  return [...new Set(locations.map((location) => location.floor))]
    .sort((a, b) => a - b)
    .map((floor) => ({ value: floor, label: `Floor ${floor}` }))
}

export function floorView<TLocation extends MapLocation, TConnection extends MapConnection>(
  run: { locations: TLocation[]; connections: TConnection[] }, floor: number,
) {
  const locationsById = new Map(run.locations.map((location) => [location.id, location]))
  const visibleLocations = run.locations.filter((location) => location.floor === floor)
  const visibleConnections = run.connections.filter((edge) => {
    const from = locationsById.get(edge.origin)
    const to = locationsById.get(edge.destination)
    return from && to && from.floor === floor && to.floor === floor && edge.origin < edge.destination
  })
  return { visibleLocations, visibleConnections }
}
