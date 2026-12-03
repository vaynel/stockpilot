import { ChartBands, chartValue } from '../ChartTooltip'
import { Bar, LinePath } from '@visx/shape'
import { useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Frame, Sheet } from '../workspace/Frame'
import { backLink, onward, orderLink } from '../workspace/nav'
import { groupsOf, saveGroups, useWorkspaceValues } from '../workspace/state'
import type { StockGroup } from '../workspace/state'
import { SearchField } from '../SearchField'
import { sampleDate, won } from '../orders'
import { portfolioFor } from '../portfolioData'
import { Badge, DataTable, SideMark, none, signClass } from './Table'
import {
  accounts,
  assignable,
  blockedReason,
  recordBacktest,
  recordVerdict,
  runs,
  stock,
  stocks,
  entryRules,
  feedLimit,
  exitRules,
  addRevision,
  entryText,
  exitText,
  registerTrial,
  ruleSpecs,
  ruleText,
  ruleOf,
  trialFault,
  trialPeriods,
  trials,
  useStrategyData,
  versionName,
} from './model'
import type { Strategy, Verdict, Version } from './model'
import { curveOf, defaultSettings, diagnosisOf, execute, judge, liveOf, saveBar, tradesOf, useLab } from './lab'
import type { Execution, RunSettings, Trade } from './lab'
import { stockGroups } from './model'

const dot = (date: string) => (date ? date.replaceAll('-', '.') : '기록 없음')
function StatusBadge({ version }: { version: Version }) {
  const tone = ({ 통과: 'ok', 미달: 'bad', 미검증: 'none', 만료: 'bad' } as const)[version.status]
  return <Badge tone={tone}>{version.status}</Badge>
}
function NotFound({ screen, params, title, text, to, label }: { screen: string; params: URLSearchParams; title: string; text: string; to: string; label: string }) {
  return (
    <Frame screen={screen} title={title} params={params}>
      <section className="card">
        <div className="empty-state">
          <p>{text}</p>
          <a className="button-link" href={to}>
            {label}
          </a>
        </div>
      </section>
    </Frame>
  )
}

// One picture per strategy: the price, the line the entry rule watches, where it buys and where it sells.
const art: Record<string, { text: string; price: string; line?: number; lineLabel?: string; buy?: [number, number]; sell: [number, number]; bars?: number[] }> = {
  volume: {
    text: '거래량 막대가 커지면서 가격이 직전 고점 선을 넘는 지점에서 매수하고',
    price: '8,78 40,72 72,76 104,66 136,70 168,54 200,40 232,30 264,36',
    line: 60,
    lineLabel: '직전 고점',
    buy: [168, 54],
    sell: [232, 30],
    bars: [10, 12, 9, 14, 12, 34, 40, 30, 18],
  },
  ma: {
    text: '가격이 이동평균 선을 아래에서 위로 넘는 지점에서 매수하고',
    price: '8,80 40,74 72,78 104,68 136,56 168,48 200,38 232,32 264,40',
    line: 62,
    lineLabel: '20분 이동평균',
    buy: [136, 56],
    sell: [232, 32],
  },
  pullback: {
    text: '가격이 급락한 뒤 기준선을 다시 회복하는 지점에서 매수하고',
    price: '8,40 40,34 72,70 104,78 136,62 168,48 200,38 232,30 264,44',
    line: 54,
    lineLabel: '기준선',
    buy: [168, 48],
    sell: [232, 30],
  },
  '': {
    text: '직접 산 보유 종목의 가격이 목표가 선에 닿는 지점에서',
    price: '8,84 40,78 72,80 104,68 136,62 168,52 200,40 232,30 264,34',
    line: 30,
    lineLabel: '목표가',
    sell: [232, 30],
  },
}
function StrategyArt({ strategy }: { strategy: Strategy }) {
  const a = art[strategy.entry] ?? art.volume
  const mark = (side: '매수' | '매도', [x, y]: [number, number]) => (
    <g key={side} {...chartValue(side + ' 예시: ' + (side === '매수' ? a.text : ruleOf(strategy.exit)?.text ?? '청산 조건'))}>
      <circle cx={x} cy={y} r="5" className={side === '매수' ? 'art-mark buy' : 'art-mark sell'} />
      <text x={x} y={side === '매수' ? y + 22 : y - 12} textAnchor="middle" className={'art-side ' + (side === '매수' ? 'buy' : 'sell')}>
        {side === '매수' ? '▲ 매수' : '▼ 매도'}
      </text>
    </g>
  )
  return (
    <svg {...chartValue(a.text + ' ' + (ruleOf(strategy.exit)?.text ?? ''))} className="strategy-art" viewBox="0 0 272 112" role="img" aria-label={a.text + ' ' + (ruleOf(strategy.exit)?.text ?? '') + '한다.'}>
      {a.bars?.map((h, i) => <rect key={i} x={8 + i * 32 - 7} y={108 - h} width="14" height={h} rx="2" className={h >= 30 ? 'art-bar strong' : 'art-bar'} />)}
      {a.line !== undefined && <line x1="0" x2="272" y1={a.line} y2={a.line} className="art-line" />}
      {a.line !== undefined && (
        <text x="4" y={a.line - 6} className="art-label">
          {a.lineLabel}
        </text>
      )}
      <LinePath data={a.price.trim().split(/\s+/).map(pair => pair.split(',').map(Number))} x={p => p[0]} y={p => p[1]} className="art-price" />
      {a.buy && mark('매수', a.buy)}
      {mark('매도', a.sell)}
    </svg>
  )
}

export function StrategyList({ params }: { params: URLSearchParams }) {
  const { versions, assignments, strategies } = useStrategyData()
  return (
    <Frame screen="strategies" title="전략 목록" params={params}>
      <div className="list-head">
        <h2 id="strategy-list-title">
          전략 <small>{strategies.length}개</small>
        </h2>
        <a className="button-link primary" href={onward('strategies', 'builder', params)}>
          <span className="plus" aria-hidden="true">+</span>전략 만들기
        </a>
      </div>
      <div className="card-row strategy-cards">
        {strategies.map((s) => {
          const own = versions.filter((v) => v.strategy === s.id)
          // The card shows the version in use: the adopted one, or the newest when none is adopted.
          const current = own.find(assignable) ?? own.find((v) => v.verdict === '채택') ?? own[own.length - 1]
          const drafts = own.filter((v) => v !== current && v.status === '미검증')
          const inUse = assignments.filter((a) => a.version === current.id).length
          const tested = current.status !== '미검증'
          const test = current.backtest
          const detail = onward('strategies', tested ? 'result' : 'research', params, { version: current.id })
          return (
            <section className="card strategy-card" key={s.id} aria-labelledby={'strategy-' + s.id}>
              <div>
                <div className="strategy-name">
                  <h2 id={'strategy-' + s.id}>{s.name}</h2>
                  {!s.entry && !s.conditions && <Badge tone="none">청산 전용</Badge>}
                </div>
                <dl className="strategy-rules">
                  <div>
                    <dt className="buy">진입</dt>
                    <dd>{entryText(s, current.params)}</dd>
                  </div>
                  <div>
                    <dt className="sell">청산</dt>
                    <dd>{exitText(s, current.params)}</dd>
                  </div>
                </dl>
              </div>
              <StrategyArt strategy={s} />
              <div className="strategy-check" role="group" aria-label={s.name + ' 백테스트 검증'}>
                <div className="section-head">
                  <h3>백테스트 검증</h3>
                  <StatusBadge version={current} />
                </div>
                {tested ? (
                  <dl className="state-grid plain">
                    <div>
                      <dt>순수익률</dt>
                      <dd className={signClass(test.netReturn)}>{test.netReturn}</dd>
                    </div>
                    <div>
                      <dt>최대 낙폭</dt>
                      <dd>{test.drawdown}</dd>
                    </div>
                    <div>
                      <dt>거래 수</dt>
                      <dd>{test.trades}건</dd>
                    </div>
                  </dl>
                ) : (
                  <p>아직 백테스트로 검증하지 않았습니다.</p>
                )}
                <small>
                  {tested ? dot(current.validatedOn) + ' 검증, ' + (assignable(current) ? '매주 다시 검증합니다' : blockedReason(current)) : '검증을 통과해야 계좌에 배정할 수 있습니다'}
                </small>
              </div>
              <div className="work-actions">
                {assignable(current) ? (
                  <a className="primary" href={onward('strategies', 'assignment', params, { version: current.id })}>
                    계좌에 배정<span className="visually-hidden"> {s.name}</span>
                  </a>
                ) : (
                  <a className="primary" href={onward('strategies', 'research', params, { version: current.id })}>
                    백테스트로 검증<span className="visually-hidden"> {s.name}</span>
                  </a>
                )}
                {tested && (
                  <a href={detail}>
                    검증 결과<span className="visually-hidden"> {s.name}</span>
                  </a>
                )}
                <a href={onward('strategies', 'strategy', params, { strategy: s.id })}>
                  상세<span className="visually-hidden"> {s.name}</span>
                </a>
                <span className="muted">{inUse ? '배정 ' + inUse + '건 운용 중' : '배정 없음'}</span>
              </div>
              {drafts.length > 0 && (
                <a className="text-link strategy-draft" href={onward('strategies', 'research', params, { version: drafts[0].id })}>
                  검증 전 개선안 {drafts.length}개<span className="visually-hidden"> {s.name}</span>
                </a>
              )}
            </section>
          )
        })}
      </div>
    </Frame>
  )
}

