import { useLayoutEffect, useRef, useState } from 'react'
import { destination, pages, strategyParents, strategyBranches, strategyLocation, logSection } from './catalog'
import type { Action, Block, Row } from './types'
import { saveValues, useWorkspaceState } from './state'
import { TradeRecord } from './TradeRecord'
import { GoalEditor, LimitEditor, WatchEditor, watchUniverse } from './PageControls'
import { portfolioFor } from '../portfolioData'
import { sampleDate, won } from '../orders'
import { SearchField } from '../SearchField'

function pageTabs(key: string): string[][][] {
  const suffix = key.endsWith('2') ? '2' : ''
  const accts = (base: string) => [
    [base, '키움증권'],
    [base + '2', '한국투자증권'],
  ]
  if (['account', 'account2'].includes(key)) return [accts('account')]
  if (/^(settings|ai|alerts|cred|confirm|limits)2?$/.test(key)) {
    const all = [
      ['settings' + suffix, '계좌 운용'],
      ['ai' + suffix, 'AI와 목표'],
      ['alerts' + suffix, '알림'],
    ]
    return /^(settings|alerts)2?$/.test(key) ? [all, accts(key.replace(/2$/, ''))] : [all]
  }
  if (['log', 'audit', 'auditDetails', 'decision', 'sellDecision'].includes(key)) return [logSection.links]
  return []
}
function amountColumn(label: string) {
  return /금액|평가액|수량|현재가|배정액|실현손익/.test(label)
}
function color(text: string) {
  return /^(▲|\+[\d,.]+[원%])/.test(text) ? 'buy' : /^(▼|[−-][\d,.]+[원%])/.test(text) ? 'sell' : ''
}

