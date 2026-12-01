import type { ByteApi } from '../api/useByte'
import { AsciiDog } from '../ascii/AsciiDog'
import { dogModeFor } from '../ascii/mode'
import { Meter, PixelIcon } from '../components/win98'
import { useNow } from '../components/Tick'
import { MOOD_LABEL, actionLabel, timeAgo } from '../format'

export function Home({ byte }: { byte: ByteApi }) {
  const { status, events, connection } = byte
  const now = useNow()
  const here = status?.people.filter((p) => p.present) ?? []

  return (
    <>
      <fieldset className="group">
        <legend>Live view</legend>
        <div className="screen">
          <AsciiDog mode={dogModeFor(status)} />
        </div>
        <div className="screen-caption">
          <span>
            {status ? (
              <>
                Byte is feeling <b>{MOOD_LABEL[status.mood].toLowerCase()}</b>
                {status.current_action && <> and doing: {actionLabel(status.current_action).toLowerCase()}</>}.
              </>
            ) : connection === 'offline' ? (
              'Byte could not be found on this network. Retrying…'
            ) : (
              'Looking for Byte…'
            )}
          </span>
        </div>
      </fieldset>

      {status?.thought && (
        <p className="tooltip">
          <b>Byte thinks:</b> “{status.thought}”
        </p>
      )}

      {status && (
        <>
          <fieldset className="group">
            <legend>Care</legend>
            <Meter label="Food" value={status.stats.fullness} />
            <Meter label="Energy" value={status.stats.energy} />
            <Meter label="Joy" value={status.stats.happiness} />
            <Meter label="Battery" value={status.battery.percent} suffix="%" />
          </fieldset>

          <fieldset className="group">
            <legend>Who’s here ({here.length})</legend>
            {here.length === 0 ? (
              <p className="muted">Byte doesn’t see anyone right now.</p>
            ) : (
              <ul className="listbox" style={{ maxHeight: 'none' }}>
                {here.map((p) => (
                  <li key={p.id} style={{ justifyContent: 'flex-start', alignItems: 'center' }}>
                    <PixelIcon name="person" />
                    {p.name}
                  </li>
                ))}
              </ul>
            )}
          </fieldset>

          <fieldset className="group">
            <legend>Activity</legend>
            {events.length === 0 ? (
              <p className="muted">Nothing yet.</p>
            ) : (
              <ul className="listbox">
                {events.map((e, i) => (
                  <li key={`${e.at}-${i}`}>
                    <span>{e.message}</span>
                    <span className="when">{timeAgo(e.at, now)}</span>
                  </li>
                ))}
              </ul>
            )}
          </fieldset>
        </>
      )}
    </>
  )
}