function useVersion(params: URLSearchParams) {
  const data = useStrategyData()
  const id = params.get('version')
  const version = id ? data.versions.find((v) => v.id === id) : data.versions[0]
  return { ...data, version, strategy: data.strategies.find((s) => s.id === version?.strategy) }
}
const missingVersion = (screen: string, params: URLSearchParams, title: string) => (
  <NotFound screen={screen} params={params} title={title} text="전략 버전을 찾을 수 없습니다. 전략 목록에서 버전을 선택하세요." to="#/strategies" label="전략 목록" />
)

// Settings of one backtest run. A run with other settings is another record, so results can be compared later.
function RunForm({ version, params }: { version: Version; params: URLSearchParams }) {
  const [settings, setSettings] = useState<RunSettings>(defaultSettings)
  const [error, setError] = useState('')
  const set = <K extends keyof RunSettings>(key: K, value: RunSettings[K]) => {
    setSettings({ ...settings, [key]: value })
    setError('')
  }
  return (
    <form
      className="run-form"
      noValidate
      onSubmit={(e) => {
        e.preventDefault()
        if (settings.start >= settings.end) return setError('검증 기간의 시작일은 종료일보다 앞서야 합니다.')
        if (!(settings.capital >= 1_000_000)) return setError('시작 자금을 1,000,000원 이상으로 입력하세요.')
        if (!(settings.cost >= 0 && settings.cost <= 2)) return setError('거래 비용을 0% 이상 2% 이하로 입력하세요.')
        const done = execute(version, settings, version.status === '미검증' ? '최초 검증' : '수동 실행')
        recordBacktest(version, done.passed)
        location.hash = onward('research', 'result', params, { version: version.id }).slice(1)
      }}
    >
      <h3>실행 설정</h3>
      <div className="run-fields">
        <label>
          대상 종목 그룹
          <select value={settings.group} onChange={(e) => set('group', e.target.value)}>
            {stockGroups().map((g) => (
              <option key={g.id} value={g.id}>
                {g.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          검증 시작일
          <input type="date" value={settings.start} max={settings.end} onChange={(e) => set('start', e.target.value)} />
        </label>
        <label>
          검증 종료일
          <input type="date" value={settings.end} max={sampleDate} onChange={(e) => set('end', e.target.value)} />
        </label>
        <label>
          봉 주기
          <select value={settings.bar} onChange={(e) => set('bar', e.target.value as RunSettings['bar'])}>
            {(['1분', '5분', '일'] as const).map((b) => (
              <option key={b}>{b}</option>
            ))}
          </select>
        </label>
        <label>
          시작 자금 (원)
          <input type="text" inputMode="numeric" value={settings.capital.toLocaleString('ko-KR')} onChange={(e) => set('capital', Number(e.target.value.replace(/\D/g, '')))} />
        </label>
        <label>
          거래 비용 (%)
          <input type="text" inputMode="decimal" value={String(settings.cost)} onChange={(e) => set('cost', Number(e.target.value) || 0)} />
        </label>
        <label>
          체결 가정
          <select value={settings.fill} onChange={(e) => set('fill', e.target.value as RunSettings['fill'])}>
            {(['다음 봉 시가', '신호 가격'] as const).map((f) => (
              <option key={f}>{f}</option>
            ))}
          </select>
        </label>
      </div>
      <p className="help">수익은 모두 거래 비용을 뺀 값입니다. 체결 가정이 "신호 가격"이면 실제보다 좋게 나올 수 있습니다.</p>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <div className="work-actions">
        <button className="primary">{version.status === '미검증' ? '백테스트 실행' : '백테스트 다시 실행'}</button>
        {version.status !== '미검증' && <a href={onward('research', 'result', params, { version: version.id })}>최근 백테스트 결과</a>}
      </div>
    </form>
  )
}
// Changing a number of a rule makes a new version of the strategy. The old version keeps its own numbers and results.
export function RevisionCard({ version, versions, strategy, params }: { version: Version; versions: Version[]; strategy: Strategy; params: URLSearchParams }) {
  const rules = [strategy.entry, strategy.exit].filter(Boolean)
  const start = Object.fromEntries(rules.map((id) => [id, (version.params?.[id] ?? ruleSpecs[id].fields.map((f) => f[1])).map(String)]))
  const [draft, setDraft] = useState<Record<string, string[]>>(start)
  const [error, setError] = useState('')
  const changed = rules.flatMap((id) => ruleSpecs[id].fields.flatMap(([label, , unit], i) => (draft[id][i] !== start[id][i] ? [label + ' ' + start[id][i] + unit + '에서 ' + draft[id][i] + unit] : [])))
  return (
    <section className="card" aria-labelledby="revision-title">
      <h2 id="revision-title">
        수치를 바꿔 새 버전 만들기 <small>{strategy.name} {version.label} 기준</small>
      </h2>
      <p>규칙의 수치를 바꾸면 새 버전이 생깁니다. 새 버전은 백테스트로 검증하고 채택해야 배정할 수 있고, 지금 버전의 수치와 결과는 그대로 남습니다.</p>
      <form
        className="run-form"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (!changed.length) return setError('바꾼 수치가 없습니다. 수치를 하나 이상 바꾸세요.')
          const next = Object.fromEntries(rules.map((id) => [id, draft[id].map(Number)]))
          if (Object.values(next).some((list) => list.some((n) => !Number.isFinite(n) || n <= 0))) return setError('수치는 0보다 큰 숫자로 입력하세요.')
          const id = addRevision(version, versions, { ...version.params, ...next }, changed.join(', '))
          location.hash = '/research?' + new URLSearchParams({ ...Object.fromEntries(params), version: id })
        }}
      >
        <div className="run-fields">
          {rules.flatMap((id) =>
            ruleSpecs[id].fields.map(([label, , unit], i) => (
              <label key={id + i}>
                {ruleOf(id)!.name}: {label} ({unit})
                <input
                  type="text"
                  inputMode="decimal"
                  value={draft[id][i]}
                  onChange={(e) => {
                    setDraft({ ...draft, [id]: draft[id].map((v, k) => (k === i ? e.target.value : v)) })
                    setError('')
                  }}
                />
              </label>
            )),
          )}
        </div>
        <p className="help" role="status">
          {changed.length ? '바뀌는 수치: ' + changed.join(', ') : '지금 수치: ' + rules.map((id) => ruleText(id, version.params)).join(' / ')}
        </p>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="work-actions">
          <button>새 버전 만들기</button>
        </div>
      </form>
    </section>
  )
}
// The bar every version must clear. It is set here, once, and shown again beside every result.
export function BarCard({ versions }: { versions: Version[] }) {
  const { bar } = useLab(versions)
  const [draft, setDraft] = useState({ maxDrawdown: String(bar.maxDrawdown), minTrades: String(bar.minTrades), minExcess: String(bar.minExcess), minWinRate: String(bar.minWinRate) })
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const fields: [keyof typeof draft, string, string][] = [
    ['minExcess', '기준 전략 대비 초과 수익 (%p)', '0이면 기준 전략보다 높기만 하면 됩니다.'],
    ['maxDrawdown', '최대 낙폭 한도 (%)', '검증 기간 중 고점에서 가장 많이 빠진 폭입니다.'],
    ['minTrades', '최소 거래 수 (건)', '거래가 적으면 운으로 나온 결과일 수 있습니다.'],
    ['minWinRate', '최소 승률 (%)', '이익으로 끝난 거래의 비율입니다.'],
  ]
  return (
    <section className="card" aria-labelledby="bar-title">
      <h2 id="bar-title">검증 기준</h2>
      <p>아래 네 가지를 모두 넘어야 "통과"입니다. 통과한 버전만 채택하고 계좌에 배정할 수 있고, 매주 같은 기준으로 다시 검증합니다.</p>
      <form
        className="run-form"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          const next = Object.fromEntries(Object.entries(draft).map(([k, v]) => [k, Number(v)])) as { maxDrawdown: number; minTrades: number; minExcess: number; minWinRate: number }
          if (Object.values(draft).some((v) => v.trim() === '' || !Number.isFinite(Number(v)) || Number(v) < 0)) return setError('네 기준을 모두 0 이상의 숫자로 입력하세요.')
          if (next.minWinRate > 100) return setError('최소 승률은 100% 이하로 입력하세요.')
          saveBar(next)
          setError('')
          setMessage('검증 기준을 저장했습니다. 다음 백테스트와 주간 재검증부터 적용합니다.')
        }}
      >
        <div className="run-fields">
          {fields.map(([key, label, help]) => (
            <label key={key} title={help}>
              {label}
              <input
                type="text"
                inputMode="decimal"
                value={draft[key]}
                onChange={(e) => {
                  setDraft({ ...draft, [key]: e.target.value })
                  setError('')
                  setMessage('')
                }}
              />
            </label>
          ))}
        </div>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="work-actions">
          <button>기준 저장</button>
        </div>
      </form>
      <p className="work-status" role="status">
        {message}
      </p>
    </section>
  )
}

