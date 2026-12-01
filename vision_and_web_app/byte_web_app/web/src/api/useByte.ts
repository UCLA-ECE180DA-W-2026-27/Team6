import { useCallback, useEffect, useRef, useState } from 'react'
import { api, wsUrl } from './client'
import type {
  ActivityEvent,
  ByteStatus,
  CommandInfo,
  CommandRequest,
  CommandResult,
  ServerMessage,
} from './types'

export type Connection = 'connecting' | 'online' | 'offline'

const MAX_EVENTS = 30
const MAX_COMMANDS = 10

/** Live connection to Byte: status, activity feed, and command results. */
export function useByte() {
  const [status, setStatus] = useState<ByteStatus | null>(null)
  const [events, setEvents] = useState<ActivityEvent[]>([])
  const [commands, setCommands] = useState<CommandInfo[]>([])
  const [results, setResults] = useState<CommandResult[]>([])
  const [connection, setConnection] = useState<Connection>('connecting')
  const retry = useRef(0)

  const upsertResult = useCallback((result: CommandResult) => {
    setResults((prev) => {
      const rest = prev.filter((r) => r.id !== result.id)
      // Results can arrive out of order (HTTP reply vs WebSocket); keep the newest.
      const existing = prev.find((r) => r.id === result.id)
      if (existing && Date.parse(existing.updated_at) > Date.parse(result.updated_at)) return prev
      return [result, ...rest].slice(0, MAX_COMMANDS)
    })
  }, [])

  useEffect(() => {
    let socket: WebSocket | null = null
    let timer: number | undefined
    let closed = false

    const connect = () => {
      setConnection('connecting')
      socket = new WebSocket(wsUrl())

      socket.onopen = () => {
        retry.current = 0
        setConnection('online')
        setEvents([]) // the server replays recent events on connect
        api.commands().then(setCommands).catch(() => {})
      }

      socket.onmessage = (e) => {
        const msg = JSON.parse(e.data) as ServerMessage
        if (msg.type === 'status') setStatus(msg.data)
        else if (msg.type === 'event') setEvents((prev) => [msg.data, ...prev].slice(0, MAX_EVENTS))
        else if (msg.type === 'command') upsertResult(msg.data)
      }

      socket.onclose = () => {
        if (closed) return
        setConnection('offline')
        // Back off: 1s, 2s, 4s ... up to 10s.
        const delay = Math.min(10_000, 1000 * 2 ** retry.current++)
        timer = window.setTimeout(connect, delay)
      }
    }

    connect()
    return () => {
      closed = true
      window.clearTimeout(timer)
      socket?.close()
    }
  }, [upsertResult])

  const sendCommand = useCallback(
    async (req: CommandRequest) => {
      const result = await api.sendCommand(req)
      upsertResult(result)
      return result
    },
    [upsertResult],
  )

  const renamePerson = useCallback(async (id: string, name: string) => {
    setStatus(await api.renamePerson(id, name))
  }, [])

  return { status, events, commands, results, connection, sendCommand, renamePerson }
}

export type ByteApi = ReturnType<typeof useByte>
