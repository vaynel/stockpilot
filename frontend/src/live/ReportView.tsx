import { useState, type ReactNode } from 'react'

import { ReportTabs } from '../workspace/Tabs'

export function ReportView({ article, indicators }: { article?: ReactNode; indicators: ReactNode }) {
  const [expanded, setExpanded] = useState(false)
  if (!article) return indicators
  return <>
    <ReportTabs detailed={expanded} onChange={setExpanded} />
    {expanded ? indicators : article}
  </>
}
