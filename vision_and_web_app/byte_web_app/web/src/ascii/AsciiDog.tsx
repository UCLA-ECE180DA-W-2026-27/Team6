import { useEffect, useRef, useState } from 'react'
import { DogScene, type DogMode } from './dog'

interface Props {
  mode: DogMode
  cols?: number
  rows?: number
  fps?: number
  className?: string
}

/**
 * Animated ASCII dog. The text is sized so `cols` characters exactly fill
 * the container's width, so the drawing scales with the screen.
 */
export function AsciiDog({ mode, cols = 150, rows = 44, fps = 20, className }: Props) {
  const wrap = useRef<HTMLDivElement>(null)
  const pre = useRef<HTMLPreElement>(null)
  const [initial] = useState(() => new DogScene(cols, rows))
  const scene = useRef<DogScene>(initial)

  useEffect(() => {
    scene.current?.resize(cols, rows)
  }, [cols, rows])

  useEffect(() => {
    scene.current?.setMode(mode)
  }, [mode])

  // Fit the font so `cols` glyphs (0.6em each) span the container.
  useEffect(() => {
    const el = wrap.current
    if (!el) return
    const fit = () => {
      const size = el.clientWidth / (cols * 0.6)
      if (pre.current) pre.current.style.fontSize = `${size}px`
    }
    fit()
    const ro = new ResizeObserver(fit)
    ro.observe(el)
    return () => ro.disconnect()
  }, [cols])

  useEffect(() => {
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const frameMs = 1000 / (reduced ? 2 : fps)
    let raf = 0
    let last = performance.now()
    let acc = 0
    const loop = (now: number) => {
      raf = requestAnimationFrame(loop)
      acc += now - last
      last = now
      if (acc < frameMs) return
      const dt = acc / 1000
      acc = 0
      const s = scene.current
      if (!s || !pre.current) return
      s.step(reduced ? Math.min(dt, 0.05) : dt)
      pre.current.textContent = s.render()
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [fps])

  return (
    <div ref={wrap} className={className ? `ascii ${className}` : 'ascii'}>
      <pre ref={pre} aria-hidden="true" />
    </div>
  )
}