// Every pair of the picked rules is tried at once. A pair that holds up on a period it never saw can become a strategy.
export function TrialLab({ params, strategies }: { params: URLSearchParams; strategies: Strategy[] }) {
  const [entries, setEntries] = useState(entryRules.map((r) => r.id))
  const [exits, setExits] = useState(exitRules.map((r) => r.id))
  const [ran, setRan] = useState(false)
  const picked = trials.filter((t) => entries.includes(t.entry) && exits.includes(t.exit)).sort((a, b) => b.chosen - a.chosen)
  const passed = picked.filter((t) => !trialFault(t))
  const pct = (n: number) => (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(n).toFixed(2) + '%'
  const toggle = (list: string[], set: (next: string[]) => void, id: string) => {
    set(list.includes(id) ? list.filter((x) => x !== id) : [...list, id])
    setRan(false)
  }
  return (
    <section className="card" aria-labelledby="trial-title">
      <h2 id="trial-title">규칙 조합 시험</h2>
      <p>진입 규칙과 청산 규칙을 고르면 모든 조합을 한 번에 백테스트합니다. 고른 기간에서 성적이 좋아도 확인 기간에서 손실이면 전략으로 만들 수 없습니다.</p>
      <div className="trial-pick">
        {(
          [
            ['진입 규칙', entryRules, entries, setEntries],
            ['청산 규칙', exitRules, exits, setExits],
          ] as const
        ).map(([legend, rules, list, set]) => (
          <fieldset className="choice-row" key={legend}>
            <legend className="field-caption">{legend}</legend>
            {rules.map((r) => (
              <label key={r.id} title={r.text}>
                <input type="checkbox" checked={list.includes(r.id)} onChange={() => toggle(list, set, r.id)} />
                {r.name}
              </label>
            ))}
          </fieldset>
        ))}
      </div>
      <div className="work-actions">
        <button type="button" className="primary" disabled={!picked.length} onClick={() => setRan(true)}>
          조합 {picked.length}개 시험
        </button>
        <small>
          고른 기간 {trialPeriods.chosen}, 확인 기간 {trialPeriods.confirm}
        </small>
      </div>
      <p className="work-status" role="status">
        {ran && '조합 ' + picked.length + '개 중 ' + passed.length + '개가 두 기간을 모두 통과했습니다.'}
      </p>
      {ran && (
        <DataTable
          grid
          label="규칙 조합 시험 결과"
          title={1}
          columns={[
            { label: '순위', numeric: true, detail: true },
            { label: '진입 규칙' },
            { label: '청산 규칙' },
            { label: '고른 기간', numeric: true, detail: true },
            { label: '확인 기간', numeric: true },
            { label: '최대 낙폭', numeric: true, detail: true },
            { label: '거래 수', numeric: true, detail: true },
            { label: '판정' },
            { label: '전략', end: true, detail: true },
          ]}
          rows={picked.map((t, i) => {
            const fault = trialFault(t)
            const made = strategies.find((s) => s.entry === t.entry && s.exit === t.exit)
            const href = made ? onward('research', 'research', params, { version: made.id + (made.id.startsWith('c-') ? '@1.0' : '') }) : undefined
            return {
              key: t.entry + t.exit,
              cells: [
                i + 1,
                ruleOf(t.entry)!.name,
                ruleOf(t.exit)!.name,
                <span className={signClass(pct(t.chosen))}>{pct(t.chosen)}</span>,
                <span className={signClass(pct(t.confirm))}>{pct(t.confirm)}</span>,
                pct(-t.drawdown),
                t.trades + '건',
                fault ? <Badge tone="bad">{fault}</Badge> : <Badge tone="ok">통과</Badge>,
                made ? (
                  made.id.startsWith('c-') ? (
                    <a className="text-link" href={href}>
                      등록한 전략<span className="visually-hidden"> {made.name}</span>
                    </a>
                  ) : (
                    <span className="muted">{made.name}</span>
                  )
                ) : fault ? (
                  none
                ) : (
                  <button
                    type="button"
                    className="small"
                    onClick={() => {
                      const version = registerTrial(t)
                      location.hash = onward('research', 'result', params, { version }).slice(1)
                    }}
                  >
                    전략으로 등록<span className="visually-hidden"> {ruleOf(t.entry)!.name}와 {ruleOf(t.exit)!.name}</span>
                  </button>
                ),
              ],
            }
          })}
        />
      )}
    </section>
  )
}

export function Research({ params }: { params: URLSearchParams }) {
  const { versions, version, strategy, strategies } = useVersion(params)
  if (!version || !strategy) return missingVersion('research', params, '새 백테스트')
  const test = version.backtest
  const pick = (id: string) => {
    const next = new URLSearchParams(params)
    next.set('version', id)
    location.replace('#/research?' + next)
  }
  return (
    <Sheet screen="research" title="새 백테스트" params={params} caption="전략 버전을 골라 설정을 정하고 실행합니다">
      <section className="card" aria-labelledby="research-version">
        <h2 id="research-version">백테스트할 전략</h2>
        <div className="scope-filters">
          <label>
            전략
            <select value={strategy.id} onChange={(e) => pick(versions.find((v) => v.strategy === e.target.value)!.id)}>
              {strategies.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            버전
            <select value={version.id} onChange={(e) => pick(e.target.value)}>
              {versions
                .filter((v) => v.strategy === strategy.id)
                .map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.label} ({v.status})
                  </option>
                ))}
            </select>
          </label>
        </div>
        <dl className="strategy-rules">
          <div>
            <dt className="buy">진입</dt>
            <dd>{entryText(strategy, version.params)}</dd>
          </div>
          <div>
            <dt className="sell">청산</dt>
            <dd>{exitText(strategy, version.params)}</dd>
          </div>
        </dl>
        <dl className="state-grid plain">
          <div>
            <dt>이 버전의 변경점</dt>
            <dd>{version.change}</dd>
          </div>
          <div>
            <dt>검증 종목</dt>
            <dd>{test.symbol}</dd>
          </div>
          <div>
            <dt>검증 기간</dt>
            <dd>{test.period}</dd>
          </div>
          <div>
            <dt>봉 주기</dt>
            <dd>{test.bar}</dd>
          </div>
          <div>
            <dt>검증 상태</dt>
            <dd>
              <StatusBadge version={version} /> {version.validatedOn && dot(version.validatedOn)}
            </dd>
          </div>
        </dl>
        <RunForm version={version} params={params} />
      </section>
    </Sheet>
  )
}

