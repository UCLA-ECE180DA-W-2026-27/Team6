/**
 * Procedural ASCII dog.
 *
 * The dog is a 2D skeleton (body, head, legs, tail) built from rounded
 * shapes (signed distance fields). Every frame the skeleton is posed from a
 * gait cycle, then each character cell is sampled: anti-aliased coverage
 * times a fake 3D light gives a brightness, which picks a character from a
 * density ramp. Far-side legs, the ear, nose and collar get their own tones
 * so the dog reads clearly at small sizes.
 *
 * Pure TypeScript with no DOM, so it can be tested or rendered from Node.
 */

export type DogMode =
  | 'play' // happy trot, big wag
  | 'run' // brisk run
  | 'trot' // easy walk
  | 'walk' // slow, head low (sad)
  | 'stand'
  | 'growl' // stand, head low, tail down
  | 'sit'
  | 'lie'
  | 'sleep' // lie, head on paws, eyes shut, z's
  | 'spin'
  | 'bark'
  | 'wag'

// ---------------------------------------------------------------- poses --

interface Pose {
  gait: number // stride amplitude 0..1
  freq: number // stride cycles per second
  speed: number // ground speed, world units per second
  rear: number // 0 stand .. 1 sit
  lie: number // 0 stand .. 1 lying
  head: number // head/neck tilt, radians (+ up)
  tail: number // tail angle above horizontal, radians
  curl: number // how much each tail segment bends (+ up/over, - down/under)
  wag: number // wag amplitude, radians
  wagFreq: number
  eyes: number // 1 open .. 0 shut
  bark: number // 0..1, opens the jaw rhythmically
}

const STAND: Pose = {
  gait: 0,
  freq: 1,
  speed: 0,
  rear: 0,
  lie: 0,
  head: 0,
  tail: 0.7,
  curl: 0.08,
  wag: 0.12,
  wagFreq: 1.2,
  eyes: 1,
  bark: 0,
}

const POSES: Record<DogMode, Pose> = {
  // Gentle on purpose: short strides, slow cadence. `speed` scrolls the ground.
  play: { ...STAND, gait: 0.45, freq: 1.5, speed: 0.42, head: 0.08, tail: 0.95, wag: 0.4, wagFreq: 2.4 },
  run: { ...STAND, gait: 0.7, freq: 2.0, speed: 0.85, head: 0.05, tail: 0.8, wag: 0.2, wagFreq: 2.4 },
  trot: { ...STAND, gait: 0.32, freq: 1.15, speed: 0.26, tail: 0.75, wag: 0.25, wagFreq: 1.6 },
  walk: { ...STAND, gait: 0.22, freq: 0.75, speed: 0.13, head: -0.4, tail: -0.5, wag: 0.04, wagFreq: 0.7 },
  stand: STAND,
  growl: { ...STAND, head: -0.3, tail: -0.35, wag: 0.02, wagFreq: 6, bark: 0.25 },
  sit: { ...STAND, rear: 1, head: 0.15, tail: -0.2, wag: 0.2, wagFreq: 1.5 },
  lie: { ...STAND, lie: 1, head: -0.1, tail: -1.0, curl: -0.3, wag: 0.1, wagFreq: 0.8 },
  sleep: { ...STAND, lie: 1, head: -0.3, tail: -1.1, curl: -0.38, wag: 0, wagFreq: 0.5, eyes: 0 },
  spin: { ...STAND, gait: 0.5, freq: 3, tail: 0.9, wag: 0.3, wagFreq: 3 },
  bark: { ...STAND, head: 0.25, tail: 0.9, wag: 0.3, wagFreq: 3, bark: 1 },
  wag: { ...STAND, head: 0.1, tail: 1.0, wag: 0.55, wagFreq: 4.5 },
}

const POSE_KEYS = Object.keys(STAND) as (keyof Pose)[]

// ----------------------------------------------------------------- math --

type V = [number, number]

