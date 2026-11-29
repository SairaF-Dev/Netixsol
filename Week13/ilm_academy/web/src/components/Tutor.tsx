import { ArrowUp, Lightbulb, X } from 'lucide-react'
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { ApiError, api, type TutorReply } from '../api'
import { useMe } from '../auth'

// ---------------------------------------------------------------- state ----
// One place owns the tutor conversation and the hint ladder, so the ladder on the exercise page
// and the one in the tutor panel can never disagree about which rung comes next.
export interface ExerciseContext { exercise: string; fn: string; code: string; lastRun: string | null }
interface Msg { id: number; who: 'student' | 'tutor' | 'note'; text: string; reply?: TutorReply }
type Language = 'auto' | 'english' | 'urdulish'

interface TutorState {
  open: boolean
  setOpen: (v: boolean) => void
  context: ExerciseContext | null
  setContext: (c: ExerciseContext | null) => void
  msgs: Msg[]
  busy: boolean
  language: Language
  setLanguage: (l: Language) => void
  rung: Record<string, number>
  lastHint: Record<string, TutorReply | { note: string }>
  send: (text: string) => void
  hint: () => void
  /** kept for older callers: asks for the next hint (shown on the exercise page, not in a panel) */
  requestHint: () => void
}
const Ctx = createContext<TutorState | null>(null)

export const RUNGS = ['a question', 'the concept', 'part of a line', 'a similar example']

function useStored<T>(key: string, initial: T) {
  const [v, setV] = useState<T>(() => {
    try { return JSON.parse(sessionStorage.getItem(key) ?? 'null') ?? initial } catch { return initial }
  })
  useEffect(() => { sessionStorage.setItem(key, JSON.stringify(v)) }, [key, v])
  return [v, setV] as const
}