export function Workspace({ screen, params }: { screen: string; params: URLSearchParams }) {
  const page = pages[screen]
  const { values, events } = useWorkspaceState()
  const auditEvent = screen === 'auditDetails' ? events.find((e) => e.id === params.get('event')) : undefined
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const kind = params.get('type') ?? ''
  const title = useRef<HTMLHeadingElement>(null)
  useLayoutEffect(() => {
    window.scrollTo(0, 0)
    title.current?.focus({ preventScroll: true })
  }, [screen])
  const korea = screen.endsWith('2')
  const goal = values.weeklyGoal ?? '3.00'
  const watchCodes = (values.watchCodes ?? '000660,005930').split(',').filter(Boolean)
  function apply(changes: Record<string, string>) {
    try {
      saveValues(changes, page.title)
      setError('')
      setMessage('변경 사항을 저장했습니다.')
      return true
    } catch {
      setError('브라우저에 저장하지 못했습니다. 다시 시도하세요.')
      return false
    }
  }
  function text(value: string) {
    if (value.startsWith('$')) return values[value.slice(1)] ?? ''
    if (screen === 'weekly') {
      const target = (12000000 * Number(goal)) / 100
      if (value.includes('3.00%') && value.includes('360,000')) return goal + '% / ' + won(Math.round(target))
      if (value === '120,000원') return won(Math.max(0, Math.round(target) - 240000))
    }
    if (/^ai2?$/.test(screen) && value === '3.00%') return goal + '%'
    return value
  }
  function actionLink(a: Action, label: string, primary = false) {
    let url = destination(a, screen)
    if (kind && url && ['weekly', 'market', 'reports'].includes(a.to ?? ''))
      url += '?' + new URLSearchParams({ type: kind })
    if (!a.changes && url) return <a href={url}>{label}</a>
    return (
      <button
        type="button"
        className={primary ? 'primary' : undefined}
        onClick={() => {
          if (a.changes && !apply(a.changes)) return
          if (url) location.hash = url.slice(1)
          else if (a.back) location.hash = '/dashboard'
        }}
      >
        {label}
      </button>
    )
  }
  const accountPortfolio = /^account2?$/.test(screen)
    ? portfolioFor(korea ? '한국투자증권' : '키움증권')
    : null
  function render(block: Block, index: number) {
    if ('text' in block) return <p key={index}>{text(block.text)}</p>
    if ('metric' in block) {
      const [label, raw, description] = block.metric
      const numeric = accountPortfolio ? won(accountPortfolio.equity) : text(raw)
      return (
        <div className="work-metric" key={index}>
          <small>{label}</small>
          <strong className={color(numeric)}>{numeric}</strong>
          {description && <small>{text(description)}</small>}
        </div>
      )
    }
    if ('facts' in block && auditEvent)
      return (
        <dl className="work-facts" key={index}>
          {auditEvent.items.map((item) => (
            <div key={item.field}>
              <dt>{item.field}</dt>
              <dd>
                {item.before} → {item.after}
              </dd>
            </div>
          ))}
        </dl>
      )
    if ('facts' in block)
      return (
        <dl className="work-facts" key={index}>
          {block.facts.map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd className={color(text(value))}>{text(value)}</dd>
            </div>
          ))}
        </dl>
      )
    if ('actions' in block)
      return (
        <div key={index} className="work-actions">
          {block.actions.map((a, i) => (
            <span key={a.label}>{actionLink(a, a.label, i === 0)}</span>
          ))}
        </div>
      )
    let rows: Row[] = block.rows
    if (screen === 'audit')
      rows = [
        ...events.map((e) => ({
          cells: [
            new Date(e.time).toLocaleString('ko-KR', { timeZone: 'Asia/Seoul', hour12: false }),
            e.items[0].field,
            e.source,
            '저장',
          ],
          to: 'auditDetails?event=' + e.id,
        })),
        ...rows,
      ]
    if (accountPortfolio)
      rows = accountPortfolio.holdings.map((s) => ({
        cells: [s.name, s.quantity + '주', won(s.value)],
        to: 'portfolio',
        stock: s.code,
      }))
    if (screen === 'watch')
      rows = watchCodes.flatMap((code) => {
        const s = watchUniverse.find((item) => item.code === code)
        return s
          ? [
              {
                cells: [s.name, code, code === '000660' ? '거래량 돌파' : '보유 비중', won(s.price)],
                stock: code,
                to: code === '000660' ? 'market' : 'portfolio',
              },
            ]
          : []
      })
    if (screen === 'picker')
      rows = watchUniverse.map((s) => ({
        cells: [s.name, s.code, won(s.value)],
        to: 'portfolio',
        stock: s.code,
      }))
    rows = rows.filter((row) => {
      const code = watchUniverse.find((stock) => row.cells.includes(stock.name))?.code ?? ''
      return (
        (row.cells.join(' ') + ' ' + code).toLowerCase().includes(query.trim().toLowerCase()) &&
        (screen !== 'reports' || !kind || row.cells.includes(kind))
      )
    })
    return (
      <div className="work-table scroll" key={index}>
        <table aria-label={page.title + ' 표'}>
          <thead>
            <tr>
              {block.columns.map((c) => (
                <th key={c} scope="col" className={amountColumn(c) ? 'numeric' : ''}>
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                {r.cells.map((v, j) => (
                  <td
                    key={j}
                    className={[color(text(v)), amountColumn(block.columns[j]) ? 'numeric' : ''].join(' ')}
                  >
                    {j === (screen === 'reports' ? 2 : 0) && r.to ? actionLink(r, text(v)) : text(v)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && <p className="empty">조회 조건에 맞는 항목이 없습니다.</p>}
      </div>
    )
  }
  const search = ['log', 'watch', 'picker', 'monitor'].includes(screen)
  const parent = strategyParents[screen]
  const locationInStrategy = strategyLocation(screen)
  const groups = locationInStrategy ? [locationInStrategy.branch.links] : pageTabs(screen)
  const inLog = groups[0] === logSection.links
  const navigation = groups.map((group, i) => (
    <nav
      className="work-tabs"
      aria-label={i ? '계좌 선택' : locationInStrategy?.branch.label ?? (inLog ? logSection.label : '관련 화면')}
      key={i}
    >
      {group.map(([id, label]) => (
        <a
          key={id}
          href={'#/' + id}
          aria-current={
            id === screen ? 'page' : id === locationInStrategy?.item || (!i && id === parent?.[0]) ? 'location' : undefined
          }
        >
          {label}
        </a>
      ))}
    </nav>
  ))
  return (
    <main className="container work-page" data-screen={screen}>
      {locationInStrategy && (
        <>
          <nav className="strategy-branches" aria-label="전략 영역">
            {strategyBranches.map(branch => (
              <a key={branch.label} href={'#/' + branch.links[0][0]}
                aria-current={branch === locationInStrategy.branch ? 'location' : undefined}>
                {branch.label}
              </a>
            ))}
          </nav>
          {navigation}
        </>
      )}
      {inLog && navigation}
      {parent && (
        <a className="work-parent" href={'#/' + parent[0]}>
          <span aria-hidden="true">← </span>
          {parent[1]}
        </a>
      )}
      <div className="page-head">
        <h1 ref={title} tabIndex={-1}>
          {page.title}
        </h1>
        <small>예시 데이터 / 2026.11.27</small>
      </div>
      {!locationInStrategy && !inLog && navigation}
      {screen === 'add' ? (
        <TradeRecord date={params.get('date') ?? sampleDate} />
      ) : (
        <div className={'card-row work-panels ' + (page.panels.length === 1 ? 'single' : '')}>
          {page.panels.map((panel, i) => (
            <section key={panel.heading} className="card">
              <h2>{auditEvent ? auditEvent.source : panel.heading}</h2>
              {search && panel.blocks.some((b) => 'columns' in b) && (
                <div className="work-search">
                  <SearchField value={query} onSearch={setQuery} />
                </div>
              )}
              {screen === 'reports' && (
                <label className="work-filter">
                  리포트 유형
                  <select
                    value={kind}
                    onChange={(e) =>
                      location.replace(
                        e.target.value
                          ? '#/reports?' + new URLSearchParams({ type: e.target.value })
                          : '#/reports',
                      )
                    }
                  >
                    <option value="">전체</option>
                    <option>주간 운용</option>
                    <option>종목 및 시장</option>
                  </select>
                </label>
              )}
              {panel.blocks
                .filter((b) => !(/^limits2?$/.test(screen) && ('actions' in b || 'text' in b)))
                .map(render)}
              {/^limits2?$/.test(screen) && <LimitEditor korea={korea} values={values} onSave={apply} />}
              {/^ai2?$/.test(screen) && i === 1 && <GoalEditor value={goal} onSave={apply} />}
              {screen === 'watch' && <WatchEditor codes={watchCodes} onSave={apply} />}
            </section>
          ))}
        </div>
      )}
      <p className="work-status" role="status">
        {message}
      </p>
      {error && <p role="alert">{error}</p>}
    </main>
  )
}