const TAU = Math.PI * 2
const clamp = (x: number, a = 0, b = 1) => Math.max(a, Math.min(b, x))
const mix = (a: number, b: number, t: number) => a + (b - a) * t
const rot = ([x, y]: V, a: number): V => [x * Math.cos(a) - y * Math.sin(a), x * Math.sin(a) + y * Math.cos(a)]
const add = (a: V, b: V): V => [a[0] + b[0], a[1] + b[1]]
const sub = (a: V, b: V): V => [a[0] - b[0], a[1] - b[1]]
const scale = (a: V, s: number): V => [a[0] * s, a[1] * s]
const lerpV = (a: V, b: V, t: number): V => [mix(a[0], b[0], t), mix(a[1], b[1], t)]
/** Point at `len` along direction `a`, where a = 0 points straight down and + swings forward. */
const limb = (from: V, a: number, len: number): V => [from[0] + Math.sin(a) * len, from[1] - Math.cos(a) * len]

function sdCapsule(px: number, py: number, a: V, b: V, ra: number, rb: number): number {
  const bax = b[0] - a[0]
  const bay = b[1] - a[1]
  const pax = px - a[0]
  const pay = py - a[1]
  const h = clamp((pax * bax + pay * bay) / (bax * bax + bay * bay || 1e-9))
  const dx = pax - bax * h
  const dy = pay - bay * h
  return Math.hypot(dx, dy) - mix(ra, rb, h)
}

function smin(a: number, b: number, k: number): number {
  const h = clamp(0.5 + (0.5 * (b - a)) / k)
  return mix(b, a, h) - k * h * (1 - h)
}

// ---------------------------------------------------------------- shape --

/** One rounded segment of the dog, in dog-local space (facing +x, ground at y = 0). */
interface Part {
  a: V
  b: V
  ra: number
  rb: number
  tone: number // brightness multiplier
  blend: number // smooth-union radius with what came before (0 = hard edge)
  /** Drawn on top: its tone wins wherever it covers (ear, nose, collar). */
  over: boolean
  yMin: number
  yMax: number
}

const L1 = 0.21 // upper leg
const L2 = 0.21 // lower leg
const HIP = 0.43 // standing hip height

interface Posed {
  parts: Part[]
  eye: V
  snout: V
}

