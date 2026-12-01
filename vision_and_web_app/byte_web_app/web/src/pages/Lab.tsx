import { AsciiDog } from '../ascii/AsciiDog'
import type { DogMode } from '../ascii/dog'

const MODES: DogMode[] = ['stand', 'trot', 'play', 'run', 'walk', 'growl', 'sit', 'lie', 'sleep', 'spin', 'bark', 'wag']

/** Every animation at once. Open from the Start menu, or the app at #lab. */
export function Lab() {
  return (
    <div className="lab">
      {MODES.map((m) => (
        <fieldset key={m} className="group">
          <legend>{m}</legend>
          <div className="screen">
            <AsciiDog mode={m} fps={20} />
          </div>
        </fieldset>
      ))}
    </div>
  )
}
