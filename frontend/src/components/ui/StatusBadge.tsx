export type StatusTone = 'susceptible' | 'intermediate' | 'resistant' | 'info' | 'neutral'

interface StatusBadgeProps {
  tone: StatusTone
  label: string
}

export default function StatusBadge({ tone, label }: StatusBadgeProps) {
  return <span className={`status-badge status-badge-${tone}`}>{label}</span>
}
