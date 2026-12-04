import { useId, useLayoutEffect, useRef } from 'react'
import type { ReactNode } from 'react'

export function HoldingDialog({ title, children, busy, onClose }: {
  title: string; children: ReactNode; busy?: boolean; onClose: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useLayoutEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog ref={ref} className="sheet hd-dialog" aria-labelledby={id}
    onCancel={event => { event.preventDefault(); if (!busy) onClose() }}>
    <div className="sheet-head"><h2 id={id}>{title}</h2><button type="button" disabled={busy} onClick={onClose}>닫기</button></div>
    <div className="sheet-body">{children}</div>
  </dialog>
}
