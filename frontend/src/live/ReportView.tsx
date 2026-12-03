import { useState, type ReactNode } from 'react'

export function ReportView({ article, indicators }: { article?: ReactNode; indicators: ReactNode }) {
  const [expanded, setExpanded] = useState(false)
  if (!article) return indicators
  return <>
    <button type="button" className="secondary" aria-pressed={expanded} onClick={() => setExpanded(!expanded)}>
      {expanded ? '분석 본문 보기' : '상세 지표 보기'}
    </button>
    {expanded ? indicators : article}
  </>
}
