import { useState, type ReactNode } from 'react'

import { ReportTabs } from '../workspace/Tabs'

export function ReportView({
  article,
  indicators,
  defaultDetailed = true,
}: {
  article?: ReactNode
  indicators: ReactNode
  defaultDetailed?: boolean
}) {
  const [expanded, setExpanded] = useState(defaultDetailed)
  if (!article) return indicators
  return (
    <>
      <div className="report-view-bar">
        <ReportTabs detailed={expanded} onChange={setExpanded} />
      </div>
      {expanded ? indicators : article}
    </>
  )
}