function poseDog(p: Pose, phase: number, t: number): Posed {
  const g = p.gait
  const sit = p.rear * (1 - p.lie)
  const low = Math.max(sit, p.lie) // back legs folded
  const bob = g * 0.04 * Math.sin(2 * TAU * phase)
  const rock = g * 0.05 * Math.sin(TAU * phase)
  // Everyone breathes; lying down it's deeper and slower.
  const breath = (0.005 + p.lie * 0.008) * Math.sin(t * (2.2 - p.lie * 0.6))

  // Sitting pulls the hips forward and drops the rump to the floor.
  // Lying: shoulders sink lower than the haunch, so the back slopes down to the head.
  const frontHip: V = [0.24 + sit * 0.02, HIP - p.lie * 0.36 + bob + rock + sit * 0.05]
  const backHip: V = [-0.26 + sit * 0.14 + p.lie * 0.02, HIP - p.lie * 0.19 + bob - rock - sit * 0.3]

  const parts: Part[] = []
  const push = (a: V, b: V, ra: number, rb: number, tone = 1, blend = 0.05, over = false) => {
    const r = Math.max(ra, rb) + Math.max(blend, 0)
    parts.push({
      a,
      b,
      ra,
      rb,
      tone,
      blend,
      over,
      yMin: Math.min(a[1], b[1]) - r,
      yMax: Math.max(a[1], b[1]) + r,
    })
  }

  // Legs. Far legs first (darker), near legs last.
  const legs: { hip: V; front: boolean; off: number; near: boolean }[] = [
    // Far legs sit a little behind the near ones so all four show.
    { hip: add(frontHip, [-0.05, 0.01]), front: true, off: 0.0, near: false },
    { hip: add(backHip, [-0.05, 0.01]), front: false, off: 0.5, near: false },
    { hip: frontHip, front: true, off: 0.08, near: true },
    { hip: backHip, front: false, off: 0.58, near: true },
  ]
  for (const leg of legs) {
    const th = TAU * (phase + leg.off)
    const s = Math.sin(th)
    const swing = Math.max(0, Math.cos(th))
    let a1: number
    let a2: number
    if (leg.front) {
      a1 = 0.04 + g * 0.72 * s
      a2 = -0.04 - g * 1.2 * swing
      // sit: straight; lie: elbow down, forearm flat on the floor
      a1 = mix(a1, 0.04, p.rear)
      a2 = mix(a2, 0, p.rear)
      const far = leg.near ? 0 : 0.06 // far forearm slightly behind
      a1 = mix(a1, 1.2 - far, p.lie)
      a2 = mix(a2, 0.37 + far, p.lie)
    } else {
      a1 = 0.32 + g * 0.65 * s
      a2 = -0.62 + g * 0.5 * swing - g * 0.25
      a1 = mix(a1, 1.3, low)
      a2 = mix(a2, -2.45, low)
    }
    const knee = limb(leg.hip, a1, L1)
    const paw = limb(knee, a1 + a2, L2)
    const tone = leg.near ? 1 : 0.5
    if (leg.front) {
      push(leg.hip, knee, 0.065, 0.045, tone, 0)
    } else {
      // Muscled thigh, then a thin hock.
      push(leg.hip, knee, 0.09 + 0.03 * low, 0.05, tone, 0)
    }
    push(knee, paw, 0.042, 0.034, tone, 0)
    // Paw: points forward along the floor, a little rounder at the toes.
    const toe: V = add(paw, [0.055, -0.005])
    push(paw, toe, 0.038, 0.034, tone, 0)
  }

  // Body: back line from rump to withers, a deep chest, a rounded rump.
  // The chest hangs lower than the back line, which gives the tucked belly.
  const B: V = add(backHip, [-0.02, 0.12 - sit * 0.05 - p.lie * 0.04])
  const F: V = add(frontHip, [0.02, 0.13 - p.lie * 0.05])
  push(B, F, 0.12 + breath, 0.13 + breath)
  push(add(F, [0.0, -0.06]), add(F, [0.06, -0.02]), 0.15 + breath, 0.14)
  push(B, add(B, [-0.05, 0.01]), 0.135 + breath, 0.12)

  // Neck. Head tilts around the base of the neck; the muzzle tilts less,
  // so a head resting on the paws still points forward.
  const neck0: V = add(F, [0.08, 0.06])
  // A slow, small head sway keeps a still dog alive.
  const sway = 0.035 * (1 - g) * (1 - p.lie * 0.7) * Math.sin(t * 0.6)
  const lift = p.head - p.lie * 0.1 + sit * 0.1 + sway
  // Lying, the head reaches forward to rest on the front paws.
  const head: V = add(neck0, rot([0.16 + p.lie * 0.1, 0.2 - p.lie * 0.12], lift))
  push(neck0, head, 0.095 - p.lie * 0.02, 0.085 - p.lie * 0.01)

  // Collar: a dark band across the neck.
  const nd = sub(head, neck0)
  const nlen = Math.hypot(nd[0], nd[1]) || 1
  const perp: V = [-nd[1] / nlen, nd[0] / nlen]
  const cc = lerpV(neck0, head, 0.4)
  push(add(cc, scale(perp, 0.1)), add(cc, scale(perp, -0.1)), 0.024, 0.024, 0.18, 0, true)
  // Tag hanging at the front of the collar.
  const tag = add(add(cc, scale(perp, -0.11)), [0.015, -0.025])
  push(tag, tag, 0.026, 0.026, 0.95, 0, true)

  // Head: skull, brow, muzzle, jaw, nose.
  const m = clamp(lift, -0.3, 0.45)
  const at = (x: number, y: number): V => add(head, rot([x, y], m))
  push(head, head, 0.11, 0.11)
  push(at(0.035, 0.045), at(0.035, 0.045), 0.085, 0.085, 1, 0.04) // brow
  const muzzleTip = at(0.215, -0.035)
  push(at(0.06, -0.02), muzzleTip, 0.068, 0.05, 1, 0.03)
  // Jaw hinges at the back of the mouth and drops open when barking.
  const open = p.bark * Math.max(0, Math.sin(t * TAU * 1.8)) * 0.55
  const hinge = at(0.06, -0.07)
  const jawTip = add(hinge, rot([0.14, 0], m - open))
  push(hinge, jawTip, 0.04, 0.03, 0.8, 0)
  push(at(0.225, -0.02), at(0.225, -0.02), 0.036, 0.036, 0.12, 0, true) // nose

  // Big floppy ear, drawn over the head; it swings with the stride.
  const earRoot = at(-0.025, 0.075)
  const earTip = add(earRoot, [-0.06 - bob * 0.8, -0.15 + bob * 1.5 - p.lie * 0.02])
  push(earRoot, earTip, 0.055, 0.042, 0.42, 0, true)

  // Tail: four segments from the rump, curling and wagging.
  let tp: V = add(B, [-0.15, 0.06 - p.lie * 0.08])
  let ang = Math.PI - p.tail
  const radii = [0.042, 0.035, 0.028, 0.021, 0.015]
  for (let i = 0; i < 4; i++) {
    ang -= p.curl + p.wag * Math.sin(TAU * p.wagFreq * t - i * 0.7)
    const next: V = add(tp, [Math.cos(ang) * 0.075, Math.sin(ang) * 0.075])
    push(tp, next, radii[i], radii[i + 1], 1, i === 0 ? 0.04 : 0)
    tp = next
  }

  return { parts, eye: at(0.05, 0.035), snout: muzzleTip }
}