export function TutorProvider({ children }: { children: ReactNode }) {
  const { data: me } = useMe()
  const user = me?.username ?? 'anon'
  const [open, setOpen] = useState(false)
  const [context, setContext] = useState<ExerciseContext | null>(null)
  const [msgs, setMsgs] = useStored<Msg[]>(`ilm:tutor:${user}`, [])
  const [rung, setRung] = useStored<Record<string, number>>(`ilm:rung:${user}`, {})
  const [lastHint, setLastHint] = useStored<Record<string, TutorReply | { note: string }>>(`ilm:hint:${user}`, {})
  const [busy, setBusy] = useState(false)
  const [language, setLanguage] = useState<Language>('auto')
  const nextId = useRef(Date.now())

  const add = useCallback((m: Omit<Msg, 'id'>) =>
    setMsgs((xs) => [...xs, { ...m, id: nextId.current++ }].slice(-40)), [setMsgs])

  const send = useCallback(async (text: string) => {
    const message = text.trim()
    if (!message || busy) return
    add({ who: 'student', text: message })
    setBusy(true)
    try {
      const reply = await api.tutorAsk(message, language)
      add({ who: 'tutor', text: reply.text, reply })
    } catch (e) {
      add({ who: 'note', text: e instanceof ApiError ? e.message : 'The tutor could not answer just now.' })
    } finally {
      setBusy(false)
    }
  }, [busy, language, add])

  const hint = useCallback(async () => {
    if (!context || busy) return
    const ex = context.exercise
    const level = Math.min((rung[ex] ?? 0) + 1, 4)
    add({ who: 'student', text: level === 1 ? `Hint for ${context.fn}, please.` : `Another hint (${level} of 4: ${RUNGS[level - 1]}).` })
    setBusy(true)
    try {
      const reply = await api.tutorHint(ex, context.code, level, language)
      setRung((r) => ({ ...r, [ex]: reply.level ?? level }))
      setLastHint((h) => ({ ...h, [ex]: reply }))
      add({ who: 'tutor', text: reply.text, reply })
    } catch (e) {
      const note = e instanceof ApiError ? e.message : 'The tutor could not answer just now.'
      setLastHint((h) => ({ ...h, [ex]: { note } }))
      add({ who: 'note', text: note })
    } finally {
      setBusy(false)
    }
  }, [context, busy, rung, language, add, setRung, setLastHint])

  const value = useMemo(() => ({
    open, setOpen, context, setContext, msgs, busy, language, setLanguage, rung, lastHint, send, hint, requestHint: hint,
  }), [open, context, msgs, busy, language, rung, lastHint, send, hint])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

/** The tutor state if this page has a tutor (student area), else null (teacher area). */
export function useTutorOptional() {
  return useContext(Ctx)
}

export function useTutor() {
  const c = useContext(Ctx)
  if (!c) throw new Error('useTutor outside TutorProvider')
  return c
}

const STARTERS = [
  'Why does my function keep calling itself and never stop?',
  'print aur return mein kya farq hai?',
  'What type does input() give back?',
]

/** Tutor text: ```python fences -> <pre>, `code` -> <code>, blank lines -> paragraphs. No raw HTML. */
export function TutorText({ text }: { text: string }) {
  const parts = text.split(/```(?:python|py)?\s*\n?([\s\S]*?)```/g)
  return (
    <>
      {parts.map((part, i) =>
        i % 2 === 1 ? <pre key={i} className="code-block tutor-code">{part.replace(/\n$/, '')}</pre> :
          part.split(/\n{2,}/).filter((p) => p.trim()).map((para, j) => (
            <p key={`${i}-${j}`}>
              {para.split(/(`[^`]+`)/g).map((s, k) =>
                s.startsWith('`') && s.endsWith('`') && s.length > 1 ? <code key={k}>{s.slice(1, -1)}</code> : s)}
            </p>
          )))}
    </>
  )
}

function Sources({ reply }: { reply: TutorReply }) {
  if (!reply.sources.length) return null
  return (
    <ul className="sources">
      {reply.sources.map((s) => <li key={s.url}><a href={s.url} target="_blank" rel="noreferrer">{s.title}</a></li>)}
    </ul>
  )
}

function Ladder({ level }: { level: number }) {
  return (
    <ol className="ladder" aria-label="Hint ladder">
      {RUNGS.map((r, i) => (
        <li key={r} className={i < level ? 'is-done' : i === level ? 'is-next' : ''}>
          <span className="num">{i + 1}</span> {r}
        </li>
      ))}
    </ol>
  )
}

const nextLabel = (level: number) =>
  level === 0 ? 'Get a hint' : level >= 4 ? 'All 4 hints used' : `Next hint: ${RUNGS[level]}`

// ---------------------------------------------------------------- on the exercise page ----
/** "Stuck?": the hint ladder in the task column, with the latest hint right there. */
export function StuckBox({ exercise }: { exercise: string }) {
  const { rung, lastHint, hint, busy, setOpen, context } = useTutor()
  const level = rung[exercise] ?? 0
  const last = lastHint[exercise]
  const ready = context?.exercise === exercise
  return (
    <section className="stuck" aria-labelledby="stuck-h">
      <h2 id="stuck-h" className="label">Stuck?</h2>
      <Ladder level={level} />
      {last && 'note' in last && <p className="note note-warn small">{last.note}</p>}
      {last && 'text' in last && (
        <div className="stuck-hint" aria-live="polite">
          <p className="small muted">Hint {last.level ?? level} of 4 · {last.level_name ?? RUNGS[level - 1]}</p>
          <TutorText text={last.text} />
          <Sources reply={last} />
        </div>
      )}
      <div className="stuck-actions">
        <button className="btn" onClick={hint} disabled={!ready || busy || level >= 4}>
          <Lightbulb size={16} strokeWidth={1.5} /> {busy ? 'Thinking…' : nextLabel(level)}
        </button>
        <button className="btn btn-ghost" onClick={() => setOpen(true)}>Ask a question</button>
      </div>
      <p className="small muted">Hints, not solutions: each one goes a step further.</p>
    </section>
  )
}

// ---------------------------------------------------------------- panel ----
export function TutorPanel() {
  const { open, setOpen, context, msgs, busy, language, setLanguage, rung, send, hint } = useTutor()
  const [input, setInput] = useState('')
  const listRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: 'smooth' })
  }, [msgs, busy, open])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, setOpen])

  function submit(text: string) {
    if (!text.trim() || busy) return
    setInput('')
    send(text)
  }

  if (!open) return null
  const level = context ? rung[context.exercise] ?? 0 : 0

  return (
    <aside className="tutor" role="dialog" aria-label="Tutor" aria-modal="false">
      <header className="tutor-head">
        <div>
          <h2>Tutor</h2>
          <p className="small muted">Answers from the course lectures. Hints, not solutions.</p>
        </div>
        <button className="btn btn-ghost" onClick={() => setOpen(false)} aria-label="Close the tutor"><X size={18} strokeWidth={1.5} /></button>
      </header>

      {context && (
        <div className="tutor-context">
          <p className="small"><span className="muted">About</span> <code>{context.fn}</code>{context.lastRun ? <span className="muted"> · last run {context.lastRun}</span> : null}</p>
          <Ladder level={level} />
          <button className="btn" onClick={hint} disabled={busy || level >= 4}>{nextLabel(level)}</button>
        </div>
      )}

      <div className="tutor-msgs" ref={listRef} aria-live="polite">
        {msgs.length === 0 && (
          <div className="tutor-empty">
            <p className="muted small">Ask about anything in the course, in English or UrduLish. For example:</p>
            {STARTERS.map((s) => <button key={s} className="starter" onClick={() => submit(s)}>{s}</button>)}
          </div>
        )}
        {msgs.map((m) => (
          <div key={m.id} className={`msg msg-${m.who}`}>
            {m.who === 'tutor' ? <TutorText text={m.text} /> : <p>{m.text}</p>}
            {m.reply?.level && <p className="small muted">Hint {m.reply.level} of 4 · {m.reply.level_name}</p>}
            {m.reply && <Sources reply={m.reply} />}
          </div>
        ))}
        {busy && <div className="msg msg-tutor"><p className="muted">Thinking…</p></div>}
      </div>

      <form className="tutor-input" onSubmit={(e) => { e.preventDefault(); submit(input) }}>
        <label className="visually-hidden" htmlFor="tutor-q">Your question</label>
        <textarea
          id="tutor-q" rows={2} value={input} maxLength={1500} placeholder="Ask a question"
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(input) } }}
        />
        <div className="tutor-input-bar">
          <select aria-label="Reply language" value={language} onChange={(e) => setLanguage(e.target.value as Language)}>
            <option value="auto">Reply in my language</option>
            <option value="english">English</option>
            <option value="urdulish">UrduLish</option>
          </select>
          <button className="btn btn-primary" type="submit" disabled={busy || !input.trim()} aria-label="Send">
            <ArrowUp size={16} strokeWidth={2} />
          </button>
        </div>
      </form>
    </aside>
  )
}
