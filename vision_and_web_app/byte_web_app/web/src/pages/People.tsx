import { useState } from 'react'
import type { ByteApi } from '../api/useByte'
import { Dialog, PixelIcon, Progress } from '../components/win98'
import { useNow } from '../components/Tick'
import { EXPRESSION_LABEL, RELATIONSHIP_LABEL, timeAgo } from '../format'

export function People({ byte }: { byte: ByteApi }) {
  const now = useNow()
  const people = byte.status?.people ?? []
  const [selected, setSelected] = useState<string | null>(null)
  const [renaming, setRenaming] = useState(false)
  const [name, setName] = useState('')
  const [error, setError] = useState<string | null>(null)

  const person = people.find((p) => p.id === selected) ?? null

  const save = async () => {
    if (!person) return
    const trimmed = name.trim()
    if (!trimmed) return
    try {
      await byte.renamePerson(person.id, trimmed)
      setRenaming(false)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not rename')
    }
  }

  if (people.length === 0) {
    return <p className="center muted">Byte hasn’t met anyone yet.</p>
  }

  return (
    <>
      <div className="details">
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Bond</th>
              <th>Feels</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {people.map((p) => (
              <tr
                key={p.id}
                className={p.id === selected ? 'row selected' : 'row'}
                onClick={() => setSelected(p.id)}
                onDoubleClick={() => {
                  setSelected(p.id)
                  setName(p.name)
                  setRenaming(true)
                }}
              >
                <td>
                  <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <PixelIcon name="person" />
                    {p.name}
                  </span>
                </td>
                <td className="bond">
                  <Progress value={p.relationship} label={`Bond with ${p.name}`} />
                </td>
                <td className={p.label === 'wary' && p.id !== selected ? 'error' : undefined}>
                  {RELATIONSHIP_LABEL[p.label]}
                </td>
                <td>
                  {p.present ? `Here, ${EXPRESSION_LABEL[p.expression].toLowerCase()}` : p.last_seen ? `Seen ${timeAgo(p.last_seen, now)}` : 'Not seen yet'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="button-row">
        <button
          className="btn"
          disabled={!person}
          onClick={() => {
            if (!person) return
            setName(person.name)
            setRenaming(true)
          }}
        >
          Rename…
        </button>
        <span className="muted" style={{ alignSelf: 'center' }}>
          {person
            ? `${person.name}: bond ${Math.round(person.relationship)} of 100`
            : `${people.length} people. Select one to rename.`}
        </span>
      </div>

      {renaming && person && (
        <Dialog title="Rename" icon="person" onClose={() => setRenaming(false)}>
          <form
            className="dialog-content"
            onSubmit={(e) => {
              e.preventDefault()
              save()
            }}
          >
            <label htmlFor="rename">New name for “{person.name}”:</label>
            <input
              id="rename"
              className="field"
              autoFocus
              value={name}
              maxLength={40}
              onChange={(e) => setName(e.target.value)}
            />
            {error && <p className="error">{error}</p>}
            <div className="button-row right">
              <button className="btn btn-default" type="submit" disabled={!name.trim()}>
                OK
              </button>
              <button className="btn" type="button" onClick={() => setRenaming(false)}>
                Cancel
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </>
  )
}
