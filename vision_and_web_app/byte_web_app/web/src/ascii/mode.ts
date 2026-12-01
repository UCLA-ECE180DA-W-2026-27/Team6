import type { ByteStatus } from '../api/types'
import type { DogMode } from './dog'

const ACTION_MODE: Record<string, DogMode> = {
  spin: 'spin',
  sit: 'sit',
  lie_down: 'lie',
  bark: 'bark',
  wag_tail: 'wag',
  follow_hand: 'trot',
  come_here: 'run',
  fetch: 'run',
}

/** What the ASCII dog should be doing, given Byte's live status. */
export function dogModeFor(status: ByteStatus | null): DogMode {
  if (!status) return 'sleep'
  if (status.state === 'ERROR') return 'lie'
  if (status.current_action && ACTION_MODE[status.current_action]) {
    return ACTION_MODE[status.current_action]
  }
  switch (status.mood) {
    case 'excited':
      return 'play'
    case 'happy':
      return 'trot'
    case 'neutral':
      return 'stand'
    case 'sad':
      return 'walk'
    case 'angry':
      return 'growl'
    case 'sleepy':
      return 'sleep'
  }
}
