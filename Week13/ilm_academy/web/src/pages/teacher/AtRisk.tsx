import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { teacherApi, type RiskStudent } from '../../api'
import { ago, typingIn } from '../../format'

type Level = 'all' | 'high' | 'medium'

/**
 * At risk as a triage inbox (UI phase 4): grouped by reason, the action said ONCE per group,
 * compact rows, select + bulk "mark contacted", keyboard (j/k move, x select, c contacted).
 * Contacted marks live on the server with the teacher's name, so every teacher sees them.
 */
export default function AtRisk() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: ['at-risk'], queryFn: teacherApi.atRisk })
  const [level, setLevel] = useState<Level>('high')
  const [showDone, setShowDone] = useState(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [focus, setFocus] = useState(0)
  const rowRefs = useRef<(HTMLTableRowElement | null)[]>([])

  const mark = useMutation({
    mutationFn: ({ ids, done }: { ids: string[]; done: boolean }) => teacherApi.setContacted(ids, done),
    onSuccess: () => { setSelected(new Set()); qc.invalidateQueries({ queryKey: ['at-risk'] }) },
  })

  const all = q.data?.students ?? []
  const contacted = q.data?.contacted ?? {}
  const shown = useMemo(() => all.filter((s) => (level === 'all' || s.level === level) && (showDone || !contacted[s.student_id])),
    [all, level, showDone, contacted])
  const groups = useMemo(() => {
    const m = new Map<string, RiskStudent[]>()
    for (const s of shown) m.set(s.reason, [...(m.get(s.reason) ?? []), s])
    return [...m.entries()].sort((a, b) => b[1].length - a[1].length)
  }, [shown])
  const flat = groups.flatMap(([, ss]) => ss)

  // keyboard triage, ignored while typing in a field
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (typingIn(e) || e.ctrlKey || e.metaKey || e.altKey) return
      const s = flat[focus]
      if (e.key === 'j' || e.key === 'ArrowDown') { e.preventDefault(); setFocus((f) => Math.min(f + 1, flat.length - 1)) }
      else if (e.key === 'k' || e.key === 'ArrowUp') { e.preventDefault(); setFocus((f) => Math.max(f - 1, 0)) }
      else if (e.key === 'x' && s) toggle(s.student_id)
      else if (e.key === 'c' && s) mark.mutate({ ids: selected.size ? [...selected] : [s.student_id], done: !contacted[s.student_id] || selected.size > 0 })
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })
  useEffect(() => { rowRefs.current[focus]?.scrollIntoView({ block: 'nearest' }) }, [focus])
  useEffect(() => { setFocus(0) }, [level, showDone])

  if (q.isLoading) return <div className="page wide" aria-busy="true"><div className="skeleton" style={{ height: 480 }} /></div>
  if (q.isError) return <div className="page"><p className="error-box">{(q.error as Error).message}</p></div>

  function toggle(id: string) {
    setSelected((cur) => { const n = new Set(cur); if (n.has(id)) n.delete(id); else n.add(id); return n })
  }
  const setMany = (ids: string[], on: boolean) =>
    setSelected((cur) => { const n = new Set(cur); ids.forEach((i) => (on ? n.add(i) : n.delete(i))); return n })
  const count = (l: Level) => all.filter((s) => (l === 'all' || s.level === l) && (showDone || !contacted[s.student_id])).length
  const doneCount = all.filter((s) => contacted[s.student_id]).length
  let idx = -1

  return (
    <div className="page wide atrisk">
      <header className="page-head">
        <h1>At-risk students</h1>
        <p className="muted">
          Week {q.data!.week} checkpoint, ranked by the dropout model. <strong>High:</strong> call within 24 hours.{' '}
          <strong>Medium:</strong> a personal nudge. {doneCount} of {all.length} contacted so far.
        </p>
      </header>

      <div className="toolbar">
        <div className="seg" role="group" aria-label="Risk level">
          {(['high', 'medium', 'all'] as Level[]).map((l) => (
            <button key={l} className="seg-btn" aria-pressed={level === l} onClick={() => setLevel(l)}>
              {l === 'all' ? 'All' : l === 'high' ? 'High' : 'Medium'} <span className="num muted">{count(l)}</span>
            </button>
          ))}
        </div>
        <label className="check-label small">
          <input type="checkbox" checked={showDone} onChange={(e) => setShowDone(e.target.checked)} /> Show contacted
        </label>
        <span className="small muted kbd-legend hide-sm"><kbd>j</kbd>/<kbd>k</kbd> move · <kbd>x</kbd> select · <kbd>c</kbd> contacted</span>
      </div>

      {selected.size > 0 && (
        <div className="bulk-bar" role="region" aria-label="Selected students">
          <span className="num"><strong>{selected.size}</strong> selected</span>
          <button className="btn btn-primary btn-sm" onClick={() => mark.mutate({ ids: [...selected], done: true })} disabled={mark.isPending}>
            Mark contacted
          </button>
          <button className="btn btn-ghost btn-sm" onClick={() => setSelected(new Set())}>Clear</button>
        </div>
      )}

      {groups.length === 0 && (
        <div className="panel empty"><p className="muted">Nobody left here{!showDone && doneCount ? ': everyone in this view has been contacted' : ''}.</p></div>
      )}

      {groups.map(([reason, ss]) => {
        const ids = ss.map((s) => s.student_id)
        const allSel = ids.every((i) => selected.has(i))
        return (
          <section key={reason} className="risk-group panel" aria-labelledby={`g-${reason}`}>
            <header className="risk-group-head">
              <label className="check-label">
                <input type="checkbox" checked={allSel} onChange={() => setMany(ids, !allSel)} aria-label={`Select all ${ss.length} ${reason}`} />
              </label>
              <div>
                <h2 id={`g-${reason}`} className="risk-reason">{reason} <span className="num muted">{ss.length}</span></h2>
                <p className="small"><span className="muted">Suggested:</span> {ss[0].action}</p>
              </div>
            </header>
            <table className="data compact">
              <thead className="visually-hidden">
                <tr><th>Select</th><th>Student</th><th>Risk</th><th>Why</th><th>Last answer</th><th>Last 10</th><th>Contacted</th></tr>
              </thead>
              <tbody>
                {ss.map((s) => {
                  idx += 1
                  const i = idx
                  const done = contacted[s.student_id]
                  return (
                    <tr key={s.student_id} ref={(el) => { rowRefs.current[i] = el }}
                      className={`${done ? 'is-done' : ''}${i === focus ? ' is-focus' : ''}`} onClick={() => setFocus(i)}>
                      <td className="cell-check">
                        <input type="checkbox" checked={selected.has(s.student_id)} onChange={() => toggle(s.student_id)} aria-label={`Select ${s.student_id}`} />
                      </td>
                      <td><span className="mono">{s.student_id}</span> <span className="small muted">§{s.section} · {s.mastered} mastered</span></td>
                      <td><span className={`pill ${s.level === 'high' ? 'pill-bad' : 'pill-warn'}`}>{s.level === 'high' ? 'High' : 'Medium'}</span></td>
                      <td className="small why-cell">{s.why.join('; ')}</td>
                      <td className="num small">{s.days_since_last === 0 ? 'today' : `${s.days_since_last} d ago`}</td>
                      <td className="num small">{s.acc_last10 == null ? '–' : `${Math.round(s.acc_last10 * 10)}/10`}</td>
                      <td className="cell-action">
                        {done ? (
                          <button className="btn btn-sm btn-ghost" onClick={() => mark.mutate({ ids: [s.student_id], done: false })}
                            title={`by ${done.teacher}, ${ago(done.at)}`}>Contacted ✓</button>
                        ) : (
                          <button className="btn btn-sm" onClick={() => mark.mutate({ ids: [s.student_id], done: true })}>Contacted</button>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </section>
        )
      })}
    </div>
  )
}
