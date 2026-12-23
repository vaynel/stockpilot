import { useId, useRef, type ReactNode } from 'react'
import './help-tip.css'

// A question mark beside a heading. What it explains is read when it is asked for, not on every visit.
export function HelpTip({ about, children }: { about: string; children: ReactNode }) {
  const id = useId()
  const button = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  function place() {
    if (!button.current || !panel.current) return
    const at = button.current.getBoundingClientRect()
    const box = panel.current.getBoundingClientRect()
    const below = at.bottom + 6 + box.height <= innerHeight - 8
    panel.current.style.left = Math.max(16, Math.min(at.left - 8, innerWidth - box.width - 16)) + 'px'
    panel.current.style.top = Math.max(8, below ? at.bottom + 6 : at.top - box.height - 6) + 'px'
  }
  return (
    <>
      <button ref={button} type="button" className="help-tip" popoverTarget={id} aria-label={about + ' 설명'} title="설명 보기">
        ?
      </button>
      <div ref={panel} id={id} popover="auto" className="help-tip-panel" role="note" aria-label={about + ' 설명'} onToggle={(event) => event.newState === 'open' && place()}>
        {children}
      </div>
    </>
  )
}
