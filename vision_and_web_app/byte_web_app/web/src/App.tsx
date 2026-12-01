import { useEffect, useState } from 'react'
import { useByte, type Connection } from './api/useByte'
import { Dialog, PixelIcon, TitleBar, type IconName } from './components/win98'
import { useNow } from './components/Tick'
import { STATE_LABEL } from './format'
import { Commands } from './pages/Commands'
import { Home } from './pages/Home'
import { Lab } from './pages/Lab'
import { People } from './pages/People'

type Tab = 'home' | 'commands' | 'people' | 'lab'

const TABS: { id: Tab; label: string }[] = [
  { id: 'home', label: 'Byte' },
  { id: 'commands', label: 'Commands' },
  { id: 'people', label: 'People' },
]

const CONNECTION_LABEL: Record<Connection, string> = {
  connecting: 'Connecting…',
  online: 'Connected',
  offline: 'Not connected',
}

function tabFromHash(): Tab {
  const id = window.location.hash.slice(1)
  // 'lab' (every animation at once) is in the Start menu, not the tabs.
  return id === 'lab' || TABS.some((t) => t.id === id) ? (id as Tab) : 'home'
}

export default function App() {
  const byte = useByte()
  const [tab, setTabState] = useState<Tab>(tabFromHash)
  const [minimized, setMinimized] = useState(false)
  const [maximized, setMaximized] = useState(false)
  const [startOpen, setStartOpen] = useState(false)
  const [dialog, setDialog] = useState<'about' | 'close' | null>(null)

  // Keep the tab in the URL so the back button and links work.
  useEffect(() => {
    const onHash = () => setTabState(tabFromHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])
  const setTab = (t: Tab) => {
    window.location.hash = t === 'home' ? '' : t
    setMinimized(false)
  }

  const { status } = byte

  return (
    <div className="desktop" onClick={() => startOpen && setStartOpen(false)}>
      <ul className="desktop-icons">
        {(
          [
            ['dog', 'Byte', 'home'],
            ['window', 'Commands', 'commands'],
            ['person', 'People', 'people'],
            ['window', 'Animation Lab', 'lab'],
          ] as [IconName, string, Tab][]
        ).map(([icon, label, id]) => (
          <li key={id}>
            <button onClick={() => setTab(id)}>
              <PixelIcon name={icon} size={32} />
              <span>{label}</span>
            </button>
          </li>
        ))}
      </ul>

      <div
        className={['window', 'main-window', maximized && 'maximized', minimized && 'minimized']
          .filter(Boolean)
          .join(' ')}
      >
        <TitleBar
          title={tab === 'lab' ? 'Byte - Animation Lab' : 'Byte - Companion'}
          icon="dog"
          onMinimize={() => setMinimized(true)}
          onMaximize={() => setMaximized((m) => !m)}
          onClose={() => setDialog('close')}
        />

        <div className="window-body">
          {tab !== 'lab' && (
            <div className="tabs" role="tablist">
              {TABS.map((t) => (
                <button
                  key={t.id}
                  role="tab"
                  aria-selected={tab === t.id}
                  className={tab === t.id ? 'tab active' : 'tab'}
                  onClick={() => setTab(t.id)}
                >
                  <span>{t.label}</span>
                </button>
              ))}
            </div>
          )}

          <div className={tab === 'lab' ? undefined : 'tab-panel'} role="tabpanel">
            {tab === 'lab' ? (
              <Lab />
            ) : (
              <>
                {byte.connection !== 'online' && status && (
                  <p className="tooltip">Lost connection to Byte. Showing the last known state.</p>
                )}
                {tab === 'home' && <Home byte={byte} />}
                {tab !== 'home' && !status && (
                  <p className="center muted">
                    {byte.connection === 'offline'
                      ? 'Byte could not be found on this network. Retrying…'
                      : 'Looking for Byte…'}
                  </p>
                )}
                {tab === 'commands' && status && <Commands byte={byte} />}
                {tab === 'people' && status && <People byte={byte} />}
              </>
            )}
          </div>
        </div>

        <div className="statusbar">
          <span>
            <i className={`led led-${byte.connection}`} />
            {CONNECTION_LABEL[byte.connection]}
          </span>
          <span>{status ? STATE_LABEL[status.state] : '—'}</span>
          <span>{status ? `Battery ${Math.round(status.battery.percent)}%` : 'Battery —'}</span>
        </div>
      </div>

      <Taskbar
        startOpen={startOpen}
        onStart={() => setStartOpen((o) => !o)}
        windowShown={!minimized}
        onTask={() => setMinimized((m) => !m)}
      />

      {startOpen && (
        <div className="start-menu" onClick={(e) => e.stopPropagation()}>
          <div className="start-band">
            <b>Byte</b>98
          </div>
          <ul className="start-items">
            {(
              [
                ['dog', 'Byte', () => setTab('home')],
                ['window', 'Commands', () => setTab('commands')],
                ['person', 'People', () => setTab('people')],
                ['window', 'Animation Lab', () => setTab('lab')],
                null,
                ['info', 'About Byte…', () => setDialog('about')],
              ] as ([IconName, string, () => void] | null)[]
            ).map((item, i) =>
              item ? (
                <li key={item[1]}>
                  <button
                    onClick={() => {
                      item[2]()
                      setStartOpen(false)
                    }}
                  >
                    <PixelIcon name={item[0]} size={24} />
                    {item[1]}
                  </button>
                </li>
              ) : (
                <li key={i}>
                  <hr />
                </li>
              ),
            )}
          </ul>
        </div>
      )}

      {dialog === 'about' && (
        <Dialog title="About Byte" icon="dog" onClose={() => setDialog(null)}>
          <p>
            <b>Byte Companion</b>
            <br />
            Version 0.1
          </p>
          <p>
            A robot pet that teaches responsibility.
            <br />
            UCLA ECE 180DA, Group 6:
            <br />
            Varish, Jackson, Pedro and Andrew.
          </p>
          <p className="muted">Everything runs on the robot. No data leaves your home.</p>
          <div className="button-row right">
            <button className="btn btn-default" autoFocus onClick={() => setDialog(null)}>
              OK
            </button>
          </div>
        </Dialog>
      )}

      {dialog === 'close' && (
        <Dialog title="Byte" icon="warn" onClose={() => setDialog(null)}>
          <p>Byte doesn’t want you to go.</p>
          <p className="muted">Pets can’t be closed. Try giving him a pat instead.</p>
          <div className="button-row right">
            <button className="btn btn-default" autoFocus onClick={() => setDialog(null)}>
              OK
            </button>
          </div>
        </Dialog>
      )}
    </div>
  )
}

function Taskbar({
  startOpen,
  onStart,
  windowShown,
  onTask,
}: {
  startOpen: boolean
  onStart: () => void
  windowShown: boolean
  onTask: () => void
}) {
  const now = useNow(15_000)
  const time = new Date(now).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })
  return (
    <div className="taskbar" onClick={(e) => e.stopPropagation()}>
      <button className={startOpen ? 'btn start down' : 'btn start'} onClick={onStart} aria-expanded={startOpen}>
        <PixelIcon name="dog" />
        Start
      </button>
      <button className={windowShown ? 'btn task down' : 'btn task'} onClick={onTask}>
        <PixelIcon name="dog" />
        Byte - Companion
      </button>
      <div className="tray">{time}</div>
    </div>
  )
}
