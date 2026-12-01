// Mirrors server/byte_server/models.py. Keep the two in sync.

export type RobotState = 'SENSING' | 'DECISION' | 'ACTION' | 'ERROR'

export type Mood = 'happy' | 'excited' | 'neutral' | 'sad' | 'angry' | 'sleepy'

export type Expression = 'happy' | 'neutral' | 'sad' | 'angry' | 'surprised' | 'unknown'

export type RelationshipLabel = 'wary' | 'neutral' | 'friend' | 'best_friend'

/** Care stats, 0-100, higher is better. */
export interface Stats {
  fullness: number
  energy: number
  happiness: number
}

export interface Battery {
  percent: number
  charging: boolean
}

export interface Person {
  id: string
  name: string
  relationship: number
  label: RelationshipLabel
  expression: Expression
  present: boolean
  last_seen: string | null
}

export interface ByteStatus {
  state: RobotState
  mood: Mood
  current_action: string | null
  thought: string | null
  stats: Stats
  battery: Battery
  people: Person[]
  updated_at: string
}

export interface CommandInfo {
  id: string
  label: string
  description: string
  available: boolean
  needs_target: boolean
}

export interface CommandRequest {
  command: string
  target_person_id?: string | null
}

export type CommandStatus = 'queued' | 'running' | 'done' | 'failed' | 'rejected'

export interface CommandResult {
  id: string
  command: string
  target_person_id: string | null
  status: CommandStatus
  message: string | null
  created_at: string
  updated_at: string
}

export interface ActivityEvent {
  kind: 'person_seen' | 'person_left' | 'command' | 'mood' | 'thought' | 'system'
  message: string
  at: string
}

export type ServerMessage =
  | { type: 'status'; data: ByteStatus }
  | { type: 'command'; data: CommandResult }
  | { type: 'event'; data: ActivityEvent }