export function Result({ params }: { params: URLSearchParams }) {
  const { version } = useVersion(params)
  if (!version) return missingVersion('result', params, '백테스트 결과')
  return <ResultBody key={version.id + version.validatedOn + version.status} params={params} version={version} />
}
function ResultBody({ params, version }: { params: URLSearchParams; version: Version }) {
  const { versions, assignments, strategies } = useStrategyData()
  const test = version.backtest
  const name = versionName(versions, version.id)
  const { bar, executions } = useLab(versions)
  const history = executions.filter((e) => e.version === version.id)
  const latest = history.at(-1)
  const strategy = strategies.find((st) => st.id === version.strategy)
  const [verdict, setVerdict] = useState<Verdict | ''>(version.verdict)
  const [reason, setReason] = useState(version.reason)
  // A reason the investor typed stays when the choice changes. Only the stored reason of another choice is dropped.
  const [typed, setTyped] = useState(false)
  const [error, setError] = useState<{ field: 'verdict' | 'reason'; text: string } | null>(null)
  const [message, setMessage] = useState('')
  const reasonField = useRef<HTMLTextAreaElement>(null)
  const firstChoice = useRef<HTMLInputElement>(null)
  if (version.status === '미검증')
    return (
      <NotFound screen="result" params={params} title="백테스트 결과" text={name + '은 아직 백테스트를 실행하지 않았습니다. 새 백테스트에서 실행하면 결과가 여기에 나옵니다.'} to={'#/research?version=' + version.id} label="새 백테스트" />
    )
  const passed = version.status === '통과'
  const pending = assignments.filter((a) => a.version === version.id).length
  const metrics: [string, string, string][] = [
    ['순수익률 (비용 차감)', test.netReturn, signClass(test.netReturn)],
    ['기준 전략 수익률', test.baseline, signClass(test.baseline)],
    ['최대 낙폭', test.drawdown, signClass(test.drawdown)],
    ['청산 완료 거래', test.trades + '건', ''],
  ]
  return (
    <Frame screen="result" title="백테스트 결과" params={params}>
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="result-version">
          <h2 id="result-version">
            {name} <StatusBadge version={version} />
          </h2>
          <p>
            {test.symbol}, {test.period}, {test.bar}봉. 검증일 {dot(version.validatedOn)}
          </p>
          <dl className="state-grid quad">
            {metrics.map(([label, value, tone]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd className={tone}>{value}</dd>
              </div>
            ))}
          </dl>
          <DataTable
            compact
            grid
            label="검증 기준"
            columns={[{ label: '검증 기준' }, { label: '통과 조건', wide: true }, { label: '측정값', numeric: true }, { label: '판정' }]}
            rows={(latest ? judge(latest, bar).rows : test.criteria).map((c) => ({
              key: c.label,
              cells: [c.label, c.threshold, <span className={signClass(c.value)}>{c.value}</span>, <Badge tone={c.pass ? 'ok' : 'bad'}>{c.pass ? '통과' : '미달'}</Badge>],
            }))}
          />
        </section>
        <section className="card" aria-labelledby="verdict-title">
          <h2 id="verdict-title">채택 결정</h2>
          <p id="verdict-help">
            {passed
              ? '검증을 통과했습니다. 채택한 버전만 자동매매에 배정할 수 있습니다.'
              : '검증 기준에 미달해 채택할 수 없습니다. 보류하거나 기각한 사유를 남기세요.'}
          </p>
          <form
            className="work-form"
            noValidate
            onSubmit={(event) => {
              event.preventDefault()
              if (!verdict) {
                setError({ field: 'verdict', text: '채택, 보류, 기각 중 하나를 선택하세요.' })
                return firstChoice.current?.focus()
              }
              if (!reason.trim()) {
                setError({ field: 'reason', text: '결정 사유를 입력하세요.' })
                return reasonField.current?.focus()
              }
              recordVerdict(version, verdict, reason.trim())
              setError(null)
              setMessage('결정을 저장했습니다. ' + name + ', ' + verdict)
            }}
          >
            <fieldset className="choice-row" aria-describedby="verdict-help verdict-error">
              <legend className="field-caption">결정 (필수)</legend>
              {(['채택', '보류', '기각'] as const).map((v, i) => (
                <label key={v} className={v === '채택' && !passed ? 'disabled' : undefined}>
                  <input
                    ref={i === (passed ? 0 : 1) ? firstChoice : undefined}
                    type="radio"
                    name="verdict"
                    value={v}
                    checked={verdict === v}
                    disabled={v === '채택' && !passed}
                    onChange={() => {
                      setVerdict(v)
                      if (!typed) setReason(v === version.verdict ? version.reason : '')
                      setError(null)
                      setMessage('')
                    }}
                  />
                  {v}
                </label>
              ))}
            </fieldset>
            {error?.field === 'verdict' && (
              <p id="verdict-error" className="field-error" role="alert">
                {error.text}
              </p>
            )}
            {pending > 0 && verdict && verdict !== '채택' && (
              <p className="notice warn">승인한 배정 {pending}건이 이 버전을 씁니다. {verdict === '보류' ? '보류로' : '기각으로'} 저장하면 그 배정은 자동으로 멈추고 주문을 보내지 않습니다.</p>
            )}
            <label>
              결정 사유 (필수)
              <textarea
                ref={reasonField}
                rows={3}
                value={reason}
                aria-invalid={error?.field === 'reason'}
                aria-describedby="reason-error"
                onChange={(e) => {
                  setReason(e.target.value)
                  setTyped(true)
                  setError(null)
                  setMessage('')
                }}
              />
            </label>
            {error?.field === 'reason' && (
              <p id="reason-error" className="field-error" role="alert">
                {error.text}
              </p>
            )}
            <div className="work-actions">
              <button className="primary">결정 저장</button>
            </div>
          </form>
          <p className="work-status" role="status">
            {message}
          </p>
          <div className="next-step">
            <h3>다음 단계</h3>
            {assignable(version) && verdict === version.verdict ? (
              <div className="work-actions">
                <a href={onward('result', 'assignment', params, { version: version.id })}>자동매매 운용에서 종목 배정</a>
              </div>
            ) : (
              <p className="muted">종목 배정은 아직 할 수 없습니다. {assignable(version) ? '바꾼 결정을 저장하지 않았습니다.' : blockedReason(version)}</p>
            )}
          </div>
        </section>
      </div>
      {latest && <Analysis latest={latest} history={history} strategy={strategy} />}
    </Frame>
  )
}

