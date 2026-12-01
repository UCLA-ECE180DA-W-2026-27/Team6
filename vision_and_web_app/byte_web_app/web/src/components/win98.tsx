import { useEffect, type ReactNode } from 'react'

// --- Pixel icons -------------------------------------------------------------
// Drawn by hand, one character per pixel. '.' is transparent.

const PALETTE: Record<string, string> = {
  k: '#000000',
  t: '#d8a860', // tan
  b: '#7a4a1c', // brown ear
  w: '#ffffff',
  y: '#ffe000',
  n: '#000080',
  g: '#808080',
  s: '#c0c0c0',
  r: '#c00000',
}

const ICONS = {
  dog: [
    '................',
    '..........kk....',
    '.........kbbk...',
    '........kbttkk..',
    '........kttkttk.',
    '.k......ktttttkk',
    'ktk.....kttttkk.',
    '.ktkkkkkkttttk..',
    '..kttttttttttk..',
    '..ktttttttttk...',
    '..kttttttttk....',
    '..ktkkttkktk....',
    '..ktk.kk.ktk....',
    '..ktk....ktk....',
    '..kkk....kkk....',
    '................',
  ],
  person: [
    '................',
    '.....kkkkk......',
    '....ktttttk.....',
    '....ktktktk.....',
    '....ktttttk.....',
    '.....kktkk......',
    '...kknnnnnkk....',
    '..knnnnnnnnnk...',
    '..knnnnnnnnnk...',
    '..knknnnnnknk...',
    '..kkknnnnnkkk...',
    '....knnnnnk.....',
    '....knnknnk.....',
    '....kggkggk.....',
    '....kkk.kkk.....',
    '................',
  ],
  info: [
    '................',
    '.....kkkkkk.....',
    '...kknnnnnnkk...',
    '..knnnnwwnnnnk..',
    '.knnnnnwwnnnnnk.',
    '.knnnnnnnnnnnnk.',
    'knnnnnwwwnnnnnnk',
    'knnnnnnwwnnnnnnk',
    'knnnnnnwwnnnnnnk',
    'knnnnnnwwnnnnnnk',
    '.knnnnnwwnnnnnk.',
    '.knnnnwwwwnnnnk.',
    '..knnnnnnnnnnk..',
    '...kknnnnnnkk...',
    '.....kkkkkk.....',
    '................',
  ],
  warn: [
    '................',
    '.......kk.......',
    '......kyyk......',
    '......kyyk......',
    '.....kyyyyk.....',
    '.....kykkyk.....',
    '....kyykkyyk....',
    '....kyykkyyk....',
    '...kyyykkyyyk...',
    '...kyyykkyyyk...',
    '..kyyyyyyyyyyk..',
    '..kyyyykkyyyyk..',
    '.kyyyyykkyyyyyk.',
    '.kyyyyyyyyyyyyk.',
    'kkkkkkkkkkkkkkkk',
    '................',
  ],
  window: [
    '................',
    'kkkkkkkkkkkkkkkk',
    'knnnnnnnnnnnwkwk',
    'kkkkkkkkkkkkkkkk',
    'kwwwwwwwwwwwwwwk',
    'kwssssssssssssgk',
    'kwsggggsssssssgk',
    'kwssssssssssssgk',
    'kwsggggggsssssgk',
    'kwssssssssssssgk',
    'kwsgggsssssssssk',
    'kwssssssssssssgk',
    'kwgggggggggggggk',
    'kkkkkkkkkkkkkkkk',
    '................',
    '................',
  ],
} as const

export type IconName = keyof typeof ICONS

export function PixelIcon({ name, size = 16 }: { name: IconName; size?: number }) {
  const rows = ICONS[name]
  const rects: ReactNode[] = []
  rows.forEach((row, y) => {
    for (let x = 0; x < row.length && x < 16; x++) {
      const fill = PALETTE[row[x]]
      if (fill) rects.push(<rect key={`${x}-${y}`} x={x} y={y} width={1} height={1} fill={fill} />)
    }
  })
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 16 16"
      shapeRendering="crispEdges"
      aria-hidden="true"
    >
      {rects}
    </svg>
  )
}

// --- Title bar -----------------------------------------------------------------

interface TitleBarProps {
  title: string
  icon?: IconName
  idle?: boolean
  onMinimize?: () => void
  onMaximize?: () => void
  onClose?: () => void
}

export function TitleBar({ title, icon, idle, onMinimize, onMaximize, onClose }: TitleBarProps) {
  return (
    <div className={idle ? 'titlebar idle' : 'titlebar'}>
      {icon && <PixelIcon name={icon} />}
      <span className="titlebar-text">{title}</span>
      <div className="titlebar-buttons">
        {onMinimize && (
          <button aria-label="Minimize" onClick={onMinimize}>
            _
          </button>
        )}
        {onMaximize && (
          <button aria-label="Maximize" onClick={onMaximize}>
            □
          </button>
        )}
        {onClose && (
          <button aria-label="Close" onClick={onClose}>
            ×
          </button>
        )}
      </div>
    </div>
  )
}

// --- Dialog --------------------------------------------------------------------

interface DialogProps {
  title: string
  icon?: IconName
  onClose: () => void
  children: ReactNode
}

/** A small modal window. Escape or the × closes it. */
export function Dialog({ title, icon, onClose, children }: DialogProps) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="overlay" onClick={onClose}>
      <div
        className="window dialog"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(e) => e.stopPropagation()}
      >
        <TitleBar title={title} onClose={onClose} />
        <div className="dialog-body">
          {icon && <PixelIcon name={icon} size={32} />}
          <div className="dialog-content">{children}</div>
        </div>
      </div>
    </div>
  )
}

// --- Progress bar --------------------------------------------------------------

/** A sunken Win98 progress bar made of blocks, for a 0-100 value. */
export function Progress({ value, label }: { value: number; label: string }) {
  const v = Math.max(0, Math.min(100, value))
  return (
    <div
      className={v < 25 ? 'progress progress-low' : 'progress'}
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(v)}
    >
      <div className="progress-fill" style={{ width: `${v}%` }} />
    </div>
  )
}

export function Meter({ label, value, suffix = '' }: { label: string; value: number; suffix?: string }) {
  return (
    <div className="meter">
      <span>{label}:</span>
      <Progress value={value} label={label} />
      <span className="meter-value">
        {Math.round(value)}
        {suffix}
      </span>
    </div>
  )
}
