// "cs50p-l0: Functions, Variables" -> "CS50P Lecture 0: Functions, Variables"
export function lessonLabel(raw: string): string {
  const m = raw.match(/^(cs50p|mit6001)-l(\d+):\s*(.*)$/)
  if (!m) return raw
  const course = m[1] === 'cs50p' ? 'CS50P' : 'MIT 6.0001'
  return `${course} Lecture ${m[2]}: ${m[3]}`
}

export function minutes(m: number): string {
  if (m < 1) return 'under a minute'
  if (m < 60) return `${Math.round(m)} min`
  const h = m / 60
  return `${h.toFixed(h < 10 ? 1 : 0)} h`
}

// One 4-step scale everywhere a student sees mastery (Path, Today, questions): words, never P(known).
export type Level = 'new' | 'getting' | 'probably' | 'mastered'
export const LEVELS: { key: Level; label: string }[] = [
  { key: 'new', label: 'New to you' }, { key: 'getting', label: 'Getting there' },
  { key: 'probably', label: 'Probably known' }, { key: 'mastered', label: 'Mastered' },
]
// "Mastered" comes ONLY from the mastery rule (P(known) >= 0.95 AND 3 right in a row, decided on
// the server). A high estimate alone is "Probably known", so every page counts mastery the same way.
export function levelOf(p: number | null, mastered = false): Level {
  if (mastered) return 'mastered'
  if ((p ?? 0) >= 0.8) return 'probably'
  if ((p ?? 0) >= 0.4) return 'getting'
  return 'new'
}
export const levelLabel = (l: Level) => LEVELS.find((x) => x.key === l)!.label

// P(known) in words, so a number is never the only signal
export function knownLabel(p: number): string {
  if (p >= 0.8) return 'Probably known'           // 'Mastered' needs the mastery rule, not a number
  if (p >= 0.4) return 'Getting there'
  return 'New to you'
}

export function ago(ts: number): string {
  const s = Math.max(0, Date.now() / 1000 - ts)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return new Date(ts * 1000).toLocaleDateString()
}

/** True while the user types in a text field: page shortcuts (j/k, 1-3, x, c) must not fire then.
 *  Safe for any event target (window, document, an element). Checkboxes do not count as typing. */
export function typingIn(e: KeyboardEvent): boolean {
  const t = e.target
  return t instanceof Element && !!t.closest('textarea, select, input:not([type="checkbox"]), [contenteditable="true"]')
}