function useRun(params: URLSearchParams) {
  const data = useStrategyData()
  const run = runs.find((r) => r.id === params.get('run'))
  return run ? { ...data, run, item: stock(run.code)!, account: accounts.find((a) => a.name === run.account)! } : null
}
const missingRun = (screen: string, params: URLSearchParams, title: string) => (
  <NotFound screen={screen} params={params} title={title} text="회차를 찾을 수 없습니다. 회차 실행 이력에서 회차를 선택하세요." to="#/log" label="회차 실행 이력" />
)
const sessionTitle = (name: string, session: string) => name + ', 11월 27일 ' + session + ' 회차'
function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="work-facts">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  )
}

const pct = (n: number) => (n > 0 ? '+' : n < 0 ? '−' : '') + Math.abs(n).toFixed(2) + '%'
// Everything behind the verdict of a run: how it earned, each trade, the real account beside it, and earlier runs.
function Analysis({ latest, history, strategy }: { latest: Execution; history: Execution[]; strategy?: Strategy }) {
  const entry = strategy?.entry ? ruleOf(strategy.entry) : undefined
  const exit = strategy ? ruleOf(strategy.exit) : undefined
  const reasons = strategy?.exit === 'target' ? ['목표가 익절', '손절선 이탈'] : strategy?.exit === 'maexit' ? ['이동평균 이탈', '이동평균 이탈'] : ['14:50 시간 청산', '14:50 시간 청산']
  const trades = tradesOf(latest, reasons, entry ? [entry.name + ' 조건', '거래 가능 시간', '계좌 한도 안'] : ['보유 수량 있음'])
  const curve = curveOf(latest)
  const live = liveOf(latest.version, latest)
  const dialog = useRef<HTMLDialogElement>(null)
  const [shown, setShown] = useState<Trade | null>(null)
  const others = history.filter((e) => e.id !== latest.id)
  const [against, setAgainst] = useState(others.at(-1)?.id ?? '')
  const other = others.find((e) => e.id === against)
  const diagnosis = strategy?.entry ? diagnosisOf(strategy.entry) : undefined
  const all = [...curve.strategy, ...curve.baseline]
  const high = Math.max(...all, 0.5)
  const low = Math.min(...all, -0.5)
  const x = (i: number) => 56 + (i * 526) / (curve.strategy.length - 1)
  const y = (v: number) => 22 + ((high - v) / (high - low)) * 106
  const deep = Math.min(...curve.drawdown)
  return (
    <>
      <section className="card" aria-labelledby="metrics-title">
        <h2 id="metrics-title">
          성과 지표 <small>{latest.settings.start.replaceAll('-', '.')} ~ {latest.settings.end.replaceAll('-', '.')}, {latest.settings.bar}봉, 거래 비용 {latest.settings.cost}%, {latest.settings.fill} 체결</small>
        </h2>
        <dl className="state-grid">
          {(
            [
              ['승률', latest.winRate + '%', ''],
              ['거래당 평균 수익', pct(latest.average), signClass(pct(latest.average))],
              ['손익비', latest.profitFactor.toFixed(2), ''],
              ['거래 수', latest.trades + '건', ''],
              ['거래한 종목', latest.symbols + '종목', ''],
            ] as const
          ).map(([label, value, tone]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd className={tone}>{value}</dd>
            </div>
          ))}
        </dl>
      </section>
      <section className="card" aria-labelledby="curve-title">
        <h2 id="curve-title">자산 곡선과 낙폭</h2>
        <svg className="curve" viewBox="0 0 600 190" role="img" aria-label={'검증 기간의 자산 곡선. 전략 ' + pct(latest.net) + ', 기준 전략 ' + pct(latest.base) + ', 최대 낙폭 ' + pct(deep)}>
          {[high, 0, low].filter(v => v === 0 || Math.abs(y(v) - y(0)) >= 14).map(v => <text key={v} x="48" y={y(v) + 4} textAnchor="end" className="curve-label">{pct(v)}</text>)}
          <line x1="56" x2="592" y1={y(0)} y2={y(0)} className="curve-zero" />
          <LinePath data={curve.baseline} x={(_, i) => x(i)} y={y} className="curve-base" />
          <LinePath data={curve.strategy} x={(_, i) => x(i)} y={y} className="curve-main" />
          {curve.drawdown.map((d, i) => (d < 0 ? <Bar key={i} x={x(i) - 10} y="140" width="20" height={Math.min(40, (-d / Math.max(-deep, 0.01)) * 40)} className="curve-dd" /> : null))}
          <text x="8" y="10" className="curve-label main">
            전략 {pct(latest.net)}
          </text>
          <text x="110" y="10" className="curve-label">
            기준 전략 {pct(latest.base)} (점선)
          </text>
          <text x="8" y="186" className="curve-label">
            낙폭, 가장 깊은 곳 {pct(deep)}
          </text>
          <ChartBands labels={curve.strategy.map((v, i) => (i + 1) + '번째 시점\n전략 ' + pct(v) + '\n기준 전략 ' + pct(curve.baseline[i]) + '\n낙폭 ' + pct(curve.drawdown[i]))} start={56} end={582} height={190} />
        </svg>
      </section>
      <section className="card" aria-labelledby="trades-title">
        <h2 id="trades-title">
          거래 목록 <small>{trades.length}건</small>
        </h2>
        <DataTable
          grid
          label="백테스트 거래 목록"
          columns={[
            { label: '종목' },
            { label: '매수 시각', detail: true },
            { label: '매수가', numeric: true, detail: true },
            { label: '매도 시각', detail: true },
            { label: '매도가', numeric: true, detail: true },
            { label: '매도 사유' },
            { label: '손익', numeric: true },
            { label: '근거', end: true },
          ]}
          rows={trades.map((t) => ({
            key: t.id,
            cells: [
              t.name,
              t.inAt,
              won(t.inPrice),
              t.outAt,
              won(t.outPrice),
              t.reason,
              <span className={t.profit > 0 ? 'buy' : t.profit < 0 ? 'sell' : undefined}>{(t.profit > 0 ? '+' : '') + won(t.profit)}</span>,
              <button
                type="button"
                className="small"
                onClick={() => {
                  setShown(t)
                  dialog.current?.showModal()
                }}
              >
                근거<span className="visually-hidden"> {t.name} {t.inAt}</span>
              </button>,
            ],
          }))}
        />
      </section>
      <dialog ref={dialog} aria-labelledby="trade-title">
        {shown && (
          <>
            <h2 id="trade-title">
              {shown.name} {shown.inAt} 매수의 근거
            </h2>
            <dl className="work-facts">
              {shown.checks.map(([label, value, ok]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>
                    {value} <Badge tone={ok ? 'ok' : 'bad'}>{ok ? '충족' : '미충족'}</Badge>
                  </dd>
                </div>
              ))}
              <div>
                <dt>매수</dt>
                <dd>
                  {won(shown.inPrice)}, {shown.quantity}주
                </dd>
              </div>
              <div>
                <dt>매도</dt>
                <dd>
                  {shown.outAt}, {won(shown.outPrice)}, {shown.reason}
                </dd>
              </div>
              {exit && (
                <div>
                  <dt>청산 규칙</dt>
                  <dd>{exit.text}</dd>
                </div>
              )}
            </dl>
            <div className="work-actions">
              <button type="button" autoFocus onClick={() => dialog.current?.close()}>
                닫기
              </button>
            </div>
          </>
        )}
      </dialog>
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="live-title">
          <h2 id="live-title">실계좌 성과와 비교</h2>
          {live.count ? (
            <>
              <dl className="work-facts">
                <div>
                  <dt>실계좌 체결</dt>
                  <dd>{live.count}건</dd>
                </div>
                <div>
                  <dt>판단 가격 대비 체결가 차이</dt>
                  <dd className={live.slip > 0 ? 'sell' : undefined}>{pct(live.slip)} (불리한 쪽이 +)</dd>
                </div>
                <div>
                  <dt>실현손익</dt>
                  <dd className={live.realized > 0 ? 'buy' : live.realized < 0 ? 'sell' : undefined}>{(live.realized > 0 ? '+' : '') + won(live.realized)}</dd>
                </div>
                <div>
                  <dt>백테스트의 거래당 평균 수익</dt>
                  <dd>{pct(live.expected)}</dd>
                </div>
              </dl>
              <p className="help">실계좌 체결이 {live.count}건이라 아직 백테스트와 견주기에는 적습니다. 체결가 차이가 계속 불리하면 거래 비용 가정을 올려 다시 검증하세요.</p>
            </>
          ) : (
            <p className="muted">이 버전으로 실계좌에서 체결한 기록이 아직 없습니다.</p>
          )}
        </section>
        <section className="card" aria-labelledby="history-title">
          <h2 id="history-title">
            검증 이력 <small>{history.length}회</small>
          </h2>
          <DataTable
            compact
            grid
            label="검증 이력"
            columns={[{ label: '실행일' }, { label: '목적', detail: true }, { label: '순수익률', numeric: true }, { label: '직전 대비', numeric: true, detail: true }, { label: '최대 낙폭', numeric: true, detail: true }, { label: '판정' }]}
            rows={[...history].reverse().map((e, i, list) => {
              const before = list[i + 1]
              return {
                key: e.id,
                tone: i === 0 ? ('saved' as const) : undefined,
                cells: [
                  e.day.replaceAll('-', '.'),
                  e.purpose,
                  <span className={signClass(pct(e.net))}>{pct(e.net)}</span>,
                  before ? pct(Math.round((e.net - before.net) * 100) / 100) + 'p' : none,
                  pct(-e.drawdown),
                  <Badge tone={e.passed ? 'ok' : 'bad'}>{e.passed ? '통과' : '미달'}</Badge>,
                ],
              }
            })}
          />
          <p className="help">매주 같은 기준으로 다시 검증합니다. 다음 검증에서 미달하면 이 버전의 배정은 자동으로 멈춥니다.</p>
        </section>
      </div>
      {other && (
        <section className="card" aria-labelledby="compare-title">
          <div className="section-head">
            <h2 id="compare-title">이전 실행과 비교</h2>
            <label className="card-scope">
              <span className="visually-hidden">비교할 실행</span>
              <select value={against} onChange={(e) => setAgainst(e.target.value)}>
                {[...others].reverse().map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.day.replaceAll('-', '.')} {e.purpose}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <DataTable
            compact
            grid
            label="이전 실행과 비교"
            columns={[{ label: '항목' }, { label: '이전 실행', numeric: true }, { label: '이번 실행', numeric: true }, { label: '차이', numeric: true }]}
            rows={(
              [
                ['순수익률', other.net, latest.net, '%'],
                ['최대 낙폭', other.drawdown, latest.drawdown, '%'],
                ['승률', other.winRate, latest.winRate, '%'],
                ['손익비', other.profitFactor, latest.profitFactor, ''],
                ['거래 비용', other.settings.cost, latest.settings.cost, '%'],
              ] as const
            ).map(([label, before, now, unit]) => ({
              key: label,
              tone: before !== now ? ('diff' as const) : undefined,
              cells: [label, before + unit, now + unit, before === now ? '같음' : (now > before ? '+' : '−') + Math.abs(Math.round((now - before) * 100) / 100) + (unit === '%' ? '%p' : '')],
            }))}
          />
          <p className="help">
            {other.settings.fill !== latest.settings.fill || other.settings.cost !== latest.settings.cost || other.settings.end !== latest.settings.end
              ? '두 실행의 설정이 다릅니다. 기간 ' + other.settings.end.replaceAll('-', '.') + '까지와 ' + latest.settings.end.replaceAll('-', '.') + '까지, 체결 가정 ' + other.settings.fill + '와 ' + latest.settings.fill + '. 설정이 같은 실행끼리만 전략의 차이로 읽으세요.'
              : '두 실행의 설정이 같습니다.'}
          </p>
        </section>
      )}
      {diagnosis && entry && (
        <section className="card" aria-labelledby="diagnosis-title">
          <h2 id="diagnosis-title">
            진입 규칙 진단 <small>{entry.name}</small>
          </h2>
          <p>진입 규칙의 신호가 강한 종목일수록 이후 수익이 높은지 봅니다. 다섯 묶음의 수익이 오른쪽으로 갈수록 커져야 규칙이 종목을 가려낸다고 볼 수 있습니다.</p>
          <div className="fifths" role="img" aria-label={'신호 세기 다섯 묶음의 이후 수익률: ' + diagnosis.fifths.map((v) => pct(v)).join(', ')}>
            {diagnosis.fifths.map((v, i) => (
              <div key={i} {...chartValue((i + 1) + '번째 신호 묶음 수익률 ' + pct(v))}>
                <span className={v >= 0 ? 'buy' : 'sell'} style={{ height: Math.max(4, Math.abs(v) * 60) + 'px' }} />
                <small>{pct(v)}</small>
                <small>{i === 0 ? '가장 약함' : i === 4 ? '가장 강함' : i + 1 + '번째'}</small>
              </div>
            ))}
          </div>
          <dl className="work-facts">
            <div>
              <dt>순위 상관 (신호 순위와 이후 수익 순위)</dt>
              <dd>{diagnosis.ic.toFixed(2)}</dd>
            </div>
            <div>
              <dt>회전율 (하루에 바뀌는 상위 종목)</dt>
              <dd>{diagnosis.turnover}%</dd>
            </div>
          </dl>
        </section>
      )}
    </>
  )
}

