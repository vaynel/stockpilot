import { useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Frame } from '../workspace/Frame'
import { saveValues, useWorkspaceValues } from '../workspace/state'
import { portfolioFor } from '../portfolioData'
import { won } from '../orders'
import { Badge } from '../strategy/Table'
import { accounts } from '../strategy/model'

function useAccount(screen: string, params: URLSearchParams) {
  const account = accounts.find((a) => a.name === params.get('account')) ?? accounts[0]
  const pick = (name: string) => {
    const next = new URLSearchParams(params)
    next.set('account', name)
    location.replace('#/' + screen + '?' + next)
  }
  return { account, pick }
}
function AccountPicker({ value, onPick }: { value: string; onPick: (name: string) => void }) {
  return (
    <label className="card-scope">
      <span className="visually-hidden">설정할 계좌</span>
      <select value={value} onChange={(e) => onPick(e.target.value)}>
        {accounts.map((a) => (
          <option key={a.name} value={a.name}>
            {a.label}
          </option>
        ))}
      </select>
    </label>
  )
}
function Saved({ children }: { children: ReactNode }) {
  return (
    <p className="work-status" role="status">
      {children}
    </p>
  )
}

export function AccountSettings({ params }: { params: URLSearchParams }) {
  const values = useWorkspaceValues()
  const { account, pick } = useAccount('settings', params)
  return (
    <Frame screen="settings" title="계좌 연결 설정" params={params} caption="선택한 계좌에만 적용됩니다">
      <Connection key={account.key + 'c'} name={account.label} prefix={account.key} values={values} picker={<AccountPicker value={account.name} onPick={pick} />} />
      <section className="card form-card" aria-labelledby="moved-title">
        <h2 id="moved-title">운용 한도와 자동매매</h2>
        <p>계좌에 허용할 금액, 자동매매 켜기와 끄기, 손실 한도는 전략 배정에서 정합니다.</p>
        <div className="work-actions">
          <a href={'#/assign?' + new URLSearchParams({ account: account.name })}>전략 배정</a>
        </div>
      </section>
    </Frame>
  )
}

