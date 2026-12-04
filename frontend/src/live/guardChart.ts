import type { GuardRecord } from './HoldingGuard'

export interface GuardLevel {
  label: string
  trigger: number | null
  floor: number
  sellPct: number
}

// Prices use the plan's own entry and the high recorded by the watcher, including earlier sessions.
export function guardLevels(guard: GuardRecord): GuardLevel[] {
  const entry = guard.avg_entry_krw
  const config = guard.profit_guard
  const levels: GuardLevel[] = []
  config.steps.forEach((step, index) => {
    if (!step.done) levels.push({
      label: (index + 1) + '단계', trigger: entry * (1 + step.trigger_pct / 100),
      floor: entry * (1 + step.floor_pct / 100), sellPct: step.sell_pct,
    })
  })
  if (!config.trail_done && config.trail_activate_pct > 0 && config.trail_pct > 0) {
    const trigger = entry * (1 + config.trail_activate_pct / 100)
    levels.push({ label: '고점 추적', trigger, floor: Math.max(guard.highest_krw, trigger) * (1 - config.trail_pct / 100), sellPct: config.trail_sell_pct })
  }
  if (guard.stop_pct > 0) levels.push({ label: '고정 손절', trigger: null, floor: entry * (1 - guard.stop_pct / 100), sellPct: 100 })
  return levels
}