/** Signed distance to the dog, and the tone of the part that wins there. */
function sampleDog(parts: Part[], x: number, y: number): [number, number] {
  let d = Infinity
  let tone = 1
  let best = Infinity
  let overTone = -1
  for (const p of parts) {
    const pd = sdCapsule(x, y, p.a, p.b, p.ra, p.rb)
    if (p.over) {
      if (pd < 0) overTone = p.tone
    } else if (pd < best) {
      best = pd
      tone = p.tone
    }
    d = p.blend > 0 && d < Infinity ? smin(d, pd, p.blend) : Math.min(d, pd)
  }
  return [d, overTone >= 0 ? overTone : tone]
}

// ---------------------------------------------------------------- scene --

const RAMP = " .'`:-~=+*cxoO#%@"
const LIGHT = (() => {
  const l = [-0.45, 0.7, 0.55]
  const n = Math.hypot(...l)
  return l.map((v) => v / n)
})()

/** Character cell aspect: line-height / glyph advance (1.0em / 0.6em). */
export const CELL_ASPECT = 1 / 0.6

/** World units per character column. Smaller = bigger, more detailed dog. */
const CELL_W = 0.0165

/** A big ASCII "Z" for sleep, 3 rows tall. */
const BIG_Z = ['___', ' / ', '/__']

/** Cheap repeatable noise for ground texture: same column, same speck. */
function hash(i: number): number {
  const x = Math.sin(i * 127.1 + 311.7) * 43758.5453
  return x - Math.floor(x)
}

export class DogScene {
  cols: number
  rows: number
  cellW = 0
  cellH = 0
  worldW = 0
  groundRow = 0

