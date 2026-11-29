import { useLayoutEffect, useRef } from 'react'
import type { MouseEvent, ReactNode } from 'react'
import { backLink, pathOf, sectionOf, tabLink, tabOf } from './nav'

// Sub-menu of the current top-level group. Shared by every screen under 로그 and 전략.
export function SectionTabs({ screen, params }: { screen: string; params?: URLSearchParams }) {
  const section = sectionOf(screen)
  if (!section) return null
  const tab = tabOf(screen)
  return (
    <nav className="section-tabs" aria-label={section.label}>
      {section.groups.map((group) => (
        <div className="tab-group" key={group.links[0][0]} role="group" aria-label={group.label}>
          {group.label && <span className="tab-group-label">{group.label}</span>}
          <div className="work-tabs">
            {group.links.map(([id, label]) => (
              <a key={id} href={tabLink(id, params)} aria-current={id === screen ? 'page' : id === tab ? 'location' : undefined}>
                {label}
              </a>
            ))}
          </div>
        </div>
      ))}
    </nav>
  )
}

// The first line under the header, at the same place on every screen. A detail screen shows its return link there
// and its place in the menu at the right end. Any other screen shows its place in the menu, and a note at the right end.
export function Crumb({
  screen,
  label,
  href,
  onClick,
  note,
}: {
  screen: string
  label?: string
  href?: string
  onClick?: (event: MouseEvent<HTMLElement>) => void
  note?: string
}) {
  const path = pathOf(screen)
  const place = (
    <ol className="crumb-path" aria-label="현재 위치">
      {path.map((step, i) => (
        <li key={step} aria-current={i === path.length - 1 ? 'page' : undefined}>
          {step}
        </li>
      ))}
    </ol>
  )
  if (!label)
    return (
      <div className="crumb">
        {place}
        {note && (
          <small className="crumb-note" aria-hidden="true">
            {note}
          </small>
        )}
      </div>
    )
  const content = (
    <>
      <span aria-hidden="true">← </span>
      {label}
    </>
  )
  return (
    <div className="crumb">
      {href ? (
        <a className="work-parent" href={href} onClick={onClick}>
          {content}
        </a>
      ) : (
        <button type="button" className="work-parent" onClick={onClick}>
          {content}
        </button>
      )}
      {place}
    </div>
  )
}

export function Frame({
  screen,
  title,
  params,
  caption = '예시 데이터 / 2026.11.27',
  children,
}: {
  screen: string
  title: string
  params: URLSearchParams
  caption?: string
  children: ReactNode
}) {
  const heading = useRef<HTMLHeadingElement>(null)
  useLayoutEffect(() => {
    window.scrollTo(0, 0)
    heading.current?.focus({ preventScroll: true })
  }, [screen])
  useLayoutEffect(() => {
    document.title = title + ' | StockPilot'
  }, [title])
  const back = backLink(screen, params)
  // The title row is at the same height on every screen. A sub-menu sits on that row, after the title.
  const tabs = !back && !!sectionOf(screen)
  return (
    <main className="container work-page" data-screen={screen}>
      <Crumb screen={screen} href={back?.[0]} label={back?.[1]} note={tabs ? caption : undefined} />
      <div className="page-head">
        <h1 ref={heading} tabIndex={-1}>
          {title}
        </h1>
        <small>{caption}</small>
        {tabs && <SectionTabs screen={screen} params={params} />}
      </div>
      {children}
    </main>
  )
}