export function Decision({ params }: { params: URLSearchParams }) {
  const found = useRun(params)
  if (!found) return missingRun('decision', params, '회차 판단 기록')
  const { run, item, account, versions } = found
  return (
    <Frame screen="decision" title="회차 판단 기록" params={params}>
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="decision-title">
          <h2 id="decision-title">{sessionTitle(item.name, run.session)}</h2>
          <div className="work-metric">
            <small>AI 결정 수량</small>
            <strong>
              <SideMark side={run.side} /> {run.quantity}주
            </strong>
          </div>
          <Facts
            items={[
              ['계좌', account.label],
              ['전략과 버전', versionName(versions, run.version)],
              ['시작 회차', run.session],
              ['판단 시각', run.decidedAt],
              ['기준가', won(run.basePrice)],
              ['예상 금액', won(run.basePrice * run.quantity)],
              ['주문 결과', run.result],
            ]}
          />
        </section>
        <section className="card" aria-labelledby="evidence-title">
          <h2 id="evidence-title">판단 근거</h2>
          <Facts items={[...run.evidence, ['당시 종목 배정액', won(run.allocated)]]} />
          <div className="work-actions">
            <a href={orderLink('decision', params, run.order)}>주문 상세</a>
            <a href={onward('decision', 'replay', params, { run: run.id })}>전략 연구에서 회차 재생</a>
          </div>
        </section>
      </div>
    </Frame>
  )
}