  private t = 0
  private phase = 0
  private x = 0
  /** How far the ground has scrolled; the dog itself stays put and never turns around. */
  private travel = 0
  private facing = 1 // only changes during the spin trick
  private mode: DogMode = 'stand'
  private pose: Pose = { ...POSES.stand }
  private nextBlink = 2.5
  private blink = 0 // 1 while the eyes are shut for a blink

  constructor(cols = 150, rows = 44) {
    this.cols = cols
    this.rows = rows
    this.resize(cols, rows)
  }

  resize(cols: number, rows: number) {
    this.cols = cols
    this.rows = rows
    this.cellW = CELL_W
    this.cellH = this.cellW * CELL_ASPECT
    this.worldW = cols * this.cellW
    this.groundRow = rows - 2
    this.x = this.worldW * 0.47
  }

  setMode(mode: DogMode) {
    this.mode = mode
  }

  getMode() {
    return this.mode
  }

  step(dt: number) {
    dt = Math.min(dt, 0.1)
    this.t += dt
    const target = POSES[this.mode]
    const k = 1 - Math.exp(-dt * 2.2) // slow, soft pose changes
    for (const key of POSE_KEYS) this.pose[key] = mix(this.pose[key], target[key], k)
    this.phase = (this.phase + this.pose.freq * dt) % 1
    this.travel += this.pose.speed * dt

    // Spin is the one trick that turns the dog: once around, unhurried.
    if (this.mode === 'spin') this.facing = Math.cos(this.t * 2.6)
    else this.facing = clamp(this.facing + dt * 3, -1, 1)

    // Blink every few seconds (asleep, the eyes are already shut).
    if (this.t >= this.nextBlink) {
      this.blink = 1
      if (this.t >= this.nextBlink + 0.14) {
        this.blink = 0
        this.nextBlink = this.t + 2.5 + hash(this.t) * 3
      }
    }
  }

  /** Render the current frame as text (rows joined by newlines). */
  render(): string {
    const { cols, rows, cellW, cellH } = this
    const grid: string[][] = Array.from({ length: rows }, () => Array(cols).fill(' '))
    const { parts, eye } = poseDog(this.pose, this.phase, this.t)
    const rowY = (r: number) => (this.groundRow - r - 0.5) * cellH
    const colX = (c: number) => (c + 0.5) * cellW

    // Facing: |f| squashes the dog while it spins (2D turn illusion).
    const f = this.facing
    const sx = Math.max(Math.abs(f), 0.12) * (f < 0 ? -1 : 1)
    const toLocal = (x: number): number => (x - this.x) / sx

    // Bounding box of the dog in world space.
    let minX = Infinity
    let maxX = -Infinity
    let maxY = 0
    for (const p of parts) {
      for (const q of [p.a, p.b]) {
        minX = Math.min(minX, q[0] - p.ra)
        maxX = Math.max(maxX, q[0] + p.ra)
        maxY = Math.max(maxY, q[1] + p.ra)
      }
    }
    const xs = [this.x + minX * sx, this.x + maxX * sx]
    const c0 = clamp(Math.floor(Math.min(...xs) / cellW) - 1, 0, cols - 1)
    const c1 = clamp(Math.ceil(Math.max(...xs) / cellW) + 1, 0, cols - 1)
    const r0 = clamp(Math.floor(this.groundRow - maxY / cellH) - 1, 0, rows - 1)

    const N = RAMP.length - 1
    const eps = 0.005
    const ss: V[] = [
      [-0.25, -0.25],
      [0.25, -0.25],
      [-0.25, 0.25],
      [0.25, 0.25],
    ]

    // Ground: sparse specks that scroll under a walking dog, plus a soft shadow.
    const ground = this.groundRow + 1
    if (ground < rows) {
      const shift = Math.floor(this.travel / cellW)
      const half = 0.55 + this.pose.lie * 0.1
      for (let c = 0; c < cols; c++) {
        const dx = (colX(c) - this.x) / half
        const shade = 1 - dx * dx
        const n = hash(c + shift)
        grid[ground][c] =
          shade > 0.55 ? '=' : shade > 0.15 ? '-' : n < 0.07 ? ',' : n < 0.16 ? '.' : n < 0.18 ? "'" : ' '
      }
    }

    // Eye: an open eye is a dark oval; a shut eye is a thin dark line.
    const open = this.pose.eyes * (1 - this.blink)
    const eyeH = 0.012 + 0.03 * open
    const eyeW = 0.026 + 0.006 * (1 - open)

    for (let r = r0; r <= this.groundRow; r++) {
      const wy = rowY(r)
      // Only the parts that can reach this row.
      const rowParts = parts.filter((p) => p.yMax >= wy - cellH && p.yMin <= wy + cellH)
      if (rowParts.length === 0) continue
      for (let c = c0; c <= c1; c++) {
        const wx = colX(c)
        let cover = 0
        for (const [ox, oy] of ss) {
          if (sampleDog(rowParts, toLocal(wx + ox * cellW), wy + oy * cellH)[0] < 0) cover++
        }
        if (cover === 0) continue
        cover /= ss.length
        const lx = toLocal(wx)
        const [d, tone] = sampleDog(rowParts, lx, wy)
        const gx = (sampleDog(rowParts, lx + eps, wy)[0] - d) / eps
        const gy = (sampleDog(rowParts, lx, wy + eps)[0] - d) / eps
        // Pillow normal: tilted at the edges, facing the viewer inside.
        const edge = 1.8 * (1 - clamp(-d / 0.16)) ** 1.5
        let nx = gx * edge * Math.sign(sx)
        let ny = gy * edge
        let nz = 1
        const nl = Math.hypot(nx, ny, nz)
        nx /= nl
        ny /= nl
        nz /= nl
        const lit = clamp(nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2])
        let v = cover * tone * (0.42 + 0.58 * lit)
        const ex = (lx - eye[0]) / eyeW
        const ey = (wy - eye[1]) / eyeH
        if (ex * ex + ey * ey < 1) v = 0.04
        grid[r][c] = RAMP[clamp(Math.round(v * N), 1, N)]
      }
    }

