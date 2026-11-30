import { useSyncExternalStore } from 'react'
import { api, demo } from './api'

export interface SessionUser {
  user_id: string
  username: string
  // A viewer sees the screens of the investor named in `viewing` and can change nothing.
  role?: 'owner' | 'viewer'
  viewing?: string | null
}
// undefined while the first check runs, null when nobody is signed in.
let user: SessionUser | null | undefined = demo ? null : undefined
const listeners = new Set<() => void>()
function set(next: SessionUser | null) {
  user = next
  listeners.forEach((listener) => listener())
}
export function useSession() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => user,
  )
}
// True for a viewer. Screens use it to skip what they would otherwise send on their own, such as a balance refresh.
export const readOnly = () => user?.role === 'viewer'
export const signedIn = (next: SessionUser) => set(next)
export async function signOut() {
  leaving = true
  try {
    sessionStorage.removeItem(wanted)
  } catch {
    /* Nothing to forget. */
  }
  await api('DELETE', '/sessions/current').catch(() => undefined)
  set(null)
}
if (!demo) {
  api<SessionUser>('GET', '/sessions/current').then(set, () => set(null))
  window.addEventListener('sessionexpired', () => set(null))
}

// Where the visitor was going when the login got in the way. It is used once, right after the login.
const wanted = 'stockpilot:wanted-address'
// Logging out is not "going somewhere": the address left behind is not a place to return to.
let leaving = false
export function rememberAddress(hash: string) {
  if (leaving) return void (leaving = false)
  try {
    if (/^#\/[a-z]/.test(hash) && !hash.startsWith('#/login')) sessionStorage.setItem(wanted, hash)
  } catch {
    /* The login then lands on the dashboard. */
  }
}
export function takeAddress() {
  try {
    const hash = sessionStorage.getItem(wanted)
    sessionStorage.removeItem(wanted)
    if (hash) return hash
  } catch {
    /* Fall through. */
  }
  return '#/dashboard'
}
