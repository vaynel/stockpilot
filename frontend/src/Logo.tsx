// The StockPilot mark: a price candle that is also the body of a plane climbing to the right.
// It carries no red or blue, which mean up and down here. public/favicon.svg is the same drawing, thicker for 16px.
export function Logo() {
  return (
    <svg className="brand-mark" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="7" fill="#0f172a" />
      <g transform="rotate(45 16 16)">
        <path fill="#94a3b8" d="M13 12 4.3 17.7a1.4 1.4 0 0 0 1.3 2.45L13 17.6zM19 12l8.7 5.7a1.4 1.4 0 0 1-1.3 2.45L19 17.6z" />
        <path d="M16 3.6v24.8" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
        <rect x="13" y="8.5" width="6" height="14" rx="2" fill="#fff" />
      </g>
    </svg>
  )
}
