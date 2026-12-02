import { useLayoutEffect, useId, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { SearchField } from './SearchField'

export interface QueryConditions {
  account: string
  start: string
  end: string
  source: string
}

interface Props {
  title: string
  accounts?: string[]
  initial: QueryConditions
  maxDate: string
  query?: string
  onSearch?: (query: string) => void
  active: QueryConditions
  onApply: (conditions: QueryConditions) => void
  orderSource?: boolean
}

export function DateRangeFields({
  draft,
  change,
  error,
  errorId,
  maxDate,
  endRef,
}: {
  draft: Pick<QueryConditions, 'start' | 'end'>
  change: (field: 'start' | 'end', value: string) => void
  error: string
  errorId: string
  maxDate: string
  endRef: React.RefObject<HTMLInputElement | null>
}) {
  return (
    <>
      <label>
        시작일
        <input
          type="date"
          required
          max={maxDate}
          value={draft.start}
          onChange={(e) => change('start', e.target.value)}
        />
      </label>
      <label>
        종료일
        <input
          ref={endRef}
          type="date"
          required
          max={maxDate}
          value={draft.end}
          aria-invalid={!!error}
          aria-describedby={error ? errorId : undefined}
          onChange={(e) => change('end', e.target.value)}
        />
      </label>
    </>
  )
}

export function QueryBar({
  title,
  accounts,
  initial,
  maxDate,
  query,
  onSearch,
  active,
  onApply,
  orderSource,
}: Props) {
  const [draft, setDraft] = useState(active)
  const [error, setError] = useState('')
  useLayoutEffect(() => {
    setDraft(active)
    setError('')
  }, [active])
  const errorId = useId()
  const end = useRef<HTMLInputElement>(null)
  const account = useRef<HTMLSelectElement>(null)
  const dirty = (Object.keys(initial) as (keyof QueryConditions)[]).some((key) => draft[key] !== active[key])
  function change(key: keyof QueryConditions, value: string) {
    setDraft((previous) => ({ ...previous, [key]: value }))
    setError('')
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    if (draft.start > draft.end) {
      setError('종료일을 시작일과 같거나 이후로 선택하세요.')
      end.current?.focus()
      return
    }
    setError('')
    onApply(draft)
  }
  function cancel() {
    setDraft(active)
    setError('')
  }
  function reset() {
    onApply(initial)
    setDraft(initial)
    onSearch?.('')
    setError('')
  }
  return (
    <>
      <div className="section-head">
        <h2>{title}</h2>
        <div className="query-actions">
          {dirty && (
            <button
              type="button"
              className="quiet"
              onClick={() => {
                cancel()
                const field = account.current ?? end.current
                field?.focus({ preventScroll: true })
              }}
            >
              변경 취소
            </button>
          )}
          <button type="button" className="quiet" onClick={reset}>
            조건 초기화
          </button>
        </div>
      </div>
      <form
        aria-label={title}
        onSubmit={submit}
        onKeyDown={(event) => {
          if (event.key === 'Escape' && !event.nativeEvent.isComposing) cancel()
        }}
      >
        <div className="scroll">
          <div className={'filterbar' + (orderSource ? '' : ' portfolio-filters period-filters')}>
            {onSearch && <SearchField value={query ?? ''} onSearch={onSearch} />}
            {accounts && (
              <label>
                계좌
                <select
                  ref={account}
                  value={draft.account}
                  onChange={(event) => change('account', event.target.value)}
                >
                  <option value="">전체 계좌</option>
                  {accounts.map((name) => (
                    <option key={name}>{name}</option>
                  ))}
                </select>
              </label>
            )}
            <DateRangeFields
              draft={draft}
              change={change}
              error={error}
              errorId={errorId}
              maxDate={maxDate}
              endRef={end}
            />
            {orderSource && (
              <label>
                주문 출처
                <select value={draft.source} onChange={(event) => change('source', event.target.value)}>
                  <option value="">전체</option>
                  <option value="자동">자동 주문</option>
                  <option value="직접">직접 주문</option>
                </select>
              </label>
            )}
            <button type="submit" className="primary">
              조회
            </button>
          </div>
        </div>
        <p className="query-hint" role="status">
          {dirty ? (
            <>
              <strong>조회 전 변경 사항</strong> / 조회를 누르면 반영됩니다.
            </>
          ) : (Object.keys(initial) as (keyof QueryConditions)[]).some((key) => active[key] !== initial[key]) ? (
            '조회 조건 적용됨: ' +
            [
              active.start.replaceAll('-', '.') + ' ~ ' + active.end.replaceAll('-', '.'),
              ...(active.account !== initial.account ? [active.account || '전체 계좌'] : []),
              ...(active.source !== initial.source ? [active.source ? active.source + ' 주문' : '전체 출처'] : []),
            ].join(', ')
          ) : (
            ''
          )}
        </p>
        {error && (
          <p id={errorId} className="date-error" role="alert">
            {error}
          </p>
        )}
      </form>
    </>
  )
}
