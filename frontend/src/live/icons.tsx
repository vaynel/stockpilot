// Line icons for actions that sit beside their target. The action's name goes in aria-label and title, never in the icon.
const paths = {
  refresh: ['M20 11a8 8 0 1 0-2.3 5.7', 'M20 4v7h-7'],
  link: ['M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1', 'M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1'],
  key: ['M2 15.5a5.5 5.5 0 1 0 11 0a5.5 5.5 0 1 0-11 0', 'M21 2l-9.6 9.6', 'M15.5 7.5l3 3L22 7l-3-3'],
  unlink: ['M9 17H7a5 5 0 0 1 0-10h2', 'M15 7h2a5 5 0 0 1 0 10h-2', 'M4 4l16 16'],
  // A gear: settings. A circle with a tick: check that something still works.
  gear: ['M12 9a3 3 0 1 0 0 6a3 3 0 1 0 0-6', 'M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3a1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1-1.5a1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8a1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1a1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3h.1a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5a1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8v.1a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z'],
  check: ['M3 12a9 9 0 1 0 18 0a9 9 0 1 0-18 0', 'M8 12.5l3 3l5-6'],
  plus: ['M12 5v14', 'M5 12h14'],
  prev: ['M15 5l-7 7l7 7'],
  next: ['M9 5l7 7l-7 7'],
  // A paper plane: send a test message now.
  send: ['M21 3L10 14', 'M21 3l-7 18l-4-7l-7-4z'],
  // Two arrows, one up and one down: money in and money out.
  transfer: ['M7 20V4', 'M3 8l4-4l4 4', 'M17 4v16', 'M13 16l4 4l4-4'],
  trash: ['M4 7h16', 'M9 7V4h6v3', 'M6 7l1 13h10l1-13', 'M10 11v6', 'M14 11v6'],
  // A box with a lid: put away in the archive, out of the list but kept.
  archive: ['M3 4h18v4H3z', 'M5 8v12h14V8', 'M10 12h4'],
}
export function Icon({ name }: { name: keyof typeof paths }) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {paths[name].map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  )
}