export function Replay({ params }: { params: URLSearchParams }) {
  const found = useRun(params)
  if (!found) return missingRun('replay', params, '회차 재생')
  const { run, item, account, versions } = found
  const fromDecision = backLink('replay', params)?.[0].startsWith('#/decision')
  return (
    <Frame screen="replay" title="회차 재생" params={params}>
      <div className="card-row work-panels">
        <section className="card" aria-labelledby="replay-origin">
          <h2 id="replay-origin">
            {sessionTitle(item.name, run.session)} <Badge tone="none">실계좌 기록</Badge>
          </h2>
          <div className="work-metric">
            <small>실제 체결</small>
            <strong>
              <SideMark side={run.side} /> {run.quantity}주
            </strong>
          </div>
          <Facts
            items={[
              ['계좌', account.label],
              ['적용 버전', versionName(versions, run.version)],
              ['판단 시각', run.decidedAt],
              ['기준가', won(run.basePrice)],
            ]}
          />
          {!fromDecision && (
            <div className="work-actions">
              <a href={onward('replay', 'decision', params, { run: run.id })}>회차 판단 기록</a>
            </div>
          )}
        </section>
        <section className="card" aria-labelledby="replay-input">
          <h2 id="replay-input">
            재생 자료 <Badge tone={run.replay.ready ? 'ok' : 'bad'}>{run.replay.ready ? '재생 가능' : '재생 불가'}</Badge>
          </h2>
          <p>당시 저장한 후보 순위, 분봉, AI 응답과 계좌 한도로 신호와 수량, 체결을 다시 계산합니다. 새 주문은 보내지 않습니다.</p>
          <Facts
            items={[
              ['후보 순위', run.replay.ready ? '확보' : '없음'],
              ['분봉', '확보'],
              ['판단과 체결 기록', '확보'],
            ]}
          />
          {run.replay.ready ? (
            <div className="work-actions">
              <a className="primary" href={onward('replay', 'compare', params, { run: run.id })}>
                재생하고 실전과 비교
              </a>
            </div>
          ) : (
            <p className="notice">{run.replay.missing}</p>
          )}
        </section>
      </div>
    </Frame>
  )
}

export function Compare({ params }: { params: URLSearchParams }) {
  const found = useRun(params)
  if (!found) return missingRun('compare', params, '실전과 재생 비교')
  const { run, item } = found
  if (!run.replay.ready)
    return (
      <NotFound screen="compare" params={params} title="실전과 재생 비교" text={sessionTitle(item.name, run.session) + '는 비교할 수 없습니다. ' + run.replay.missing} to={'#/replay?run=' + run.id} label="회차 재생" />
    )
  const first = run.replay.rows.findIndex(([, actual, replayed]) => actual !== replayed)
  const value = (text: string) => (/^[▲▼]/.test(text) ? <SideMark side={text.includes('매수') ? '매수' : '매도'} /> : text)
  return (
    <Frame screen="compare" title="실전과 재생 비교" params={params}>
      <section className="card" aria-labelledby="compare-title">
        <h2 id="compare-title">
          {sessionTitle(item.name, run.session)} <Badge tone={first < 0 ? 'ok' : 'bad'}>{first < 0 ? '모든 항목 일치' : '첫 불일치: ' + run.replay.rows[first][0]}</Badge>
        </h2>
        <p>{first < 0 ? '재생 결과가 실전 기록과 같습니다.' : run.replay.rows[first][0] + '부터 달라졌습니다. 그 앞의 항목은 실전과 같습니다.'}</p>
        <DataTable
          compact
          grid
          label="실전과 재생 비교"
          columns={[{ label: '비교 항목' }, { label: '실전 기록', numeric: true }, { label: '재생 결과', numeric: true }, { label: '판정' }]}
          rows={run.replay.rows.map(([label, actual, replayed], i) => ({
            key: label,
            tone: actual !== replayed ? ('diff' as const) : undefined,
            cells: [label, value(actual), value(replayed), <Badge tone={actual === replayed ? 'ok' : 'bad'}>{actual === replayed ? '일치' : i === first ? '첫 불일치' : '불일치'}</Badge>],
          }))}
        />
        <div className="work-actions">
          <a href={orderLink('compare', params, run.order)}>주문 상세</a>
        </div>
      </section>
    </Frame>
  )
}

