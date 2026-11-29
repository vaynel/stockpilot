import { useLayoutEffect, useRef } from 'react'
import type { MouseEvent, ReactNode } from 'react'
import { areaOf, backLink, sectionOf, tabLink, tabOf } from './nav'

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

// The return link of a detail screen. It takes the place of the sub-menu, so it sits at the same spot on every screen.
export function Crumb({ screen, label, href, onClick }: { screen: string; label: string; href?: string; onClick?: (event: MouseEvent<HTMLElement>) => void }) {
  const area = areaOf(screen)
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
      {area && <span className="crumb-area">{area}</span>}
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
  return (
    <main className="container work-page" data-screen={screen}>
      {back ? <Crumb screen={screen} href={back[0]} label={back[1]} /> : <SectionTabs screen={screen} params={params} />}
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
