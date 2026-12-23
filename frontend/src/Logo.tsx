// The StockPilot mark: a folded paper plane climbing to the right.
// It carries no red or blue, which mean up and down here. public/favicon.svg is the same drawing, larger for 16px.
export function Logo() {
  return (
    <svg className="brand-mark" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="7" fill="#0f172a" />
      <path fill="#fff" d="M26.5 5.5 5.5 14.5l7.5 3.7z" />
      <path fill="#94a3b8" d="M26.5 5.5 13 18.2v7.3l3.9-5.3 4.8 2.5z" />
    </svg>
  )
}
