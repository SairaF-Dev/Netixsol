import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { teacherApi, type Heatmap } from '../../api'

const pct = (x: number) => `${Math.round(x * 100)}%`

/** "+1 pts vs week 2": a change always says what it is compared with. */
function Trend({ now, before, unit, week }: { now: number; before: number; unit: 'pts' | 'num'; week: number }) {
  const d = unit === 'pts' ? Math.round((now - before) * 100) : Math.round((now - before) * 10) / 10
  const sign = d > 0 ? '+' : d < 0 ? '−' : '±'
  return <span className={`trend ${d > 0 ? 'up' : d < 0 ? 'down' : ''}`}>{sign}{Math.abs(d)}{unit === 'pts' ? ' pts' : ''} vs week {week}</span>
}

export default function Overview() {
  const q = useQuery({ queryKey: ['overview'], queryFn: teacherApi.overview })
  if (q.isLoading) return <div className="page wide" aria-busy="true"><div className="skeleton" style={{ height: 520 }} /></div>
  if (q.isError) return <div className="page"><p className="error-box">{(q.error as Error).message}</p></div>
  const o = q.data!
  const lw = o.last_week

  return (
    <div className="page wide">
      <header className="page-head">
        <h1>Class overview</h1>
        <p className="muted num">
          Week {o.week} · {o.in_class.toLocaleString()} students still enrolled of {o.enrolled.toLocaleString()}
          {' '}({o.left_before_week} left before week {o.week}{lw ? `; ${lw.in_class - o.in_class} of them during week ${lw.week}` : ''})
        </p>
      </header>

      <dl className="stats">
        <div className="stat">
          <dt>Active this week</dt>
          <dd className="num">{o.active_this_week}</dd>
          <span className="small muted">{pct(o.active_this_week / o.in_class)} of the class{lw && <> · <Trend now={o.active_this_week / o.in_class} before={lw.active / lw.in_class} unit="pts" week={lw.week} /></>}</span>
        </div>
        <div className="stat">
          <dt>At risk of dropping out</dt>
          <dd className="num"><Link to="/teacher/at-risk">{o.high} high · {o.medium} medium</Link></dd>
          <span className="small muted">top 10% and next 20% by risk</span>
        </div>
        <div className="stat">
          <dt>Concepts mastered</dt>
          <dd className="num">{o.avg_mastered} <span className="muted small">of {o.concepts_total}, on average</span></dd>
          <span className="small muted">{lw ? <Trend now={o.avg_mastered} before={lw.avg_mastered} unit="num" week={lw.week} /> : '3 right in a row and P(known) 0.95 or more'}</span>
        </div>
        <div className="stat">
          <dt>Review queue</dt>
          <dd className="num"><Link to="/teacher/review">{o.review_open} open</Link></dd>
          <span className="small muted">similarity, low marks, flags</span>
        </div>
      </dl>

      <section aria-labelledby="weak-h">
        <h2 id="weak-h" className="label">Weakest concepts this week</h2>
        <p className="small muted">Among concepts at least 20% of the class has practised.</p>
        <ul className="rows panel weak-list">
          {o.weakest.map((w) => (
            <li key={w.id} className="row">
              <span>{w.name}</span>
              <span className="known">
                <span className="known-bar wide-bar" aria-hidden="true"><span style={{ width: pct(w.known) }} /></span>
                <span className="small num">{pct(w.known)} likely know it</span>
              </span>
              <span className="small muted num weak-practised">{pct(w.practised)} have practised it</span>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="heat-h">
        <h2 id="heat-h" className="label">Mastery by section and concept</h2>
        <p className="small muted">
          Each cell: the estimated share of the section who know the concept (BKT, from their answers so far).
          Concepts in course order. {o.section_note}
        </p>
        <HeatmapGrid h={o.heatmap} />
      </section>

      <p className="small muted">Data: {o.cohort}.</p>
    </div>
  )
}

const STEPS = [0.15, 0.3, 0.45, 0.6, 0.75, 0.9]

function shade(v: number): string {
  const i = STEPS.findIndex((s) => v < s)
  const level = i === -1 ? STEPS.length : i
  return `color-mix(in srgb, var(--accent) ${8 + level * 15}%, var(--surface))`
}

const HARD = 0.4
const lectureShort = (id?: string) => {
  const m = id?.match(/^(cs50p|mit6001)-l(\d+)$/)
  return m ? `${m[1] === 'cs50p' ? 'CS50P' : 'MIT'} ${m[2]}` : 'Other'
}

function HeatmapGrid({ h }: { h: Heatmap }) {
  const [hardOnly, setHardOnly] = useState(false)
  // class average per concept, to find the columns the whole class struggles with
  const avg = h.concepts.map((_, i) => h.sections.reduce((t, sec) => t + sec.values[i], 0) / h.sections.length)
  const cols = h.concepts.map((c, i) => ({ ...c, i, avg: avg[i] })).filter((c) => !hardOnly || c.avg < HARD)
  // lecture header: consecutive columns of the same lecture share one cell
  const groups: { lecture: string; span: number }[] = []
  for (const c of cols) {
    const l = lectureShort(c.lecture)
    const last = groups[groups.length - 1]
    if (last && last.lecture === l) last.span += 1
    else groups.push({ lecture: l, span: 1 })
  }
  const hardCount = avg.filter((a) => a < HARD).length
  return (
    <div className="heat-wrap panel">
      <label className="check-label small heat-toggle">
        <input type="checkbox" checked={hardOnly} onChange={(e) => setHardOnly(e.target.checked)} />
        Only concepts the class finds hard (under {pct(HARD)} know it on average): {hardCount}
      </label>
      <table className="heat">
        <thead>
          <tr className="heat-lectures">
            <th scope="col" className="heat-corner" />
            {groups.map((g, k) => <th key={k} scope="colgroup" colSpan={g.span} className="heat-lec">{g.lecture}</th>)}
          </tr>
          <tr>
            <th scope="col" className="heat-corner" />
            {cols.map((c) => (
              <th key={c.id} scope="col" className="heat-col"><span>{c.name}</span></th>
            ))}
          </tr>
        </thead>
        <tbody>
          {h.sections.map((sec) => (
            <tr key={sec.name}>
              <th scope="row" className="heat-row">{sec.name}<span className="small muted num"> · {sec.students}</span></th>
              {cols.map((c) => (
                <td key={c.id} style={{ background: shade(sec.values[c.i]) }}
                    title={`${sec.name} · ${c.name}: ${pct(sec.values[c.i])} likely know it`}>
                  <span className="visually-hidden">{pct(sec.values[c.i])}</span>
                </td>
              ))}
            </tr>
          ))}
          <tr className="heat-avg">
            <th scope="row" className="heat-row">Class</th>
            {cols.map((c) => (
              <td key={c.id} style={{ background: shade(c.avg) }} title={`Class · ${c.name}: ${pct(c.avg)} likely know it`}>
                <span className="visually-hidden">{pct(c.avg)}</span>
              </td>
            ))}
          </tr>
        </tbody>
      </table>
      <div className="heat-legend small muted">
        <span>Few know it</span>
        {[0.1, 0.25, 0.4, 0.55, 0.7, 0.85, 0.95].map((v) => <span key={v} className="heat-swatch" style={{ background: shade(v) }} />)}
        <span>Most know it</span>
      </div>
    </div>
  )
}
