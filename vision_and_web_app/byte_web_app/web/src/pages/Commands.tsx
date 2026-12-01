import { useState } from 'react'
import type { CommandInfo } from '../api/types'
import type { ByteApi } from '../api/useByte'
import { Dialog } from '../components/win98'
import { COMMAND_STATUS_LABEL, actionLabel } from '../format'

export function Commands({ byte }: { byte: ByteApi }) {
  const { status, commands, results, sendCommand, connection } = byte
  const [picking, setPicking] = useState<CommandInfo | null>(null)
  const [choice, setChoice] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const offline = connection !== 'online'
  const busy = status?.state === 'ACTION'
  const here = status?.people.filter((p) => p.present) ?? []
  const names = new Map(status?.people.map((p) => [p.id, p.name]))

  const send = async (command: string, target?: string) => {
    setError(null)
    setPicking(null)
    try {
      await sendCommand({ command, target_person_id: target ?? null })
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not reach Byte')
    }
  }

  const tricks = commands.filter((c) => c.id !== 'stop')

  return (
    <>
      <div className="stop-row">
        <button className="btn btn-default" disabled={offline} onClick={() => send('stop')}>
          Stop
        </button>
        <span>
          {busy && status?.current_action ? (
            <>
              Byte is doing: <b>{actionLabel(status.current_action).toLowerCase()}</b>
            </>
          ) : (
            <span className="muted">Byte is ready for a command.</span>
          )}
        </span>
      </div>

      {error && <p className="tooltip error">{error}</p>}

      <fieldset className="group">
        <legend>Tricks</legend>
        <div className="command-grid">
          {tricks.map((c) => (
            <button
              key={c.id}
              className="btn"
              disabled={offline || !c.available || busy}
              title={c.available ? c.description : `${c.label} is coming soon`}
              onClick={() => {
                if (c.needs_target) {
                  setChoice(here[0]?.id ?? null)
                  setPicking(c)
                } else send(c.id)
              }}
            >
              {c.needs_target ? `${c.label}…` : c.label}
            </button>
          ))}
        </div>
      </fieldset>

      <fieldset className="group">
        <legend>Recent commands</legend>
        {results.length === 0 ? (
          <p className="muted">None yet. Try “Spin”.</p>
        ) : (
          <ul className="listbox">
            {results.map((r) => (
              <li key={r.id}>
                <span>
                  {actionLabel(r.command)}
                  {r.target_person_id && ` → ${names.get(r.target_person_id) ?? r.target_person_id}`}
                  {r.message && <span className="muted"> ({r.message})</span>}
                </span>
                <span className={r.status === 'rejected' || r.status === 'failed' ? 'error' : 'when'}>
                  {COMMAND_STATUS_LABEL[r.status]}
                </span>
              </li>
            ))}
          </ul>
        )}
      </fieldset>

      {picking && (
        <Dialog title={picking.label} icon="person" onClose={() => setPicking(null)}>
          <p>Who should Byte go to?</p>
          {here.length === 0 ? (
            <p className="muted">Byte doesn’t see anyone right now.</p>
          ) : (
            here.map((p) => (
              <label key={p.id} className="radio">
                <input
                  type="radio"
                  name="target"
                  checked={choice === p.id}
                  onChange={() => setChoice(p.id)}
                />
                {p.name}
              </label>
            ))
          )}
          <div className="button-row right">
            <button
              className="btn btn-default"
              disabled={!choice}
              onClick={() => choice && send(picking.id, choice)}
            >
              OK
            </button>
            <button className="btn" onClick={() => setPicking(null)}>
              Cancel
            </button>
          </div>
        </Dialog>
      )}
    </>
  )
}
