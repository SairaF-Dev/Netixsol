import { useQuery } from '@tanstack/react-query'
import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api, type ConceptProgress } from '../../api'
import { Legend, Squares, byLecture, masteredIn } from '../../components/SkillMap'
import { levelLabel, levelOf, minutes } from '../../format'

export default function PathPage() {
  const prog = useQuery({ queryKey: ['progress'], queryFn: api.progress })
  const plan = useQuery({ queryKey: ['path'], queryFn: api.path })
  if (prog.isLoading || plan.isLoading) return <div className="page" aria-busy="true"><div className="skeleton" style={{ height: 400 }} /></div>
  const err = prog.error ?? plan.error
  if (err) return <div className="page"><p className="error-box">{(err as Error).message}</p></div>

  const concepts = prog.data!.concepts
  const lectures = byLecture(concepts)
  const mastered = concepts.filter((c) => levelOf(c.p_known, c.mastered) === 'mastered').length
  // the lecture to open: the one holding the next concept to learn
  const next = concepts.find((c) => c.kind === 'learn' && c.status === 'ready' && !c.mastered)
  const openId = next?.lecture_id ?? lectures.find((l) => masteredIn(l) < l.concepts.length)?.id

  return (
    <div className="page path-page">
      <header className="page-head">
        <h1>Your path</h1>
        <p className="muted num">
          {mastered} of {concepts.length} concepts mastered · about {minutes(plan.data!.total_minutes)} to go.
          Concepts you probably know are a quick check, not a full lesson.
        </p>
      </header>
      <Legend />

      <div className="lectures">
        {lectures.map((l) => {
          const left = l.concepts.filter((c) => levelOf(c.p_known, c.mastered) !== 'mastered')
          const mins = left.reduce((s, c) => s + (c.est_minutes ?? 0), 0)
          return (
            <details key={l.id} className="lecture panel" open={l.id === openId}>
              <summary>
                <ChevronRight size={16} strokeWidth={1.5} className="chev" aria-hidden="true" />
                <span className="lec-name">{l.label}</span>
                <Squares concepts={l.concepts} />
                <span className="small muted num lec-count">
                  {masteredIn(l)} of {l.concepts.length} mastered{left.length ? ` · ${minutes(mins)} left` : ''}
                </span>
              </summary>
              <ol className="rows">
                {l.concepts.map((c) => <ConceptRow key={c.id} c={c} />)}
              </ol>
            </details>
          )
        })}
      </div>
    </div>
  )
}

function ConceptRow({ c }: { c: ConceptProgress }) {
  const lvl = levelOf(c.p_known, c.mastered)
  const locked = lvl !== 'mastered' && c.status.startsWith('after ')
  const to = `/student/question?concept=${c.id}`
  return (
    <li className={`row path-row${locked ? ' is-locked' : ''}`}>
      <div className="path-name">
        <span>{c.name}</span>
        <span className="small muted">{lvl === 'mastered' ? 'Done' : locked ? `First: ${c.status.slice(6)}` : 'Ready'}</span>
      </div>
      <span className={`lvl-word lvl-${lvl}`}><span className={`sq lvl-${lvl}`} aria-hidden="true" /> {levelLabel(lvl)}</span>
      <span className="small muted num path-min">{lvl !== 'mastered' && c.est_minutes != null ? minutes(c.est_minutes) : ''}</span>
      <span className="path-action">
        {lvl === 'mastered' ? <Link className="btn btn-ghost btn-sm" to={to}>Review</Link>
          : locked ? <Link className="btn btn-ghost btn-sm muted" to={to} title="You can open it, but the concepts before it come first">Preview</Link>
            : <Link className="btn btn-sm" to={to}>{c.kind === 'quick check' ? 'Check' : 'Start'}</Link>}
      </span>
    </li>
  )
}
