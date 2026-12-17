import type { ReactNode } from 'react'

interface SimulationPageProps {
  children: ReactNode
}

export default function SimulationPage({ children }: SimulationPageProps) {
  return <section aria-label="Simulation">{children}</section>
}