    // Speech: barks, growls and z's, placed relative to the head.
    const headX = this.x + eye[0] * sx
    const headRow = Math.round(this.groundRow - eye[1] / cellH)
    const headCol = Math.round(headX / cellW)
    const side = sx > 0 ? 1 : -1
    if (this.mode === 'bark' && this.t % 1.4 < 0.6) {
      this.write(grid, Math.max(0, headRow - 8), headCol + (side > 0 ? 8 : -13), 'woof!')
    }
    if (this.mode === 'growl' && this.t % 2.4 < 1.2) {
      this.write(grid, Math.max(0, headRow - 6), headCol + (side > 0 ? 8 : -12), 'grrr')
    }
    if (this.mode === 'sleep') {
      // z's drift up and back from the head, growing as they rise.
      const rise = Math.round(0.5 / cellH)
      for (let i = 0; i < 3; i++) {
        const p = (this.t * 0.2 + i / 3) % 1
        const r = Math.round(headRow - 4 - p * rise)
        const c = headCol + side * Math.round(2 + p * 10 + Math.sin(p * 5 + i) * 2)
        if (p < 0.3) this.write(grid, r, c, 'z')
        else if (p < 0.62) this.write(grid, r, c, 'Z')
        else BIG_Z.forEach((line, j) => this.write(grid, r - 2 + j, c, line, true))
      }
    }

    return grid.map((row) => row.join('')).join('\n')
  }

  /** Write text into the grid. `soft` skips spaces so shapes don't erase. */
  private write(grid: string[][], r: number, c: number, text: string, soft = false) {
    if (r < 0 || r >= this.rows) return
    for (let i = 0; i < text.length; i++) {
      const cc = c + i
      if (cc >= 0 && cc < this.cols && !(soft && text[i] === ' ')) grid[r][cc] = text[i]
    }
  }
}
