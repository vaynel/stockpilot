import { useEffect, useRef, useState } from 'react'
import { api, explain } from './api'
import type { AccountDetail } from './api'
import type { CloseStopRule } from './HoldingCloseStop'

export const closeStopPath = (id: string, symbol: string) =>
  '/trading/close-stops/' + encodeURIComponent(id) + '/' + encodeURIComponent(symbol)

type Reading = { rule?: CloseStopRule; error?: string }

export function useHoldingCloseStops(symbol: string, accounts: AccountDetail[]) {
  const ids = accounts.filter(account => account.environment === 'real').map(account => account.account_id).join(',')
  const [readings, setReadings] = useState<Record<string, Reading>>({})
  const [attempt, setAttempt] = useState(0)
  const revisions = useRef<Record<string, number>>({})
  useEffect(() => {
    if (!ids) return
    let active = true
    let timer: ReturnType<typeof setTimeout>
    async function load() {
      await Promise.all(ids.split(',').map(async id => {
        const revision = revisions.current[id]
        let reading: Reading
        try { reading = { rule: await api<CloseStopRule>('GET', closeStopPath(id, symbol)) } }
        catch (reason) { reading = { error: explain(reason) } }
        if (active && revisions.current[id] === revision) {
          setReadings(prev => ({ ...prev, [id]: reading.error ? { ...prev[id], ...reading } : reading }))
        }
      }))
      if (active) timer = setTimeout(load, 60_000)
    }
    void load()
    return () => { active = false; clearTimeout(timer) }
  }, [ids, symbol, attempt])
  function saved(id: string, rule: CloseStopRule) {
    revisions.current[id] = (revisions.current[id] ?? 0) + 1
    setReadings(prev => ({ ...prev, [id]: { rule } }))
  }
  return { readings, saved, retry: () => setAttempt(n => n + 1) }
}
