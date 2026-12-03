import { useEffect, useLayoutEffect, useRef, useState } from 'react'

export const chartValue = (text: string) => ({ 'data-chart-value': text, 'aria-label': text, tabIndex: 0 })

// Give the full plot height to the nearest sample, including single-point and flat series.
export function ChartBands({ labels, start, end, height }: { labels: string[]; start: number; end: number; height: number }) {
  const step = (end - start) / Math.max(1, labels.length - 1)
  return <g className="chart-bands" onKeyDown={event => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
    event.preventDefault()
    if (!(event.target instanceof SVGElement)) return
    const next = event.key === 'ArrowLeft' ? event.target.previousElementSibling : event.target.nextElementSibling
    if (next instanceof SVGElement) next.focus()
  }}>
    {labels.map((label, index) => {
      const x = index === 0 ? start : start + step * (index - 0.5)
      const right = index === labels.length - 1 ? end : start + step * (index + 0.5)
      return <rect key={index} {...chartValue(label)} tabIndex={index === 0 ? 0 : -1} x={x} y={0} width={Math.max(1, right - x)} height={height} />
    })}
  </g>
}

interface Hint { target: Element; text: string; x: number; y: number }

// One viewport-level readout keeps small charts inside tables and scroll containers from clipping it.
export function ChartTooltip() {
  const [hint, setHint] = useState<Hint | null>(null)
  const tip = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const targetOf = (node: EventTarget | null) => node instanceof Element ? node.closest('[data-chart-value]') : null
    const hide = () => setHint(null)
    const show = (event: PointerEvent | FocusEvent) => {
      const target = targetOf(event.target)
      if (!target) return hide()
      const bounds = target.getBoundingClientRect()
      const pointer = event instanceof PointerEvent
      setHint({
        target, text: target.getAttribute('data-chart-value')!,
        x: pointer ? event.clientX : bounds.left + bounds.width / 2,
        y: pointer ? event.clientY : bounds.top + bounds.height / 2,
      })
    }
    const leave = (event: PointerEvent | FocusEvent) => {
      if (event instanceof PointerEvent && event.pointerType === 'touch') return
      if (targetOf(event.target) !== targetOf(event.relatedTarget)) hide()
    }
    const scroll = () => setHint(current => {
      if (!current) return null
      return targetOf(document.elementFromPoint(current.x, current.y)) === current.target ? current : null
    })
    const key = (event: globalThis.KeyboardEvent) => { if (event.key === 'Escape') hide() }
    document.addEventListener('pointermove', show)
    document.addEventListener('pointerdown', show)
    document.addEventListener('pointerout', leave)
    document.addEventListener('focusin', show)
    document.addEventListener('focusout', leave)
    document.addEventListener('keydown', key)
    window.addEventListener('hashchange', hide)
    window.addEventListener('scroll', scroll, true)
    window.addEventListener('resize', hide)
    return () => {
      document.removeEventListener('pointermove', show)
      document.removeEventListener('pointerdown', show)
      document.removeEventListener('pointerout', leave)
      document.removeEventListener('focusin', show)
      document.removeEventListener('focusout', leave)
      document.removeEventListener('keydown', key)
      window.removeEventListener('hashchange', hide)
      window.removeEventListener('scroll', scroll, true)
      window.removeEventListener('resize', hide)
    }
  }, [])
  useLayoutEffect(() => {
    const box = tip.current
    if (!box || !hint) return
    const { width, height } = box.getBoundingClientRect()
    box.style.left = Math.max(6, Math.min(hint.x + 12, window.innerWidth - width - 6)) + 'px'
    box.style.top = Math.max(6, hint.y + 14 + height <= window.innerHeight - 6 ? hint.y + 14 : hint.y - height - 10) + 'px'
  }, [hint])
  return hint && <div ref={tip} role="tooltip" className="chart-value-tip">{hint.text}</div>
}
