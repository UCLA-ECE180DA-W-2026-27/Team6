import type { ByteStatus, CommandInfo, CommandRequest, CommandResult } from './types'

/**
 * Where the Byte server lives.
 *
 * Normally the app is served by the Byte server itself, so the base is ''
 * (same origin). To point a separately hosted copy at a robot, open the app
 * with ?server=http://<pi-address>:8000 once; it's remembered after that.
 * ?server= with no value resets it.
 */
function resolveServer(): string {
  const params = new URLSearchParams(window.location.search)
  if (params.has('server')) {
    const value = (params.get('server') ?? '').replace(/\/+$/, '')
    if (value) localStorage.setItem('byte.server', value)
    else localStorage.removeItem('byte.server')
  }
  return localStorage.getItem('byte.server') ?? ''
}

export const SERVER = resolveServer()

export function wsUrl(): string {
  const base = SERVER || window.location.origin
  return base.replace(/^http/, 'ws') + '/ws'
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(SERVER + path, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...init?.headers },
  })
  if (!res.ok) {
    let detail = res.statusText
    try {
      detail = (await res.json()).detail ?? detail
    } catch {
      // not JSON
    }
    throw new Error(typeof detail === 'string' ? detail : `Request failed (${res.status})`)
  }
  return res.json() as Promise<T>
}

export const api = {
  commands: () => request<CommandInfo[]>('/api/commands'),
  sendCommand: (body: CommandRequest) =>
    request<CommandResult>('/api/commands', { method: 'POST', body: JSON.stringify(body) }),
  renamePerson: (id: string, name: string) =>
    request<ByteStatus>(`/api/people/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ name }),
    }),
}
