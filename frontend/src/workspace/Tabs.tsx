import type { MouseEventHandler } from 'react'

type CommonItem = { label: string; shortLabel?: string }
type LinkItem = CommonItem & { href: string; current?: 'page' | 'location' }
type ViewItem = CommonItem & { selected: boolean; select: () => void }

type Props = { label: string } & (
  | { links: LinkItem[]; onNavigate?: MouseEventHandler<HTMLAnchorElement> }
  | { views: ViewItem[] }
)

function caption(item: CommonItem) {
  return item.shortLabel ? <>
    <span className="sp-tab-full">{item.label}</span><span className="sp-tab-short">{item.shortLabel}</span>
  </> : item.label
}

export function Tabs(props: Props) {
  if ('links' in props) return (
    <nav className="sp-tabs" aria-label={props.label}>
      {props.links.map(item => <a className="sp-tab" key={item.href} href={item.href} aria-current={item.current}
        aria-label={item.shortLabel ? item.label : undefined} onClick={props.onNavigate}>{caption(item)}</a>)}
    </nav>
  )
  return (
    <div className="sp-tabs" role="group" aria-label={props.label}>
      {props.views.map(item => <button className="sp-tab" key={item.label} type="button" onClick={item.select}
        aria-label={item.shortLabel ? item.label : undefined} aria-pressed={item.selected}>{caption(item)}</button>)}
    </div>
  )
}

export function ReportTabs({ detailed, onChange }: { detailed: boolean; onChange: (detailed: boolean) => void }) {
  return <Tabs label="리포트 보기" views={[
    { label: '상세 지표', selected: detailed, select: () => onChange(true) },
    { label: '분석 본문', selected: !detailed, select: () => onChange(false) },
  ]} />
}