function Connection({ name, prefix, values, picker }: { name: string; prefix: string; values: Record<string, string>; picker: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [message, setMessage] = useState('')
  const [key, setKey] = useState('')
  const [secret, setSecret] = useState('')
  const [error, setError] = useState('')
  const keyField = useRef<HTMLInputElement>(null)
  const secretField = useRef<HTMLInputElement>(null)
  return (
    <section className="card" aria-labelledby="connection-title">
      <div className="section-head">
        <h2 id="connection-title">증권사 연결</h2>
        <Badge tone="ok">{values[prefix + 'Connection']}</Badge>
      </div>
      <dl className="work-facts">
        <div>
          <dt>계좌</dt>
          <dd>{picker}</dd>
        </div>
        <div>
          <dt>등록한 앱 키</dt>
          <dd>•••• •••• 7621</dd>
        </div>
      </dl>
      <div className="work-actions">
        <button
          type="button"
          onClick={() => {
            saveValues({ [prefix + 'Connection']: '연결 확인 완료' }, '증권사 연결 확인')
            setMessage('연결을 확인했습니다. 확인 중에 보낸 주문은 없습니다.')
          }}
        >
          연결 확인
        </button>
        <button type="button" onClick={() => dialog.current?.showModal()}>
          키 교체
        </button>
      </div>
      <Saved>{message}</Saved>
      <dialog
        ref={dialog}
        aria-labelledby="key-title"
        onClose={() => {
          setError('')
          setKey('')
          setSecret('')
        }}
      >
        <h2 id="key-title">{name} 키 교체</h2>
        <form
          className="work-form"
          noValidate
          onSubmit={(e) => {
            e.preventDefault()
            if (!key.trim() || !secret.trim()) {
              setError('앱 키와 시크릿을 모두 입력하세요.')
              return (key.trim() ? secretField : keyField).current?.focus()
            }
            saveValues({ [prefix + 'Connection']: '키 교체 및 연결 확인 완료' }, '증권사 키 교체')
            setKey('')
            setSecret('')
            setMessage('새 키로 계좌를 확인하고 연결을 교체했습니다.')
            dialog.current?.close()
          }}
        >
          <p>새 키로 이 계좌를 조회해 확인한 뒤 교체합니다. 확인에 실패하면 기존 연결을 유지합니다.</p>
          <label>
            새 앱 키
            <input ref={keyField} type="text" autoComplete="off" value={key} aria-invalid={!!error && !key.trim()} aria-describedby={error ? 'key-error' : undefined} onChange={(e) => setKey(e.target.value)} />
          </label>
          <label>
            새 시크릿
            <input ref={secretField} type="password" autoComplete="off" value={secret} aria-invalid={!!error && !secret.trim()} aria-describedby={error ? 'key-error' : undefined} onChange={(e) => setSecret(e.target.value)} />
          </label>
          {error && (
            <p id="key-error" className="field-error" role="alert">
              {error}
            </p>
          )}
          <div className="work-actions">
            <button type="button" onClick={() => dialog.current?.close()}>
              취소
            </button>
            <button className="primary">확인하고 교체</button>
          </div>
        </form>
      </dialog>
    </section>
  )
}

export function Automation({ name, prefix, values }: { name: string; prefix: string; values: Record<string, string> }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [message, setMessage] = useState('')
  const running = values[prefix + 'Automation'] === '운용 중'
  const next = running ? '끄기' : '켜기'
  return (
    <section className="card" aria-labelledby="automation-setting-title">
      <div className="section-head">
        <h2 id="automation-setting-title">자동매매</h2>
        <Badge tone={running ? 'ok' : 'bad'}>{running ? '운용 중' : '중지'}</Badge>
      </div>
      <p>{running ? '배정한 전략이 회차마다 자동주문을 보냅니다.' : '새 자동주문을 보내지 않습니다. 이미 전송한 주문과 직접 낸 주문은 계속 추적합니다.'}</p>
      <div className="work-actions">
        <button type="button" className={running ? undefined : 'primary'} onClick={() => dialog.current?.showModal()}>
          자동매매 {next}
        </button>
      </div>
      <Saved>{message}</Saved>
      <dialog ref={dialog} aria-labelledby="automation-setting-dialog">
        <h2 id="automation-setting-dialog">
          {name} 자동매매 {next}
        </h2>
        <p>{running ? '새 자동주문을 보내지 않습니다. 이미 전송한 주문과 직접 낸 주문은 계속 추적합니다.' : '다음 회차부터 배정한 전략으로 자동주문을 보냅니다.'}</p>
        <div className="work-actions">
          <button type="button" autoFocus onClick={() => dialog.current?.close()}>
            취소
          </button>
          <button
            type="button"
            className={running ? 'danger-fill' : 'primary'}
            onClick={() => {
              saveValues({ [prefix + 'Automation']: running ? '중지' : '운용 중' }, '자동매매 ' + next)
              setMessage(name + ' 자동매매를 ' + (running ? '껐습니다.' : '켰습니다.'))
              dialog.current?.close()
            }}
          >
            자동매매 {next}
          </button>
        </div>
      </dialog>
    </section>
  )
}

export function Limits({ name, label, prefix, values }: { name: string; label: string; prefix: string; values: Record<string, string> }) {
  const budget = values[prefix + 'Budget']
  const [mode, setMode] = useState(budget.startsWith('비율') ? '비율' : '정액')
  const [amount, setAmount] = useState(budget.replace(/[^0-9.]/g, ''))
  const [limit, setLimit] = useState(values[prefix + 'OrderLimit'].replace(/\D/g, ''))
  const [loss, setLoss] = useState(values[prefix + 'LossLimit'].replace(/\D/g, ''))
  const [more, setMore] = useState({ week: values[prefix + 'WeekLoss'].replace(/\D/g, ''), trade: values[prefix + 'TradeLoss'].replace(/[^0-9.]/g, ''), hold: values[prefix + 'MaxHold'].replace(/\D/g, '') })
  const [error, setError] = useState<{ field: 'amount' | 'limit' | 'loss'; text: string } | null>(null)
  const [message, setMessage] = useState('')
  const amountField = useRef<HTMLInputElement>(null)
  const limitField = useRef<HTMLInputElement>(null)
  const lossField = useRef<HTMLInputElement>(null)
  const total = portfolioFor(name).total
  // A fixed amount is whole won with optional separators. A ratio is a plain decimal, so 1,5 is not read as 15.
  const amountText = amount.trim()
  const number = (mode === '정액' ? /^\d[\d,]*$/ : /^\d+(\.\d+)?$/).test(amountText) ? Number(amountText.replaceAll(',', '')) : NaN
  const eligible = mode === '정액' ? number : Math.floor((total * number) / 100)
  const grouped = (text: string) => (/^\d+$/.test(text.replaceAll(',', '')) ? Number(text.replaceAll(',', '')).toLocaleString('ko-KR') : text)
  function fail(field: 'amount' | 'limit' | 'loss', text: string) {
    setError({ field, text })
    setMessage('')
    ;(field === 'amount' ? amountField : field === 'limit' ? limitField : lossField).current?.focus()
  }
  return (
    <section className="card form-card" aria-labelledby="limits-title">
      <h2 id="limits-title">{label} 한도</h2>
      <form
        className="work-form"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          const order = /^\d[\d,]*$/.test(limit.trim()) ? Number(limit.replaceAll(',', '')) : NaN
          if (!Number.isFinite(number) || number <= 0) return fail('amount', mode === '정액' ? '운용 금액을 1원 이상의 숫자로 입력하세요.' : '운용 비율을 0보다 큰 숫자로 입력하세요. 소수점은 마침표로 씁니다.')
          if (mode === '비율' && number > 100) return fail('amount', '운용 비율은 100% 이하로 입력하세요.')
          if (mode === '정액' && number > total) return fail('amount', '운용 금액은 계좌 평가자산 ' + won(total) + ' 이하로 입력하세요.')
          if (eligible < 1) return fail('amount', '운용 한도가 1원보다 작습니다. 비율을 높이세요.')
          if (!Number.isInteger(order) || order <= 0) return fail('limit', '1회 주문 한도를 1원 이상의 숫자로 입력하세요.')
          if (order > eligible) return fail('limit', '1회 주문 한도는 운용 한도 ' + won(eligible) + ' 이하여야 합니다.')
          const lossLimit = /^\d[\d,]*$/.test(loss.trim()) ? Number(loss.replaceAll(',', '')) : NaN
          if (!Number.isInteger(lossLimit) || lossLimit <= 0) return fail('loss', '하루 손실 한도를 1원 이상의 숫자로 입력하세요.')
          if (lossLimit > eligible) return fail('loss', '하루 손실 한도는 운용 한도 ' + won(eligible) + ' 이하여야 합니다.')
          const week = Number(more.week.replaceAll(',', ''))
          const trade = Number(more.trade)
          const hold = Number(more.hold)
          if (!Number.isInteger(week) || week < lossLimit) return fail('loss', '주간 손실 한도는 하루 손실 한도 ' + won(lossLimit) + ' 이상의 숫자로 입력하세요.')
          if (!(trade > 0 && trade <= 100)) return fail('loss', '1회 거래 손실 한도를 0보다 크고 100 이하인 숫자로 입력하세요.')
          if (!Number.isInteger(hold) || hold < 1) return fail('loss', '동시 보유 종목 수를 1 이상의 숫자로 입력하세요.')
          saveValues(
            {
              [prefix + 'Budget']: mode + ' ' + (mode === '정액' ? won(number) : number + '%'),
              [prefix + 'OrderLimit']: won(order),
              [prefix + 'LossLimit']: won(lossLimit),
              [prefix + 'WeekLoss']: won(week),
              [prefix + 'TradeLoss']: trade + '%',
              [prefix + 'MaxHold']: hold + '종목',
            },
            '운용 한도 변경',
          )
          setError(null)
          setMessage(label + ' 운용 한도를 저장했습니다. 운용 한도 ' + won(eligible) + ', 1회 주문 한도 ' + won(order))
        }}
      >
        <fieldset className="choice-row">
          <legend className="field-caption">운용 방식</legend>
          {['정액', '비율'].map((m) => (
            <label key={m}>
              <input
                type="radio"
                name={prefix + 'mode'}
                checked={mode === m}
                onChange={() => {
                  setMode(m)
                  setAmount('')
                  setError(null)
                }}
              />
              {m}
            </label>
          ))}
        </fieldset>
        <div className="field">
          <label>
            {mode === '정액' ? '운용 금액 (원)' : '운용 비율 (%)'}
            <input
              ref={amountField}
              type="text"
              inputMode="decimal"
              value={mode === '정액' ? grouped(amount) : amount}
              aria-invalid={error?.field === 'amount'}
              aria-describedby={(error?.field === 'amount' ? 'amount-setting-error ' : '') + 'amount-setting-help'}
              onChange={(e) => {
                setAmount(e.target.value)
                setError(null)
              }}
            />
          </label>
          {error?.field === 'amount' && (
            <p id="amount-setting-error" className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <p id="amount-setting-help" className="help">
            {mode === '비율' ? '계좌 평가자산 ' + won(total) + '의 ' + (number || 0) + '%는 ' + won(eligible || 0) + '입니다.' : '이 계좌에서 자동매매가 쓸 수 있는 금액의 상한입니다.'}
          </p>
        </div>
        <div className="field">
          <label>
            1회 주문 한도 (원)
            <input
              ref={limitField}
              type="text"
              inputMode="numeric"
              value={grouped(limit)}
              aria-invalid={error?.field === 'limit'}
              aria-describedby={(error?.field === 'limit' ? 'limit-setting-error ' : '') + 'limit-setting-help'}
              onChange={(e) => {
                setLimit(e.target.value)
                setError(null)
              }}
            />
          </label>
          {error?.field === 'limit' && (
            <p id="limit-setting-error" className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <p id="limit-setting-help" className="help">
            주문 수량은 이 한도 안에서 AI가 정합니다.
          </p>
        </div>
        <div className="field">
          <label>
            하루 손실 한도 (원)
            <input
              ref={lossField}
              type="text"
              inputMode="numeric"
              value={grouped(loss)}
              aria-invalid={error?.field === 'loss'}
              aria-describedby={(error?.field === 'loss' ? 'loss-setting-error ' : '') + 'loss-setting-help'}
              onChange={(e) => {
                setLoss(e.target.value)
                setError(null)
              }}
            />
          </label>
          {error?.field === 'loss' && (
            <p id="loss-setting-error" className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <p id="loss-setting-help" className="help">
            이 계좌의 하루 실현손실이 이 금액에 닿으면 그날은 새 자동주문을 보내지 않습니다. 다음 거래일에 다시 시작합니다.
          </p>
        </div>
        {(
          [
            ['week', '주간 손실 한도 (원)', '이번 주 실현손실이 이 금액에 닿으면 다음 주 첫 거래일까지 새 자동주문을 보내지 않습니다.', true],
            ['trade', '1회 거래 손실 한도 (%)', '한 거래의 손실이 이 비율에 닿으면 그 종목을 바로 정리합니다.', false],
            ['hold', '동시 보유 종목 수', '자동매매로 동시에 들고 있을 수 있는 종목 수입니다. 넘으면 새로 사지 않습니다.', false],
          ] as const
        ).map(([key, label, help, money]) => (
          <div className="field" key={key}>
            <label>
              {label}
              <input type="text" inputMode="decimal" value={money ? grouped(more[key]) : more[key]} aria-describedby={key + '-setting-help'} onChange={(e) => (setMore({ ...more, [key]: e.target.value }), setError(null))} />
            </label>
            <p id={key + '-setting-help'} className="help">
              {help}
            </p>
          </div>
        ))}
        <div className="work-actions">
          <button className="primary">한도 저장</button>
        </div>
      </form>
      <Saved>{message}</Saved>
    </section>
  )
}

export function AlertSettings({ params }: { params: URLSearchParams }) {
  const values = useWorkspaceValues()
  const { account, pick } = useAccount('alerts', params)
  const on = values[account.key + 'Alerts'] === '체결 알림 켜짐'
  const [message, setMessage] = useState({ account: '', text: '' })
  return (
    <Frame
      screen="alerts"
      title="알림 설정"
      params={params}
      caption="선택한 계좌에만 적용됩니다"
    >
      <section className="card form-card" aria-labelledby="alerts-title">
        <h2 id="alerts-title" className="scope-title">
          <AccountPicker
            value={account.name}
            onPick={(name) => {
              setMessage({ account: '', text: '' })
              pick(name)
            }}
          />
          주문과 체결 알림
        </h2>
        <p>주문 전송, 접수, 거절, 체결, 취소 결과를 알립니다. 알림을 다시 보내도 주문을 다시 보내지는 않습니다.</p>
        <label className="check-row">
          <input
            type="checkbox"
            checked={on}
            onChange={(e) => {
              saveValues({ [account.key + 'Alerts']: e.target.checked ? '체결 알림 켜짐' : '체결 알림 꺼짐' }, '알림 설정 변경')
              setMessage({ account: account.name, text: account.label + ' 알림을 ' + (e.target.checked ? '켰습니다.' : '껐습니다.') })
            }}
          />
          {account.label} 알림 받기
        </label>
        <dl className="work-facts">
          <div>
            <dt>알림 채널</dt>
            <dd>앱 알림</dd>
          </div>
        </dl>
        <Saved>{message.account === account.name ? message.text : ''}</Saved>
      </section>
    </Frame>
  )
}

const models = [
  ['기본 분석 모델', '회차 판단과 리포트에 쓰는 기본 모델입니다.'],
  ['검토용 모델', '판단 근거를 더 길게 남깁니다. 응답이 느립니다.'],
]
export function ModelSettings({ params }: { params: URLSearchParams }) {
  const saved = useWorkspaceValues().analysisModel
  const [model, setModel] = useState(saved)
  const [message, setMessage] = useState('')
  return (
    <Frame screen="model" title="AI 모델 설정" params={params} caption="모든 계좌에 공통으로 적용됩니다">
      <section className="card form-card" aria-labelledby="model-title">
        <h2 id="model-title">판단과 리포트에 쓸 모델</h2>
        <form
          className="work-form"
          onSubmit={(e) => {
            e.preventDefault()
            if (model === saved) return setMessage(model + '은 이미 적용 중입니다.')
            saveValues({ analysisModel: model }, 'AI 모델 변경')
            setMessage(model + '을 저장했습니다. 다음 회차부터 적용하고 이전 회차의 기록은 당시 모델로 남습니다.')
          }}
        >
          <fieldset className="choice-list">
            <legend className="field-caption">AI 모델</legend>
            {models.map(([name, note]) => (
              <label key={name}>
                <input
                  type="radio"
                  name="model"
                  checked={model === name}
                  onChange={() => {
                    setModel(name)
                    setMessage('')
                  }}
                />
                <span>
                  {name}
                  {saved === name && <Badge tone="none">적용 중</Badge>}
                  <small>{note}</small>
                </span>
              </label>
            ))}
          </fieldset>
          <div className="work-actions">
            <button className="primary">모델 저장</button>
          </div>
        </form>
        <Saved>{message}</Saved>
      </section>
    </Frame>
  )
}

export function GoalSettings({ params }: { params: URLSearchParams }) {
  const saved = useWorkspaceValues().weeklyGoal ?? '3.00'
  const [target, setTarget] = useState(saved)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const field = useRef<HTMLInputElement>(null)
  const base = 12_000_000
  const number = /^\d+(\.\d+)?$/.test(target.trim()) ? Number(target) : NaN
  return (
    <Frame screen="goal" title="주간 목표 설정" params={params} caption="모든 계좌의 합계에 적용됩니다">
      <section className="card form-card" aria-labelledby="goal-title">
        <h2 id="goal-title">주간 목표 수익률</h2>
        <form
          className="work-form"
          noValidate
          onSubmit={(e) => {
            e.preventDefault()
            if (!Number.isFinite(number) || number < 0.01 || number > 100) {
              setError('목표 수익률을 0.01 이상 100 이하인 숫자로 입력하세요.')
              setMessage('')
              return field.current?.focus()
            }
            saveValues({ weeklyGoal: number.toFixed(2) }, '주간 목표 변경')
            setTarget(number.toFixed(2))
            setError('')
            setMessage('주간 목표 ' + number.toFixed(2) + '%를 저장했습니다.')
          }}
        >
          <label>
            목표 수익률 (%)
            <input
              ref={field}
              type="text"
              inputMode="decimal"
              value={target}
              aria-invalid={!!error}
              aria-describedby={(error ? 'goal-error ' : '') + 'goal-help'}
              onChange={(e) => {
                setTarget(e.target.value)
                setError('')
              }}
            />
          </label>
          {error && (
            <p id="goal-error" className="field-error" role="alert">
              {error}
            </p>
          )}
          <p id="goal-help" className="help">
            이번 주 주초 운용 자산 {won(base)} 기준으로 {Number.isFinite(number) && number > 0 ? won(Math.round((base * number) / 100)) : '0원'}입니다. 입금은 수익으로 세지 않습니다.
          </p>
          <div className="work-actions">
            <button className="primary">목표 저장</button>
            <a href="#/weekly">이번 주 운용 성과</a>
          </div>
        </form>
        <Saved>{message}</Saved>
      </section>
    </Frame>
  )
}

export function Login({ params }: { params: URLSearchParams }) {
  return (
    <Frame screen="login" title="StockPilot 로그인" params={params} caption="예시 계정으로 화면을 살펴봅니다">
      <section className="card form-card" aria-labelledby="login-title">
        <h2 id="login-title">예시 계정</h2>
        <dl className="work-facts">
          <div>
            <dt>접속 환경</dt>
            <dd>로컬 계정, 데모</dd>
          </div>
          <div>
            <dt>사용자</dt>
            <dd>개인 투자자</dd>
          </div>
        </dl>
        <div className="work-actions">
          <a className="primary" href="#/dashboard">
            예시 계정으로 시작
          </a>
        </div>
      </section>
    </Frame>
  )
}
