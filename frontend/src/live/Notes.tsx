import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { api, explain, stamp } from './api'

// Sentences the server wrote for the investor to read: an explanation of a round or of a day, or questions for a day's journal.
// A rule writes them and the chosen AI rewrites them. They decide no order.
interface Note {
  lines: string[]
  writer: 'rule' | 'ai' | null
  ai_model: string | null
  warnings: string[]
  created_at: string | null
}
const writerText = (note: Note) => (note.writer === 'ai' ? 'AI가 씀' + (note.ai_model ? ' (' + note.ai_model + ')' : '') : '규칙이 씀') + ', ' + stamp(note.created_at)

// One card: the title, who wrote and when, and the button that makes the note at the right end of the same line.
// `path` is the note's address under /api. `control` sits just before the button, as the day of a day's explanation does.
export function NoteCard({ id, title, path, make, empty, numbered, control, footer }: { id: string; title: string; path: string; make: string; empty: string; numbered?: boolean; control?: ReactNode; footer?: ReactNode }) {
  const [note, setNote] = useState<Note | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    setNote(null)
    setError('')
    let current = true
    // A note that can not be read is the same as one not made yet: the button still offers to make it.
    api<Note>('GET', path).then(
      (next) => current && setNote(next),
      () => undefined,
    )
    return () => {
      current = false
    }
  }, [path])
  const lines = note?.lines ?? []
  const dropped = (note?.warnings ?? []).filter((w) => w.startsWith('ai_number') || w.startsWith('ai_line_unusable')).length
  const failed = (note?.warnings ?? []).some((w) => w.startsWith('ai:') || w === 'ai_too_few_lines')
  async function write() {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      setNote(await api<Note>('POST', path))
    } catch (reason) {
      setError(explain(reason))
    } finally {
      setBusy(false)
    }
  }
  const List = numbered ? 'ol' : 'ul'
  return (
    <section className="card note-card" aria-labelledby={id}>
      <div className="list-head">
        <h2 id={id}>{title}</h2>
        {!!lines.length && note && <small>{writerText(note)}</small>}
        {control}
        <button type="button" className={lines.length ? undefined : 'primary'} aria-disabled={busy} onClick={write}>
          {busy ? '만드는 중' : lines.length ? '다시 만들기' : make}
        </button>
      </div>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      {lines.length ? (
        <List className={'note-lines' + (numbered ? ' numbered' : '')} aria-label={title}>
          {lines.map((line, n) => (
            <li key={n}>{line}</li>
          ))}
        </List>
      ) : (
        !error && <p className="muted">{empty}</p>
      )}
      <p className="help" role="status">
        {failed ? 'AI가 쓰지 못해 규칙이 쓴 글을 보입니다.' : dropped ? 'AI가 쓴 글 가운데 받지 않은 숫자가 든 ' + dropped + '줄을 버렸습니다.' : ''}
      </p>
      {!!lines.length && footer}
    </section>
  )
}
