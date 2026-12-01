import { useEffect, useState } from 'react'

/** Re-render every `ms` so relative times ("5s ago") stay fresh. */
export function useNow(ms = 5000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), ms)
    return () => window.clearInterval(id)
  }, [ms])
  return now
}
