import { useSyncExternalStore } from 'react'
import { api, demo } from './api'

export interface SessionUser {
  user_id: string
  username: string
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
export const signedIn = (next: SessionUser) => set(next)
export async function signOut() {
  await api('DELETE', '/sessions/current').catch(() => undefined)
  set(null)
}
if (!demo) {
  api<SessionUser>('GET', '/sessions/current').then(set, () => set(null))
  window.addEventListener('sessionexpired', () => set(null))
}
