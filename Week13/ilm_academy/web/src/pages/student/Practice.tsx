import { useQuery } from '@tanstack/react-query'
import { ChevronRight } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, type ExerciseStatus, type ExerciseSummary } from '../../api'

type Filter = 'all' | 'new' | 'tried' | 'passed'
const stateOf = (s?: ExerciseStatus): Exclude<Filter, 'all'> => (!s ? 'new' : s.passed_all ? 'passed' : 'tried')

function Status({ s }: { s?: ExerciseStatus }) {
  const st = stateOf(s)
  if (st === 'new') return <span className="small muted ex-status">Not started</span>
  if (st === 'passed') return <span className="pill pill-ok ex-status">Passed 10/10</span>
  return (
    <span className="pill pill-warn ex-status num">
      {s!.best_mark != null ? `Best ${s!.best_mark}/10` : 'Tried'} · {s!.tries} {s!.tries === 1 ? 'try' : 'tries'}
    </span>
  )
}

export default function Practice() {
  const [params, setParams] = useSearchParams()
  const concept = params.get('concept')
  const list = useQuery({ queryKey: ['exercises'], queryFn: api.exercises })
  const prog = useQuery({ queryKey: ['progress'], queryFn: api.progress })
  const filter = (params.get('show') as Filter) || 'all'
  const status = prog.data?.exercises ?? {}

  if (list.isLoading) return <div className="page" aria-busy="true"><div className="skeleton" style={{ height: 320 }} /></div>
  if (list.isError) return <div className="page"><p className="error-box">{(list.error as Error).message}</p></div>

  const all = list.data!
  const byConcept = concept ? all.filter((e) => e.concept_id === concept) : all
  const shown = filter === 'all' ? byConcept : byConcept.filter((e) => stateOf(status[e.id]) === filter)
  const count = (f: Filter) => (f === 'all' ? byConcept.length : byConcept.filter((e) => stateOf(status[e.id]) === f).length)
  const setFilter = (f: Filter) => {
    const next = new URLSearchParams(params)
    if (f === 'all') next.delete('show'); else next.set('show', f)
    setParams(next)
  }
  const groups = new Map<string, ExerciseSummary[]>()
  for (const e of shown) {
    const k = e.lesson ?? 'Other'
    groups.set(k, [...(groups.get(k) ?? []), e])
  }

  return (
    <div className="page">
      <header className="page-head">
        <h1>Coding exercises</h1>
        <p className="muted">
          Write a function, run it, and see which tests pass. Hidden tests check cases the task
          describes; you'll see how they failed, not what they are.
        </p>
      </header>

      {concept && (
        <div className="filter-bar">
          <span className="pill pill-accent">{all.find((e) => e.concept_id === concept)?.concept ?? concept}</span>
          <button className="btn btn-ghost" onClick={() => setParams({})}>Show all {all.length}</button>
        </div>
      )}

      {concept && (
        <div className="panel q-link">
          <div>
            <h2>Questions on this concept</h2>
            <p className="small muted">Short questions with instant feedback; your mastery updates as you answer.</p>
          </div>
          <Link className="btn btn-primary" to={`/student/question?concept=${concept}`}>Start questions</Link>
        </div>
      )}

      <div className="chips" role="group" aria-label="Show exercises">
        {([['all', 'All'], ['new', 'Not started'], ['tried', 'Tried'], ['passed', 'Passed']] as [Filter, string][]).map(([f, label]) => (
          <button key={f} className="chip" aria-pressed={filter === f} onClick={() => setFilter(f)}>
            {label} <span className="num muted">{count(f)}</span>
          </button>
        ))}
      </div>

      {!concept && shown.length === 0 && <p className="muted">No exercises here yet.</p>}

      {concept && shown.length === 0 && (
        <p className="muted">There is no coding exercise for this concept; the questions above cover it.</p>
      )}

      {[...groups.entries()].map(([lesson, items]) => {
        const passed = items.filter((e) => stateOf(status[e.id]) === 'passed').length
        return (
        <details key={lesson} className="lecture panel" open={filter !== 'all' || passed < items.length}>
          <summary>
            <ChevronRight size={16} strokeWidth={1.5} className="chev" aria-hidden="true" />
            <span className="lec-name">{lesson}</span>
            <span className="small muted num lec-count">{passed} of {items.length} passed</span>
          </summary>
          <ul className="rows">
            {items.map((e) => (
              <li key={e.id} className="row ex-row">
                <Link to={`/student/exercise/${e.id}`} className="ex-link">
                  <code className="ex-fn">{e.function}</code>
                  <span className="small muted">{e.first_line}</span>
                </Link>
                <span className="small muted ex-concept">{e.concept} · Level {e.difficulty}</span>
                <Status s={status[e.id]} />
              </li>
            ))}
          </ul>
        </details>
        )
      })}
    </div>
  )
}
