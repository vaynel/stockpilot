import { useLayoutEffect, useRef } from 'react'
import type { MouseEvent, ReactNode } from 'react'
import { backLink, pathOf, sectionOf, strategySection, tabLink, tabOf } from './nav'
import { useSession } from '../live/session'
import { demo } from '../live/api'

// Sub-menu of the current top-level group. Shared by every screen under 로그 and 전략.
export function SectionTabs({ screen, params }: { screen: string; params?: URLSearchParams }) {
  const session = useSession()
  const section = sectionOf(screen)
  if (!section) return null
  const tab = tabOf(screen)
  const link = ([id, label]: [string, string]) => (
    <a key={id} href={tabLink(id, params)} aria-label={id === 'assign' ? label : undefined} aria-current={id === screen ? 'page' : id === tab ? 'location' : undefined}>
      {id === 'assign' ? <span><span className="strategy-qualifier">전략 </span>배정</span> : label}
    </a>
  )
  if (section === strategySection) {
    return (
      <nav className="section-tabs" aria-label={section.label}>
        <div className="strategy-switcher">
          {section.groups.flatMap(group => group.links.map(link))}
        </div>
      </nav>
    )
  }
  return (
    <nav className="section-tabs" aria-label={section.label}>
      {section.groups.map((group) => (
        <div className="tab-group" key={group.links[0][0]} role="group" aria-label={group.label}>
          <div className="work-tabs">
            {group.links.filter(([id]) => id !== 'audit' || demo || session?.can_read_audit === true).map(link)}
          </div>
        </div>
      ))}
    </nav>
  )
}

// The first line under the header: where the screen is in the menu. It starts at the left on every screen.
export function Crumb({ screen, note, always }: { screen: string; note?: string; always?: boolean }) {
  const path = pathOf(screen)
  return (
    <div className="crumb">
      <ol className="crumb-path" aria-label="현재 위치">
        {path.map((step, i) => (
          <li key={step} aria-current={i === path.length - 1 ? 'page' : undefined}>
            {step}
          </li>
        ))}
      </ol>
      {note && (
        <small className={'crumb-note' + (always ? ' always' : '')} aria-hidden={always ? undefined : true}>
          {note}
        </small>
      )}
    </div>
  )
}
// The return of a detail screen: an arrow button just before the title. Its name says where it leads.
export function BackLink({ label, href, onClick }: { label: string; href?: string; onClick?: (event: MouseEvent<HTMLElement>) => void }) {
  const arrow = <span aria-hidden="true">←</span>
  return href ? (
    <a className="work-parent back-button" href={href} aria-label={label} title={label} onClick={onClick}>
      {arrow}
    </a>
  ) : (
    <button type="button" className="work-parent back-button" aria-label={label} title={label} onClick={onClick}>
      {arrow}
    </button>
  )
}

export function Frame({
  screen,
  title,
  params,
  caption = '예시 데이터 / 2026.11.27',
  scope,
  children,
}: {
  // What the whole screen is about, such as the account. It sits at the right end of the title row.
  scope?: ReactNode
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
      <Crumb screen={screen} note={tabs || scope ? caption : undefined} always={!!scope} />
      <div className="page-head">
        {back && <BackLink href={back[0]} label={back[1]} />}
        <h1 ref={heading} tabIndex={-1}>
          {title}
        </h1>
        {/* A screen without a caption keeps no empty line for one. */}
        {scope ? <div className="head-scope">{scope}</div> : caption ? <small>{caption}</small> : null}
        {tabs && <SectionTabs screen={screen} params={params} />}
      </div>
      {children}
    </main>
  )
}

// A sheet is an add or edit form shown as a modal over the list it adds to. The address stays its own, so a link or a reload opens the same form.
export function Sheet({ screen, title, params, caption, children }: { screen: string; title: string; params: URLSearchParams; caption?: string; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const back = backLink(screen, params)
  useLayoutEffect(() => {
    const d = dialog.current!
    const before = document.title
    if (!d.open) d.showModal()
    // Start in the form, not on the close button.
    d.querySelector<HTMLElement>('.sheet-body input, .sheet-body select, .sheet-body textarea')?.focus()
    document.title = title + ' | StockPilot'
    return () => {
      document.title = before
      d.close()
    }
  }, [title])
  const leave = () => {
    location.hash = (back?.[0] ?? '#/dashboard').slice(1)
  }
  return (
    <dialog
      ref={dialog}
      className="sheet work-page"
      data-screen={screen}
      aria-labelledby="sheet-title"
      onCancel={(e) => {
        e.preventDefault()
        leave()
      }}
    >
      <div className="sheet-head">
        <h2 id="sheet-title">{title}</h2>
        <button type="button" className="quiet" aria-label="닫기" title="닫기" onClick={leave}>
          <span aria-hidden="true">×</span>
        </button>
      </div>
      <div className="sheet-body">
        {caption && <p className="help">{caption}</p>}
        {children}
      </div>
    </dialog>
  )
}
