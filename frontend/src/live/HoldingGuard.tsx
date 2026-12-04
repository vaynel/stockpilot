import { useEffect, useState } from 'react'
import type { Dispatch, FormEvent, SetStateAction } from 'react'
import { won } from '../orders'
import { Badge } from '../strategy/Table'
import { api, explain } from './api'
import type { AccountDetail, Position } from './api'
import { grouped, ungrouped } from './number'
import { HoldingDialog } from './HoldingDialog'
import { guardLevels } from './guardChart'
import { readOnly } from './session'

interface GuardStep {
  trigger_pct: number
  floor_pct: number
  sell_pct: number
  done: boolean
}

interface GuardConfig {
  steps: GuardStep[]
  trail_activate_pct: number
  trail_pct: number
  trail_sell_pct: number
  trail_done: boolean
}

export interface GuardRecord {
  plan_id: string
  account_id: string
  account_alias: string
  auto_sell_enabled: boolean
  orders_supported: boolean
  symbol: string
  name: string
  state: string
  held_qty: number
  avg_entry_krw: number
  highest_krw: number
  stop_pct: number
  profit_guard: GuardConfig
  active_floor_krw: number | null
  active_sell_pct: number | null
  next_trigger_krw: number | null
  updated_at: string
}

function guardStatus(guard?: GuardRecord | null) {
  if (!guard) return '미설정'
  if (guard.state === 'exiting') return '매도 주문 처리 중'
  if (!guard.orders_supported) return '주문 전송 꺼짐'
  return guard.auto_sell_enabled ? '감시 중' : '자동매도 꺼짐'
}

interface StepDraft {
  trigger: string
  floor: string
  sellPct: string
}

const PRESETS: { key: string; label: string; steps: StepDraft[]; trailAct: string; trailPct: string; trailSell: string }[] = [
  {
    key: 'split',
    label: '계단식 분할 (추천)',
    steps: [
      { trigger: '1.5', floor: '0.5', sellPct: '100' },
      { trigger: '3', floor: '1.5', sellPct: '50' },
      { trigger: '5', floor: '3', sellPct: '50' },
    ],
    trailAct: '10',
    trailPct: '4',
    trailSell: '100',
  },
  {
    key: 'balanced',
    label: '계단식 전량 (균형형)',
    steps: [
      { trigger: '1.5', floor: '0.5', sellPct: '100' },
      { trigger: '3', floor: '1.5', sellPct: '100' },
      { trigger: '5', floor: '3', sellPct: '100' },
    ],
    trailAct: '10',
    trailPct: '4',
    trailSell: '100',
  },
  {
    key: 'tight',
    label: '초보수형 (1.0% 시작)',
    steps: [
      { trigger: '1', floor: '0.5', sellPct: '100' },
      { trigger: '2.5', floor: '1.2', sellPct: '100' },
      { trigger: '5', floor: '2.5', sellPct: '100' },
    ],
    trailAct: '10',
    trailPct: '4',
    trailSell: '100',
  },
]

const defaultDraft = () => PRESETS[0]

function previewShares(qty: number, sellPct: number): number {
  if (qty <= 0 || !Number.isFinite(sellPct) || sellPct <= 0) return 0
  if (sellPct >= 100 || qty <= 1) return qty
  return Math.min(qty, Math.max(1, Math.floor((qty * sellPct) / 100)))
}

