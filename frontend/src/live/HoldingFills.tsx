import { useEffect, useState } from 'react'
import { won } from '../orders'
import { profitClass, signedWon } from '../portfolioData'
import { DataTable, SideMark, Stamp } from '../strategy/Table'
import { api, explain, kst, type FillRow } from './api'

export function HoldingFills({ symbol, scope, start, end }: { symbol: string; scope: string; start: string; end: string }) {
  const [result, setResult] = useState<{ fills: FillRow[]; total: number } | null>(null)
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let current = true
    setResult(null)
    setError('')
    const params = new URLSearchParams({ q: symbol, start, end })
    if (scope) params.set('account_ids', scope)
    api<{ fills: FillRow[]; total: number }>('GET', '/fills?' + params).then(
      value => { if (current) setResult(value) },
      reason => { if (current) setError(explain(reason)) },
    )
    return () => { current = false }
  }, [symbol, scope, start, end, retry])
  if (error) return <p role="alert">{error} <button type="button" onClick={() => setRetry(n => n + 1)}>다시 조회</button></p>
  if (!result) return <p role="status">체결 내역을 불러오는 중입니다.</p>
  const fills = result.fills.filter(f => f.symbol === symbol)
  return <>
    {result.total > result.fills.length && <p className="muted">최근 {result.fills.length.toLocaleString('ko-KR')}건까지 표시합니다. 기간을 줄여 이전 체결을 조회하세요.</p>}
    {fills.length ? <DataTable grid compact label="종목 체결 내역"
      columns={[{ label: '체결 일시' }, { label: '구분' }, { label: '계좌', detail: true }, { label: '수량', numeric: true, detail: true }, { label: '체결가', numeric: true }, { label: '실현손익', numeric: true }]}
      rows={fills.map(f => ({
        key: f.fill_id,
        cells: [<Stamp {...kst(f.executed_at)} />, <SideMark side={f.side === 'buy' ? '매수' : '매도'} />, f.account_alias,
          f.qty.toLocaleString('ko-KR') + '주', won(Number(f.price_krw)),
          f.side === 'sell' && f.realized_pnl_krw !== null
            ? <span className={profitClass(Number(f.realized_pnl_krw))}>{signedWon(Math.round(Number(f.realized_pnl_krw)))}</span>
            : <span className="muted empty-value" aria-label={f.side === 'buy' ? '매수라 손익 없음' : '손익 기록 없음'}>–</span>],
      }))}/> : <p className="muted">이 기간에 체결이 없습니다.</p>}
  </>
}
