import { useLayoutEffect, useRef } from 'react'
import type { ReactNode } from 'react'
import { backLink, sectionOf, tabOf } from './nav'

// Sub-menu of the current top-level group. Shared by every screen under 로그 and 전략.
export function SectionTabs({ screen }: { screen: string }) {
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
              <a key={id} href={'#/' + id} aria-current={id === screen ? 'page' : id === tab ? 'location' : undefined}>
                {label}
              </a>
            ))}
          </div>
        </div>
      ))}
    </nav>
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
  return (
    <main className="container work-page" data-screen={screen}>
      <SectionTabs screen={screen} />
      {back && (
        <a className="work-parent" href={back[0]}>
          <span aria-hidden="true">← </span>
          {back[1]}
        </a>
      )}
      <div className="page-head">
        <h1 ref={heading} tabIndex={-1}>
          {title}
        </h1>
        <small>{caption}</small>
      </div>
      {children}
    </main>
  )
}