export function HoldingGuard({
  symbol,
  lots,
  guards, setGuards, onChanged,
}: {
  symbol: string
  lots: { account: AccountDetail; p: Position }[]
  guards: GuardRecord[]
  setGuards: Dispatch<SetStateAction<GuardRecord[]>>
  onChanged: () => void
}) {
  const [editing, setEditing] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [retry, setRetry] = useState(0)
  const [selectedAccountId, setSelectedAccountId] = useState<string>(lots[0]?.account.account_id ?? '')
  const [steps, setSteps] = useState<StepDraft[]>(() => defaultDraft().steps.map((s) => ({ ...s })))
  const [trailAct, setTrailAct] = useState(defaultDraft().trailAct)
  const [trailPct, setTrailPct] = useState(defaultDraft().trailPct)
  const [trailSell, setTrailSell] = useState(defaultDraft().trailSell)
  const [stopPct, setStopPct] = useState('0')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const lot = lots.find((item) => item.account.account_id === selectedAccountId) ?? lots[0]
  const activeAccountId = lot?.account.account_id ?? ''
  const currentGuard = guards.find((g) => g.account_id === activeAccountId) ?? null
  const viewer = readOnly()

  useEffect(() => {
    if (lots.length && !lots.some((item) => item.account.account_id === selectedAccountId)) {
      setSelectedAccountId(lots[0].account.account_id)
    }
  }, [lots, selectedAccountId])

  useEffect(() => {
    if (busy) return
    let live = true
    let timer: ReturnType<typeof setTimeout>
    async function loadGuards() {
      try {
        const result = await api<{ guards: GuardRecord[] }>('GET', '/trading/guards?symbol=' + encodeURIComponent(symbol))
        if (live) {
          setGuards(result.guards)
          setLoaded(true)
          setLoadError('')
        }
      } catch (reason) {
        if (live) setLoadError(explain(reason))
      } finally {
        if (live) timer = setTimeout(loadGuards, 60_000)
      }
    }
    void loadGuards()
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [symbol, setGuards, busy, retry])

  useEffect(() => {
    setError('')
    setNotice('')
    if (currentGuard) {
      setSteps(
        currentGuard.profit_guard.steps.map((s) => ({
          trigger: String(s.trigger_pct),
          floor: String(s.floor_pct),
          sellPct: String(s.sell_pct),
        })),
      )
      setTrailAct(String(currentGuard.profit_guard.trail_activate_pct))
      setTrailPct(String(currentGuard.profit_guard.trail_pct))
      setTrailSell(String(currentGuard.profit_guard.trail_sell_pct))
      setStopPct(String(currentGuard.stop_pct))
    } else {
      const preset = defaultDraft()
      setSteps(preset.steps.map((s) => ({ ...s })))
      setTrailAct(preset.trailAct)
      setTrailPct(preset.trailPct)
      setTrailSell(preset.trailSell)
      setStopPct('0')
    }
  }, [activeAccountId, currentGuard?.plan_id, editing])

  if (!lot) return null

  const avgEntry = Number(lot.p.avg_price_krw)
  const heldQty = lot.p.position_qty

  function applyPreset(key: string) {
    const found = PRESETS.find((p) => p.key === key)
    if (!found) return
    setSteps(found.steps.map((s) => ({ ...s })))
    setTrailAct(found.trailAct)
    setTrailPct(found.trailPct)
    setTrailSell(found.trailSell)
    setError('')
    setNotice('')
  }

  function updateStep(index: number, field: keyof StepDraft, raw: string) {
    setSteps((prev) => prev.map((row, idx) => (idx === index ? { ...row, [field]: ungrouped(raw) } : row)))
    setError('')
  }

  function addStep() {
    if (steps.length >= 5) return
    const last = steps[steps.length - 1]
    const nextTrig = last && Number.isFinite(Number(last.trigger)) ? String(Number(last.trigger) + 2) : '7'
    const nextFloor = last && Number.isFinite(Number(last.floor)) ? String(Number(last.floor) + 2) : '4'
    setSteps((prev) => [...prev, { trigger: nextTrig, floor: nextFloor, sellPct: '50' }])
  }

  function removeStep(index: number) {
    if (steps.length <= 1) return
    setSteps((prev) => prev.filter((_, idx) => idx !== index))
  }

  function validate(): { parsed: { trigger_pct: number; floor_pct: number; sell_pct: number }[]; tAct: number; tPct: number; tSell: number; sPct: number } | string {
    const parsed = steps.map((s) => ({
      trigger_pct: Number(s.trigger),
      floor_pct: Number(s.floor),
      sell_pct: Number(s.sellPct),
    }))
    for (const [idx, row] of parsed.entries()) {
      if (!Number.isFinite(row.trigger_pct) || row.trigger_pct <= 0 || row.trigger_pct > 200) {
        return `${idx + 1}단계 도달 수익률은 0보다 크고 200 이하여야 합니다.`
      }
      if (!Number.isFinite(row.floor_pct) || row.floor_pct < 0 || row.floor_pct >= row.trigger_pct) {
        return `${idx + 1}단계 안전선 바닥은 0 이상이고 도달 수익률보다 작아야 합니다.`
      }
      if (!Number.isFinite(row.sell_pct) || row.sell_pct < 1 || row.sell_pct > 100) {
        return `${idx + 1}단계 매도 비중은 1%에서 100% 사이로 입력하세요.`
      }
    }
    const sorted = [...parsed].sort((a, b) => a.trigger_pct - b.trigger_pct)
    for (let i = 1; i < sorted.length; i += 1) {
      if (sorted[i].trigger_pct <= sorted[i - 1].trigger_pct) {
        return '단계마다 도달 수익률이 서로 달라야 합니다.'
      }
    }
    const tAct = Number(trailAct || '0')
    const tPct = Number(trailPct || '0')
    const tSell = Number(trailSell || '100')
    const sPct = Number(stopPct || '0')
    if (!Number.isFinite(tAct) || tAct < 0 || tAct > 200) return '고점 추적 시작 수익률을 확인하세요.'
    if (tAct > 0 && (!Number.isFinite(tPct) || tPct <= 0 || tPct > 50)) return '고점 대비 하락폭은 0보다 크고 50 이하여야 합니다.'
    if (!Number.isFinite(tSell) || tSell < 1 || tSell > 100) return '고점 추적 매도 비중은 1%에서 100% 사이로 입력하세요.'
    if (!Number.isFinite(sPct) || sPct < 0 || sPct > 30) return '고정 손절 폭은 0%에서 30% 사이로 입력하세요.'
    return { parsed: sorted, tAct, tPct, tSell, sPct }
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (viewer || busy) return
    const checked = validate()
    if (typeof checked === 'string') {
      setError(checked)
      return
    }
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const saved = await api<GuardRecord>('PUT', `/trading/guards/${activeAccountId}/${encodeURIComponent(symbol)}`, {
        steps: checked.parsed,
        trail_activate_pct: checked.tAct,
        trail_pct: checked.tPct,
        trail_sell_pct: checked.tSell,
        stop_pct: checked.sPct,
      })
      setGuards((prev) => [...prev.filter((g) => g.account_id !== activeAccountId), saved])
      setNotice('계단식 수익 보전을 저장했습니다. 감시기가 1분마다 안전선을 확인합니다.')
      onChanged()
    } catch (reason) {
      setError(explain(reason))
    } finally {
      setBusy(false)
    }
  }

  async function disable() {
    if (viewer || busy || !currentGuard) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api<void>('DELETE', `/trading/guards/${activeAccountId}/${encodeURIComponent(symbol)}`)
      setGuards((prev) => prev.filter((g) => g.account_id !== activeAccountId))
      setNotice('수익 보전 감시를 껐습니다. 보유 주식은 그대로 유지됩니다.')
      onChanged()
    } catch (reason) {
      setError(explain(reason))
    } finally {
      setBusy(false)
    }
  }

  const lowestSellPct = steps.reduce<number>((acc, s, idx) => {
    const trig = Number(s.trigger)
    const minTrig = Math.min(...steps.map((x) => (Number.isFinite(Number(x.trigger)) ? Number(x.trigger) : Infinity)))
    return trig === minTrig || idx === 0 ? Number(s.sellPct) : acc
  }, 100)

  return (
    <section className="hd-guard" aria-label="수익 보전">
      <div className="hd-chart-head">
        <h3>수익 보전</h3>
        <button type="button" disabled={!loaded} aria-haspopup="dialog" onClick={() => setEditing(true)}>설정 보기</button>
      </div>
      {loadError && <div role="alert">{loadError} <button type="button" onClick={() => setRetry(n => n + 1)}>다시 조회</button></div>}
      {!loaded && !loadError && <p role="status">수익 보전 상태를 불러오는 중입니다.</p>}
      {loaded && lots.map(({ account }) => {
        const guard = guards.find(g => g.account_id === account.account_id)
        const status = guardStatus(guard)
        const levels = guard ? guardLevels(guard) : []
        return <div key={account.account_id} className="hp-plan">
          <p className="hd-status">{account.account_alias} <span data-watching={status === '감시 중'}>{status}</span></p>
          {guard && <dl className="hp-level-prices">
            <div><dt>현재 보호 매도선</dt><dd>{guard.active_floor_krw === null ? '도달 대기' : won(Math.round(guard.active_floor_krw))}</dd></div>
            <div><dt>다음 도달가</dt><dd>{guard.next_trigger_krw === null ? '없음' : won(Math.round(guard.next_trigger_krw))}</dd></div>
          </dl>}
          {levels.length > 0 && <details className="hd-levels"><summary>단계별 기준가</summary>
            <div className="hp-level-table"><table aria-label={account.account_alias + ' 수익 보전 단계'}>
              <thead><tr><th>단계</th><th>도달가</th><th>매도 기준가</th><th>매도 비중</th></tr></thead>
              <tbody>{levels.map(level => <tr key={level.label}><th scope="row">{level.label}</th>
                <td>{level.trigger === null ? '항상 적용' : won(Math.round(level.trigger))}</td>
                <td>{won(Math.round(level.floor))}</td><td>{level.sellPct}%</td>
              </tr>)}</tbody>
            </table></div>
          </details>}
        </div>
      })}
      {editing && <HoldingDialog title="수익 보전 설정" busy={busy} onClose={() => setEditing(false)}>
      <section className="guard-panel" aria-labelledby="holding-guard-title">
      <div className="guard-head">
        <div>
          <h3 id="holding-guard-title">계단식 수익 보전</h3>
          <p className="muted">수익이 오를 때마다 안전선 바닥을 위로 올리고, 내려와 닿으면 정한 비중(%)만큼 자동 매도합니다.</p>
        </div>
        <Badge tone={guardStatus(currentGuard) === '감시 중' ? 'ok' : 'none'}>{guardStatus(currentGuard)}</Badge>
      </div>

      {lots.length > 1 && (
        <div className="guard-accounts" role="group" aria-label="수익 보전 계좌 선택">
          {lots.map(({ account }) => (
            <button
              key={account.account_id}
              type="button"
              className="guard-chip"
              aria-pressed={account.account_id === activeAccountId}
              disabled={busy}
              onClick={() => setSelectedAccountId(account.account_id)}
            >
              {account.account_alias}
              {' (' + guardStatus(guards.find(g => g.account_id === account.account_id)) + ')'}
            </button>
          ))}
        </div>
      )}

      {currentGuard && (
        <dl className="guard-summary">
          <div>
            <dt>현재 안전선</dt>
            <dd>
              {currentGuard.active_floor_krw !== null
                ? `${won(Math.round(currentGuard.active_floor_krw))} (${currentGuard.active_sell_pct ?? 100}% 매도)`
                : '도달 대기'}
            </dd>
          </div>
          <div>
            <dt>다음 단계 목표가</dt>
            <dd>{currentGuard.next_trigger_krw !== null ? won(Math.round(currentGuard.next_trigger_krw)) : '최고 단계 활성'}</dd>
          </div>
          <div>
            <dt>관측 최고가</dt>
            <dd>{won(Math.round(currentGuard.highest_krw))}</dd>
          </div>
          <div>
            <dt>감시 수량</dt>
            <dd>{currentGuard.held_qty.toLocaleString('ko-KR')}주</dd>
          </div>
        </dl>
      )}

      {currentGuard && currentGuard.orders_supported && !currentGuard.auto_sell_enabled && (
        <p className="guard-warn" role="note">
          이 계좌의 자동매도가 꺼져 있습니다. <a href="#/assign">계좌별 자동매매 설정</a>
        </p>
      )}
      {currentGuard && !currentGuard.orders_supported && (
        <p className="guard-warn" role="note">
          이 계좌({currentGuard.account_alias})는 자동 주문 전송이 꺼져 있어 안전선 도달 시 주문 보류와 알림만 기록됩니다.
        </p>
      )}

      <div className="guard-presets" role="group" aria-label="수익 보전 프리셋">
        {PRESETS.map((preset) => (
          <button key={preset.key} type="button" className="guard-chip" disabled={viewer || busy} onClick={() => applyPreset(preset.key)}>
            {preset.label}
          </button>
        ))}
      </div>

      <form className="guard-form" onSubmit={save}>
        <div className="guard-steps-wrap">
          <table className="guard-steps-table">
            <thead>
              <tr>
                <th>단계</th>
                <th>도달 수익률 (%)</th>
                <th>안전선 바닥 (%)</th>
                <th>매도 비중 (%)</th>
                <th>예상 안전선과 수량</th>
                <th aria-label="삭제" />
              </tr>
            </thead>
            <tbody>
              {steps.map((row, idx) => {
                const flrNum = Number(row.floor)
                const spNum = Number(row.sellPct)
                const floorPx = avgEntry > 0 && Number.isFinite(flrNum) ? Math.round(avgEntry * (1 + flrNum / 100)) : 0
                const qtyEst = previewShares(heldQty, spNum)
                const done = currentGuard?.profit_guard.steps[idx]?.done
                return (
                  <tr key={idx}>
                    <td>
                      {idx + 1}단계{done ? ' (완료)' : ''}
                    </td>
                    <td data-label="도달 수익률 (%)">
                      <input
                        type="text"
                        inputMode="decimal"
                        aria-label={`${idx + 1}단계 도달 수익률`}
                        value={grouped(row.trigger)}
                        disabled={viewer || busy}
                        onChange={(e) => updateStep(idx, 'trigger', e.target.value)}
                      />
                    </td>
                    <td data-label="안전선 바닥 (%)">
                      <input
                        type="text"
                        inputMode="decimal"
                        aria-label={`${idx + 1}단계 안전선 바닥`}
                        value={grouped(row.floor)}
                        disabled={viewer || busy}
                        onChange={(e) => updateStep(idx, 'floor', e.target.value)}
                      />
                    </td>
                    <td data-label="매도 비중 (%)">
                      <input
                        type="text"
                        inputMode="decimal"
                        aria-label={`${idx + 1}단계 매도 비중`}
                        value={grouped(row.sellPct)}
                        disabled={viewer || busy}
                        onChange={(e) => updateStep(idx, 'sellPct', e.target.value)}
                      />
                    </td>
                    <td className="guard-preview" data-label="예상 안전선과 수량">
                      {floorPx > 0 ? `${won(floorPx)} (${qtyEst.toLocaleString('ko-KR')}주)` : '-'}
                    </td>
                    <td>
                      <button
                        type="button"
                        className="guard-remove"
                        disabled={viewer || busy || steps.length <= 1}
                        onClick={() => removeStep(idx)}
                      >
                        삭제
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>

        <div className="guard-row-tools">
          <button type="button" className="guard-chip" disabled={viewer || busy || steps.length >= 5} onClick={addStep}>
            + 단계 추가 (최대 5단계)
          </button>
          {Number.isFinite(lowestSellPct) && lowestSellPct < 100 && (
            <small className="muted">가장 낮은 단계의 매도 비중을 100%로 두면 남은 물량까지 손실 전환을 막을 수 있습니다.</small>
          )}
        </div>

        <div className="guard-extras">
          <label>
            고점 추적 시작 (%)
            <input
              type="text"
              inputMode="decimal"
              value={grouped(trailAct)}
              disabled={viewer || busy}
              onChange={(e) => setTrailAct(ungrouped(e.target.value))}
            />
            <small className="muted">0이면 쓰지 않습니다.</small>
          </label>
          <label>
            고점 대비 하락폭 (%)
            <input
              type="text"
              inputMode="decimal"
              value={grouped(trailPct)}
              disabled={viewer || busy}
              onChange={(e) => setTrailPct(ungrouped(e.target.value))}
            />
            <small className="muted">최고가에서 이만큼 내리면 매도합니다.</small>
          </label>
          <label>
            추적 매도 비중 (%)
            <input
              type="text"
              inputMode="decimal"
              value={grouped(trailSell)}
              disabled={viewer || busy}
              onChange={(e) => setTrailSell(ungrouped(e.target.value))}
            />
            <small className="muted">1%에서 100% 사이로 정합니다.</small>
          </label>
          <label>
            매입가 아래 손절 (%)
            <input
              type="text"
              inputMode="decimal"
              value={grouped(stopPct)}
              disabled={viewer || busy}
              onChange={(e) => setStopPct(ungrouped(e.target.value))}
            />
            <small className="muted">0이면 손실 구간에서는 팔지 않습니다.</small>
          </label>
        </div>

        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        {notice && (
          <p className="guard-notice" role="status">
            {notice}
          </p>
        )}

        <div className="guard-actions">
          <button type="submit" className="primary" disabled={viewer || busy}>
            {busy ? '저장하는 중...' : currentGuard ? '보전 설정 저장' : '계단식 수익 보전 켜기'}
          </button>
          {currentGuard && (
            <button type="button" disabled={viewer || busy} onClick={disable}>
              수익 보전 끄기
            </button>
          )}
        </div>
      </form>
      </section>
      </HoldingDialog>}
    </section>
  )
}
