import { useEffect, useMemo, useRef, useState } from 'react'
import { floorView } from '../../floorUtils'
import type { MapGeometry, MarkerGrid, Person, SimulationLocation, SimulationRun } from '../../app/simulationTypes'

interface HotelMapProps {
  run: SimulationRun
  floor: number
  onSelectPerson: (id: number | string) => void
  selectedId: number | string | null
}

function hasDimensionedMap(location: SimulationLocation): location is SimulationLocation & { map_geometry: MapGeometry; marker_grid: MarkerGrid } {
  const { map_geometry: geometry, marker_grid: grid } = location
  return Boolean(geometry && grid && Array.isArray(grid.slots)
    && [geometry.x, geometry.y, geometry.width, geometry.height].every(Number.isFinite))
}

export default function HotelMap({ run, floor, onSelectPerson, selectedId }: HotelMapProps) {
  const mapScrollRef = useRef(null)
  const [containerWidth, setContainerWidth] = useState(800)
  const [zoom, setZoom] = useState<number | null>(null)
  const locations = useMemo(() => new Map(run.locations.map((item) => [item.id, item])), [run.locations])
  const { visibleLocations, visibleConnections: visibleEdges } = floorView(run, floor)
  const mapLocations = visibleLocations.filter(hasDimensionedMap)
  const mapReady = mapLocations.length > 0 && mapLocations.length === visibleLocations.length
  const membersByLocation = useMemo(() => {
    const groups = new Map()
    for (const person of run.people) {
      const list = groups.get(person.location_id) || []
      list.push(person)
      groups.set(person.location_id, list)
    }
    return groups
  }, [run.people])
  useEffect(() => {
    if (!mapReady) return undefined
    const element = mapScrollRef.current
    if (!element) return undefined
    const observer = new ResizeObserver(([entry]) => setContainerWidth(entry.contentRect.width))
    observer.observe(element)
    return () => observer.disconnect()
  }, [mapReady])
  if (!mapReady) {
    return <div className="map-unavailable" role="status">
      This run predates the dimensioned floor plan. Create a new run to view its hotel layout.
    </div>
  }
  const bounds = mapLocations.map(({ map_geometry: box }) => box)
  const minX = Math.min(...bounds.map((box) => box.x))
  const minY = Math.min(...bounds.map((box) => box.y))
  const maxX = Math.max(...bounds.map((box) => box.x + box.width))
  const maxY = Math.max(...bounds.map((box) => box.y + box.height))
  const padding = 40
  const viewWidth = maxX - minX + padding * 2
  const viewHeight = maxY - minY + padding * 2
  const fitScale = Math.min(1, containerWidth / viewWidth)
  const scale = zoom ?? fitScale
  const selectedPerson = run.people.find((person) => person.id === selectedId)
  const routeSegments: Array<{ from: SimulationRun['locations'][number]; to: SimulationRun['locations'][number]; door: SimulationRun['connections'][number]['door']; current: boolean }> = []
  const stairTransitions: Array<{ location: SimulationRun['locations'][number]; label: string }> = []
  const selectedActivity = selectedPerson?.activity
  if (selectedPerson && selectedActivity?.stage === 'travel' && Array.isArray(selectedActivity.route)) {
    let fromId = selectedPerson.location_id
    selectedActivity.route.slice(selectedActivity.route_index).forEach((segment, index) => {
      const from = locations.get(fromId)
      const to = locations.get(segment.to)
      if (!from || !to) return
      if (from.floor === floor && to.floor === floor) {
        const connection = run.connections.find((edge) => edge.origin === fromId && edge.destination === to.id)
        if (connection) routeSegments.push({ from, to, door: connection.door, current: index === 0 })
      } else if (from.floor !== to.floor) {
        if (from.floor === floor) stairTransitions.push({ location: from, label: `↑ Floor ${to.floor}` })
        if (to.floor === floor) stairTransitions.push({ location: to, label: `↓ from Floor ${from.floor}` })
      }
      fromId = segment.to
    })
  }
  return (
    <>
      <div className="map-tools" aria-label="Floor plan zoom controls">
        <button type="button" onClick={() => setZoom(null)} aria-label="Fit floor plan to container">Fit</button>
        <button type="button" onClick={() => setZoom(Math.max(fitScale, scale / 1.25))} aria-label="Zoom out">−</button>
        <output aria-live="polite">{Math.round(scale * 100)}%</output>
        <button type="button" onClick={() => setZoom(Math.min(2.5, scale * 1.25))} aria-label="Zoom in">+</button>
        <button type="button" onClick={() => setZoom(1)} aria-label="Show floor plan at full scale">100%</button>
      </div>
      <div className="map-scroll" ref={mapScrollRef}>
      <svg className="hotel-map" width={viewWidth * scale} height={viewHeight * scale}
        viewBox={`${minX - padding} ${minY - padding} ${viewWidth} ${viewHeight}`}
        role="img" aria-label={`Top-down hotel floor ${floor}`}>
        <defs>
          <pattern id="grid" width="48" height="48" patternUnits="userSpaceOnUse">
            <circle cx="1" cy="1" r="1" fill="#d8e0e5" opacity=".55" />
          </pattern>
        </defs>
        <rect x={minX - padding} y={minY - padding} width={viewWidth} height={viewHeight} fill="url(#grid)" />
        {mapLocations.map((location) => {
          const box = location.map_geometry
          const occupants = membersByLocation.get(location.id) || []
          const grid = location.marker_grid
          return <g key={location.id}>
            <rect x={box.x} y={box.y} width={box.width} height={box.height}
              className={`space-footprint ${(location.activities || []).length ? 'service-space' : ''} ${location.id.includes('corridor') ? 'corridor-space' : ''}`} />
            <text x={box.x + 12} y={box.y + 20} className="space-label">
              {location.id.startsWith('stairs-') ? 'Stairs' : location.name}
            </text>
            <text x={box.x + box.width - 12} y={box.y + 20} textAnchor="end"
              className={`occupancy-label ${occupants.length > location.occupant_capacity ? 'over-capacity' : ''}`}>
              {occupants.length}/{location.occupant_capacity}
            </text>
            {grid.overflow_count > 0 && <text x={box.x + box.width - 12} y={box.y + 32} textAnchor="end"
              className="occupancy-label over-capacity">{grid.overflow_count} markers exceed footprint</text>}
            {(location.activities || []).length > 0 && <text x={box.x + 12} y={box.y + box.height - 12}
              className="activity-label">{(location.activities || []).join(' · ')}</text>}
          </g>
        })}
        {visibleEdges.map((edge) => {
          const door = edge.door
          const from = locations.get(edge.origin)
          if (!from?.map_geometry) return null
          const fromGeometry = from.map_geometry
          const inwardX = fromGeometry.x + fromGeometry.width / 2 > door.x ? -1 : 1
          const inwardY = fromGeometry.y + fromGeometry.height / 2 > door.y ? -1 : 1
          return <g key={`door-${edge.origin}-${edge.destination}`}>
            <line x1={door.x - (door.axis === 'horizontal' ? 10 : 0)}
              y1={door.y - (door.axis === 'vertical' ? 10 : 0)}
              x2={door.x + (door.axis === 'horizontal' ? 10 : 0)}
              y2={door.y + (door.axis === 'vertical' ? 10 : 0)} className="door-gap" />
            <line x1={door.x} y1={door.y}
              x2={door.x + (door.axis === 'vertical' ? inwardX * 18 : 0)}
              y2={door.y + (door.axis === 'horizontal' ? inwardY * 18 : 0)} className="door-leaf" />
          </g>
        })}
        {routeSegments.map(({ from, to, door, current }, index) => {
          const fromGeometry = from.map_geometry!
          const toGeometry = to.map_geometry!
          return <path key={`planned-route-${index}`}
            d={`M ${fromGeometry.x + fromGeometry.width / 2} ${fromGeometry.y + fromGeometry.height / 2} L ${door.x} ${door.y} L ${toGeometry.x + toGeometry.width / 2} ${toGeometry.y + toGeometry.height / 2}`}
            className={`planned-route${current ? ' current-leg' : ''}`} />
        })}
        {stairTransitions.map(({ location, label }, index) => {
          const box = location.map_geometry!
          return <text key={`planned-stair-${index}`} x={box.x + box.width / 2}
            y={box.y + box.height + 16} textAnchor="middle" className="planned-stair-label">{label}</text>
        })}
        {mapLocations.map((location) => {
          const grid = location.marker_grid
          const occupants = membersByLocation.get(location.id) || []
          return occupants.slice(0, grid.display_count).map((person: Person, index: number) => {
            const slot = grid.slots[index]
            if (!slot) return null
            const { x: cx, y: cy } = slot
            return <g key={person.id} className="person-marker" role="button" tabIndex={0}
              aria-label={`${person.name}, ${person.role === 'staff' ? person.staff_profile?.title || 'Staff' : 'Guest'}, ${person.activity?.stage || person.intention_label || 'available'}`}
              onClick={() => onSelectPerson(person.id)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') onSelectPerson(person.id)
                if (event.key === ' ' || event.code === 'Space') event.preventDefault()
              }}
              onKeyUp={(event) => {
                if (event.key === ' ' || event.code === 'Space') onSelectPerson(person.id)
              }}>
              <title>{person.name} · {person.role === 'staff' ? person.staff_profile?.title : 'Guest'} · At {person.location_name}
                {person.activity?.stage === 'travel' ? ` · Going to ${person.activity.target}` : ''}
                {person.intention_label ? ` · ${person.intention_label}` : ' · No current intention'}</title>
              <circle cx={cx} cy={cy} r={selectedId === person.id ? grid.selected_marker_radius : grid.marker_radius}
                className={`marker-ring ${person.role} ${person.activity?.stage === 'travel' ? 'moving' : person.activity ? 'working' : 'idle'}`} />
              <circle cx={cx} cy={cy} r={grid.marker_radius * 0.6875} className={`marker-core ${person.role}`} />
            </g>
          })
        })}
        <text x={minX} y={minY - 16} className="floor-caption">FLOOR {floor} · DIMENSIONED SPACE · DOORS SHOWN AT WALL OPENINGS</text>
      </svg>
      </div>
    </>
  )
}
