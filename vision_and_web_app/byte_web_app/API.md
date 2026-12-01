# Byte API

The contract between Byte's web app and the robot. The Python models in
[server/byte_server/models.py](server/byte_server/models.py) define it, and
[web/src/api/types.ts](web/src/api/types.ts) mirrors them. Change both together.

When the server is running, interactive docs are at `http://<host>:8000/docs`.

## REST

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/health` | | `{"status": "ok"}` |
| GET | `/api/status` | | `ByteStatus` |
| GET | `/api/commands` | | `CommandInfo[]` |
| POST | `/api/commands` | `{"command": "spin", "target_person_id": null}` | `CommandResult` |
| GET | `/api/events` | | `ActivityEvent[]` (newest first) |
| PATCH | `/api/people/{id}` | `{"name": "Riley"}` | `ByteStatus` (404 if unknown) |

A command Byte won't do ("Byte is busy", unknown command, target not present)
still returns **200** with `status: "rejected"` and a human-readable `message`.
HTTP errors mean the request itself was malformed or the server is unreachable.

Commands from the app always run if Byte is able to. There are no relationship
locks, and they skip the LLM DECISION step, as the proposal describes.

## WebSocket: `/ws`

The server pushes JSON messages. The client never needs to send anything.

```jsonc
{ "type": "status",  "data": ByteStatus }      // on connect, then on every change (≈1/s)
{ "type": "command", "data": CommandResult }   // each status change of a command
{ "type": "event",   "data": ActivityEvent }   // on connect: recent history, oldest first
```

## Shapes

```jsonc
ByteStatus {
  state: "SENSING" | "DECISION" | "ACTION" | "ERROR",
  mood: "happy" | "excited" | "neutral" | "sad" | "angry" | "sleepy",
  current_action: string | null,        // command id while in ACTION
  thought: string | null,               // latest "Byte thinks" line
  stats: { fullness, energy, happiness },   // 0-100, higher is better
  battery: { percent, charging },
  people: Person[],                     // present first, then by relationship
  updated_at: ISO-8601
}

Person {
  id, name,
  relationship: 0-100,
  label: "wary" (<40) | "neutral" (<55) | "friend" (<85) | "best_friend",
  expression: "happy" | "neutral" | "sad" | "angry" | "surprised" | "unknown",
  present: bool,
  last_seen: ISO-8601 | null
}

CommandInfo   { id, label, description, available, needs_target }
CommandResult { id, command, target_person_id, status, message, created_at, updated_at }
  status: "queued" → "running" → "done" | "failed"  (or "rejected" immediately)
ActivityEvent { kind, message, at }
  kind: "person_seen" | "person_left" | "command" | "mood" | "thought" | "system"
```

Command ids: `spin`, `sit`, `lie_down`, `bark`, `wag_tail`, `follow_hand`,
`come_here` (needs a target), `fetch` (unavailable until ball tracking works), `stop`.