// Watch groups: the investor makes groups, names them and fills them. An assignment trades one group.
export function Watch({ params }: { params: URLSearchParams }) {
  const groups = groupsOf(useWorkspaceValues())
  const current = groups.find((g) => g.id === params.get('group')) ?? groups[0]
  return <WatchGroup key={current.id} params={params} groups={groups} current={current} />
}
function WatchGroup({ params, groups, current }: { params: URLSearchParams; groups: StockGroup[]; current: StockGroup }) {
  const codes = current.codes
  const [query, setQuery] = useState('')
  const candidates = stocks.filter((s) => !codes.includes(s.code))
  const [message, setMessage] = useState('')
  const [undo, setUndo] = useState<string[][]>([])
  const status = useRef<HTMLParagraphElement>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const text = query.trim().toLowerCase()
  const rows = codes.flatMap((code) => {
    const s = stock(code)
    return s && (s.name.toLowerCase().includes(text) || s.code.includes(text)) ? [s] : []
  })
  const save = (next: string[]) => saveGroups(groups.map((g) => (g.id === current.id ? { ...g, codes: next } : g)))
  function announce(text: string, history: string[][]) {
    setMessage(text)
    setUndo(history)
    // Move focus to the message so the keyboard user lands next to the undo button.
    requestAnimationFrame(() => status.current?.focus())
  }
  const { assignments } = useStrategyData()
  const users = assignments.filter((a) => a.code === current.id).length
  const held = new Set(portfolioFor('').holdings.map((h) => h.code))
  const taken = (name: string) => groups.some((g) => g.name === name)
  const open = (id: string) => '#/watch?' + new URLSearchParams({ group: id })
  const adder = useRef<HTMLDialogElement>(null)
  const namer = useRef<HTMLDialogElement>(null)
  const [picked, setPicked] = useState<string[]>([])
  const [find, setFind] = useState('')
  const [naming, setNaming] = useState({ name: '', error: '' })
  const [removing, setRemoving] = useState<StockGroup | null>(null)
  const offered = candidates.filter((c) => (c.name + c.code).toLowerCase().includes(find.trim().toLowerCase()))
  const room = feedLimit - codes.length
  return (
    <Frame screen="watch" title="관심종목" params={params} caption={'종가 기준일 ' + sampleDate.replaceAll('-', '.')}>
      <div className="watch-layout">
        <section className="card watch-groups" aria-labelledby="watch-groups">
          <div className="list-head">
            <h2 id="watch-groups">관심 그룹</h2>
            <button
              type="button"
              onClick={() => {
                setNaming({ name: '', error: '' })
                namer.current?.showModal()
              }}
            >
              <span className="plus" aria-hidden="true">+</span>그룹 추가
            </button>
          </div>
          {/* What is done to a group sits on the row of that group: open it, or delete it. */}
          <ul className="group-list">
            {groups.map((g) => {
              const inUse = assignments.filter((a) => a.code === g.id).length
              return (
                <li key={g.id} className={g.id === current.id ? 'current' : undefined}>
                  <a href={open(g.id)} aria-current={g.id === current.id ? 'true' : undefined}>
                    <span>{g.name}</span> <small>{g.codes.length}</small>
                  </a>
                  {groups.length > 1 && (
                    <button
                      type="button"
                      className="quiet"
                      aria-label={g.name + ' 그룹 삭제'}
                      title="그룹 삭제"
                      onClick={() => {
                        if (inUse) return announce('전략 배정 ' + inUse + '건이 ' + g.name + ' 그룹을 쓰고 있어 삭제할 수 없습니다. 배정의 대상 그룹을 먼저 바꾸세요.', [])
                        setRemoving(g)
                        dialog.current?.showModal()
                      }}
                    >
                      <span aria-hidden="true">×</span>
                    </button>
                  )}
                </li>
              )
            })}
          </ul>
        </section>
        <section className="card" aria-labelledby="watch-list">
          {/* The stocks belong to the open group, so adding a stock sits right beside the name of that group. */}
          <div className="list-head">
            <h2 id="watch-list">
              {current.name}{' '}
              <small>
                {codes.length}종목
              </small>
            </h2>
            <button
              type="button"
              className="primary"
              disabled={!candidates.length}
              onClick={() => {
                setPicked([])
                setFind('')
                adder.current?.showModal()
              }}
            >
              <span className="plus" aria-hidden="true">+</span>종목 추가
            </button>
          </div>
          {codes.length > 0 && (
            <div className="work-search">
              <SearchField value={query} onSearch={setQuery} />
            </div>
          )}
          <div className="status-row">
          <p className="work-status" role="status" tabIndex={-1} ref={status}>
            {message}
          </p>
          {undo.length > 0 && (
            <button
              type="button"
              onClick={() => {
                save(undo.at(-1)!)
                announce('삭제를 되돌렸습니다.' + (undo.length > 1 ? ' 되돌릴 삭제가 ' + (undo.length - 1) + '건 더 있습니다.' : ''), undo.slice(0, -1))
              }}
            >
              되돌리기
            </button>
          )}
        </div>
        {!codes.length ? (
          <div className="empty-state">
            <p>이 그룹에 종목이 없습니다. 위에서 종목을 골라 추가하세요.</p>
          </div>
        ) : !rows.length ? (
          <div className="empty-state">
            <p>검색어에 맞는 종목이 없습니다.</p>
            <button
              type="button"
              onClick={() => {
                setQuery('')
                document.querySelector<HTMLInputElement>('.work-search input')?.focus()
              }}
            >
              검색어 지우기
            </button>
          </div>
        ) : (
          <DataTable
            grid
            label={current.name + ' 종목'}
            columns={[
              { label: '종목' },
              { label: '5일 추이', detail: true },
              { label: '종가', numeric: true },
              { label: '전일 대비', numeric: true },
              { label: '보유', detail: true },
              { label: 'AI 리포트', detail: true },
              { label: '관리', end: true },
            ]}
            rows={rows.map((s) => {
              const change = (s.change > 0 ? '+' : s.change < 0 ? '−' : '') + Math.abs(s.change).toFixed(2) + '%'
              return {
                key: s.code,
                cells: [
                  <>
                    <strong>{s.name}</strong>
                    <small>{s.code}</small>
                  </>,
                  <Spark code={s.code} change={s.change} />,
                  won(s.price),
                  <span className={signClass(change)}>{change}</span>,
                  held.has(s.code) ? <Badge tone="none">보유 중</Badge> : none,
                  s.code === '000660' ? (
                    <a className="text-link" href="#/market?from=watch">
                      종목 분석 리포트<span className="visually-hidden"> {s.name}</span>
                    </a>
                  ) : (
                    none
                  ),
                  <button
                    type="button"
                    className="small"
                    onClick={() => {
                      save(codes.filter((c) => c !== s.code))
                      announce(current.name + '에서 삭제했습니다. ' + s.name, [...undo, codes])
                    }}
                  >
                    삭제<span className="visually-hidden"> {s.name}</span>
                  </button>,
                ],
              }
            })}
          />
        )}
        {users > 0 && (
          <p className="help">
            전략 배정 {users}건이 이 그룹의 종목으로 운용합니다.{' '}
            <a className="text-link" href="#/assign">
              전략 배정
            </a>
          </p>
        )}
      </section>
      </div>
      <dialog ref={adder} aria-labelledby="stock-add-title" className="stock-add">
        <h2 id="stock-add-title">{current.name}에 종목 추가</h2>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (!picked.length) return
            save([...codes, ...picked])
            setQuery('')
            adder.current?.close()
            announce(current.name + '에 추가했습니다. ' + picked.map((c) => stock(c)?.name).join(', '), [])
          }}
        >
          <label>
            추가할 종목 검색
            <input type="search" value={find} placeholder="종목명 또는 코드" onChange={(e) => setFind(e.target.value)} />
          </label>
          <fieldset className="stock-options">
            <legend className="visually-hidden">추가할 종목</legend>
            {offered.map((c) => (
              <label key={c.code}>
                <input
                  type="checkbox"
                  checked={picked.includes(c.code)}
                  disabled={!picked.includes(c.code) && picked.length >= room}
                  onChange={(e) => setPicked(e.target.checked ? [...picked, c.code] : picked.filter((x) => x !== c.code))}
                />
                <span>{c.name}</span>
                <small>{c.code}</small>
                <small className="numeric">{won(c.price)}</small>
              </label>
            ))}
            {!offered.length && <p className="muted">검색어에 맞는 종목이 없습니다.</p>}
          </fieldset>
          <p className="help">이미 이 그룹에 있는 종목은 나오지 않습니다. 앞으로 {room}종목을 더 넣을 수 있습니다.</p>
          <div className="work-actions">
            <button type="button" onClick={() => adder.current?.close()}>
              취소
            </button>
            <button className="primary" disabled={!picked.length}>
              {picked.length ? picked.length + '종목 추가' : '종목을 고르세요'}
            </button>
          </div>
        </form>
      </dialog>
      <dialog ref={namer} aria-labelledby="group-name-title">
        <h2 id="group-name-title">관심 그룹 추가</h2>
        <form
          className="work-form"
          noValidate
          onSubmit={(e) => {
            e.preventDefault()
            const name = naming.name.trim()
            if (!name) return setNaming({ ...naming, error: '그룹의 이름을 입력하세요.' })
            if (taken(name)) return setNaming({ ...naming, error: '같은 이름의 그룹이 이미 있습니다.' })
            namer.current?.close()
            const id = 'g-' + crypto.randomUUID().slice(0, 8)
            saveGroups([...groups, { id, name, codes: [] }])
            location.hash = open(id).slice(1)
          }}
        >
          <label>
            그룹 이름
            <input type="text" autoFocus value={naming.name} maxLength={20} aria-invalid={!!naming.error} aria-describedby={naming.error ? 'group-name-error' : undefined} onChange={(e) => setNaming({ ...naming, name: e.target.value, error: '' })} />
          </label>
          {naming.error && (
            <p id="group-name-error" className="field-error" role="alert">
              {naming.error}
            </p>
          )}
          <div className="work-actions">
            <button type="button" onClick={() => namer.current?.close()}>
              취소
            </button>
            <button className="primary">그룹 만들기</button>
          </div>
        </form>
      </dialog>
      <dialog ref={dialog} aria-labelledby="group-remove-title">
        <h2 id="group-remove-title">{removing?.name} 그룹 삭제</h2>
        <p>그룹과 그 안의 종목 {removing?.codes.length}개 목록을 삭제합니다. 종목 자체나 보유 내역은 바뀌지 않습니다.</p>
        <div className="work-actions">
          <button type="button" autoFocus onClick={() => dialog.current?.close()}>
            취소
          </button>
          <button
            type="button"
            className="danger-fill"
            onClick={() => {
              saveGroups(groups.filter((g) => g.id !== removing?.id))
              dialog.current?.close()
              if (removing?.id === current.id) location.hash = '/watch'
              else announce(removing?.name + ' 그룹을 삭제했습니다.', [])
            }}
          >
            그룹 삭제
          </button>
        </div>
      </dialog>
    </Frame>
  )
}
// Five closes ending at today's change. The example data has one close per stock, so the earlier days are drawn from its code.
function Spark({ code, change }: { code: string; change: number }) {
  const seed = [...code].reduce((sum, ch) => sum + ch.charCodeAt(0), 0)
  const steps = [0, 1, 2, 3].map((i) => (((seed * (i + 3)) % 7) - 3) / 2)
  const closes = [...steps.map((_, i) => steps.slice(0, i + 1).reduce((a, b) => a + b, 0)), 0]
  closes[4] = closes[3] + change * 2
  const low = Math.min(...closes)
  const span = Math.max(...closes) - low || 1
  return (
    <svg className={'spark ' + (change > 0 ? 'buy' : change < 0 ? 'sell' : '')} viewBox="0 0 68 20" role="img" aria-label={'최근 5일 ' + (change > 0 ? '상승' : change < 0 ? '하락' : '보합') + ' 마감'}>
      <LinePath data={closes} x={(_, i) => i * 16 + 2} y={c => 18 - (c - low) / span * 16} />
      <ChartBands labels={closes.map((c, i) => (i + 1) + '번째 날 예시 추이 값 ' + c.toFixed(2))} start={2} end={66} height={20} />
    </svg>
  )
}
