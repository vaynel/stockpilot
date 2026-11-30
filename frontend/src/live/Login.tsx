import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Frame } from '../workspace/Frame'
import { ApiError, api, explain } from './api'
import { signedIn, takeRanOut } from './session'
import type { SessionUser } from './session'

// The first visit to a new server makes its first account. After that the same screen is the login.
export function Login({ params }: { params: URLSearchParams }) {
  const [open, setOpen] = useState<boolean | null>(null)
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const [username, setUsername] = useState('')
  const [ranOut] = useState(takeRanOut)
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [error, setError] = useState<{ field: string | null; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const fields = { username: useRef<HTMLInputElement>(null), password: useRef<HTMLInputElement>(null), again: useRef<HTMLInputElement>(null) }
  useEffect(() => {
    api<{ signup_open: boolean }>('GET', '/setup').then(
      (setup) => {
        setOpen(setup.signup_open)
        if (setup.signup_open) setMode('signup')
      },
      (reason) => {
        setOpen(false)
        setError({ field: null, text: explain(reason) })
      },
    )
  }, [])
  const signup = mode === 'signup'
  function fail(field: keyof typeof fields | null, text: string) {
    setError({ field, text })
    if (field) fields[field].current?.focus()
  }
  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    if (!username.trim()) return fail('username', '아이디를 입력하세요.')
    if (!password) return fail('password', '비밀번호를 입력하세요.')
    if (signup && password.length < 10) return fail('password', '비밀번호는 10자 이상으로 입력하세요.')
    if (signup && password !== again) return fail('again', '두 비밀번호가 다릅니다. 같은 비밀번호를 한 번 더 입력하세요.')
    setBusy(true)
    setError(null)
    try {
      const user = await api<SessionUser>('POST', signup ? '/users' : '/sessions', { username, password })
      // A new account has nothing connected yet, so it starts at the account connection. A login returns to where the visitor was going.
      if (signup) location.hash = '/settings'
      signedIn(user)
    } catch (reason) {
      const field = reason instanceof ApiError && (reason.field === 'username' || reason.field === 'password') ? reason.field : null
      fail(field, explain(reason))
      if (reason instanceof ApiError && reason.code === 'signup_closed') {
        setOpen(false)
        setMode('login')
      }
    } finally {
      setBusy(false)
    }
  }
  const describe = (field: string, help?: string) => [error?.field === field ? field + '-error' : '', help ?? ''].join(' ').trim() || undefined
  const problem = (field: string) =>
    error?.field === field && (
      <p id={field + '-error'} className="field-error" role="alert">
        {error.text}
      </p>
    )
  return (
    <Frame screen="login" title="StockPilot 로그인" params={params} caption="">
      <section className="card form-card" aria-labelledby="login-title">
        <h2 id="login-title" className={signup ? undefined : 'visually-hidden'}>
          {signup ? '계정 만들기' : '로그인'}
        </h2>
        {ranOut && !signup && (
          <p className="notice" role="status">
            로그인이 만료됐습니다. 다시 로그인하면 보던 화면으로 돌아갑니다.
          </p>
        )}
        {signup && <p>이 서버에는 아직 계정이 없습니다. 처음 만드는 계정이 이 서버의 사용자가 됩니다.</p>}
        <form className="work-form" noValidate onSubmit={submit}>
          <div className="field">
            <label>
              아이디
              <input
                ref={fields.username}
                type="text"
                name="username"
                autoComplete="username"
                autoCapitalize="none"
                spellCheck={false}
                maxLength={32}
                value={username}
                aria-invalid={error?.field === 'username'}
                aria-describedby={describe('username', signup ? 'username-help' : '')}
                onChange={(e) => (setUsername(e.target.value), setError(null))}
              />
            </label>
            {problem('username')}
            {signup && (
              <p id="username-help" className="help">
                영문 소문자와 숫자로 3자 이상 32자 이하
              </p>
            )}
          </div>
          <div className="field">
            <label>
              비밀번호
              <input
                ref={fields.password}
                type="password"
                name="password"
                autoComplete={signup ? 'new-password' : 'current-password'}
                value={password}
                aria-invalid={error?.field === 'password'}
                aria-describedby={describe('password', signup ? 'password-help' : '')}
                onChange={(e) => (setPassword(e.target.value), setError(null))}
              />
            </label>
            {problem('password')}
            {signup && (
              <p id="password-help" className="help">
                10자 이상. 증권사 비밀번호와 다른 것을 쓰세요.
              </p>
            )}
          </div>
          {signup && (
            <div className="field">
              <label>
                비밀번호 확인
                <input
                  ref={fields.again}
                  type="password"
                  name="password-again"
                  autoComplete="new-password"
                  value={again}
                  aria-invalid={error?.field === 'again'}
                  aria-describedby={describe('again')}
                  onChange={(e) => (setAgain(e.target.value), setError(null))}
                />
              </label>
              {problem('again')}
            </div>
          )}
          {error && !error.field && (
            <p className="field-error" role="alert">
              {error.text}
            </p>
          )}
          <div className="work-actions">
            <button className="primary" disabled={busy || open === null}>
              {busy ? '확인 중' : signup ? '계정 만들기' : '로그인'}
            </button>
            {open && (
              <button
                type="button"
                className="quiet"
                onClick={() => {
                  setMode(signup ? 'login' : 'signup')
                  setError(null)
                }}
              >
                {signup ? '이미 계정이 있습니다' : '계정 만들기'}
              </button>
            )}
          </div>
        </form>
      </section>
    </Frame>
  )
}
