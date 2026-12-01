import type { CommandStatus, Expression, Mood, RelationshipLabel, RobotState } from './api/types'

export const MOOD_LABEL: Record<Mood, string> = {
  happy: 'Happy',
  excited: 'Excited',
  neutral: 'Calm',
  sad: 'Sad',
  angry: 'Upset',
  sleepy: 'Sleepy',
}

export const STATE_LABEL: Record<RobotState, string> = {
  SENSING: 'Watching',
  DECISION: 'Thinking',
  ACTION: 'Busy',
  ERROR: 'Error',
}

export const RELATIONSHIP_LABEL: Record<RelationshipLabel, string> = {
  wary: 'Wary',
  neutral: 'Neutral',
  friend: 'Friend',
  best_friend: 'Best friend',
}

export const EXPRESSION_LABEL: Record<Expression, string> = {
  happy: 'Smiling',
  neutral: 'Neutral',
  sad: 'Sad',
  angry: 'Angry',
  surprised: 'Surprised',
  unknown: '—',
}

export const COMMAND_STATUS_LABEL: Record<CommandStatus, string> = {
  queued: 'Sent',
  running: 'Doing it',
  done: 'Done',
  failed: 'Stopped',
  rejected: 'Not done',
}

export function actionLabel(id: string): string {
  const s = id.replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export function timeAgo(iso: string | null, now = Date.now()): string {
  if (!iso) return 'never'
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000))
  if (s < 10) return 'just now'
  if (s < 60) return `${s}s ago`
  const m = Math.round(s / 60)
  if (m < 60) return `${m}m ago`
  const h = Math.round(m / 60)
  if (h < 24) return `${h}h ago`
  return `${Math.round(h / 24)}d ago`
}
