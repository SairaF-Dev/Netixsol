import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Check, CirclePlay, RotateCcw, Send, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, api, type Exercise as Ex, type Result, type RunMode, type Submission } from '../../api'
import { useMe } from '../../auth'
import CodeEditor from '../../components/CodeEditor'
import Inline from '../../components/Inline'
import { StuckBox, useTutor } from '../../components/Tutor'
import { ago } from '../../format'

type Tab = 'task' | 'code' | 'result'
const MAC = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)
const MOD = MAC ? '⌘' : 'Ctrl'

export default function ExercisePage() {
  const { id = '' } = useParams()
  const ex = useQuery({ queryKey: ['exercise', id], queryFn: () => api.exercise(id) })
  if (ex.isLoading) return <div className="page" aria-busy="true"><div className="skeleton" style={{ height: 420 }} /></div>
  if (ex.isError) return <div className="page"><p className="error-box">{(ex.error as Error).message}</p></div>
  return <Workspace ex={ex.data!} />
}

function useDraft(key: string, initial: string) {
  const [code, setCode] = useState(() => localStorage.getItem(key) ?? initial)
  const [savedAt, setSavedAt] = useState<Date | null>(null)
  useEffect(() => {
    const t = setTimeout(() => {
      localStorage.setItem(key, code)
      setSavedAt(new Date())
    }, 400)
    return () => clearTimeout(t)
  }, [key, code])
  return { code, setCode, savedAt }
}

function Workspace({ ex }: { ex: Ex }) {
  const { data: me } = useMe()
  const qc = useQueryClient()
  const draft = useDraft(`ilm:code:${me?.username}:${ex.id}`, ex.starter)
  const [tab, setTab] = useState<Tab>('code')
  const [runId, setRunId] = useState<string | null>(null)
  const [runMode, setRunMode] = useState<RunMode>('submit')
  const [runError, setRunError] = useState<string | null>(null)
  const started = useRef<number>(0)

  const run = useQuery<Submission>({
    queryKey: ['submission', runId],
    queryFn: () => api.submission(runId!),
    enabled: !!runId,
    refetchInterval: (q) => (q.state.data && ['done', 'error'].includes(q.state.data.status) ? false : 700),
  })
  const running = !!runId && (!run.data || ['queued', 'running'].includes(run.data.status))
  const hasResult = !!runId || !!runError

  // tell the tutor which exercise, code and last result the student is looking at
  const tutor = useTutor()
  const lastRun = run.data?.status === 'done' && run.data.result ? `${run.data.result.passed} of ${run.data.result.total} passed` : null
  useEffect(() => {
    tutor.setContext({ exercise: ex.id, fn: ex.function, code: draft.code, lastRun })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ex.id, ex.function, draft.code, lastRun])
  useEffect(() => () => tutor.setContext(null), [])  // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (run.data && ['done', 'error'].includes(run.data.status)) {
      qc.invalidateQueries({ queryKey: ['exercise', ex.id] })
      qc.invalidateQueries({ queryKey: ['progress'] })
    }
  }, [run.data, qc, ex.id])

  const start = useCallback(async (mode: RunMode) => {
    if (running || !draft.code.trim()) return
    setRunError(null)
    setRunMode(mode)
    setTab('result')
    started.current = Date.now()
    try {
      const { id } = await api.submit(ex.id, draft.code, mode)
      setRunId(id)
    } catch (e) {
      setRunId(null)
      setRunError(e instanceof ApiError ? e.message : 'Could not start the run.')
    }
  }, [running, draft.code, ex.id])

  // Ctrl+Enter: run the examples; Ctrl+Shift+Enter: submit. Captured before the editor sees it.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
        e.preventDefault()
        e.stopPropagation()
        start(e.shiftKey ? 'submit' : 'examples')
      }
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [start])

  function onReset() {
    if (window.confirm('Replace your code with the starting code? Your current code will be lost.')) {
      draft.setCode(ex.starter)
    }
  }

  return (
    <div className={`exercise${hasResult ? ' has-result' : ''}`}>
      <div className="ex-tabs" role="tablist" aria-label="Exercise">
        {(['task', 'code', 'result'] as Tab[]).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className="ex-tab" onClick={() => setTab(t)}>
            {t === 'task' ? 'Task' : t === 'code' ? 'Code' : 'Result'}
            {t === 'result' && run.data?.status === 'done' && tab !== 'result' && <span className="tab-dot" aria-label="new result" />}
          </button>
        ))}
      </div>

      <section className={`ex-task ${tab === 'task' ? 'is-active' : ''}`} aria-label="Task">
        <Link to="/student/practice" className="back small"><ArrowLeft size={14} strokeWidth={1.5} /> All exercises</Link>
        <div className="ex-title">
          <h1><code>{ex.function}</code></h1>
          <p className="small muted">{ex.concept}{ex.lesson ? ` · ${ex.lesson}` : ''} · Level {ex.difficulty}</p>
        </div>
        <p className="ex-stem">{ex.stem}</p>
        {ex.rules && ex.rules.length > 0 && (
          <p className="note note-rule small">
            <strong>Task rule{ex.rules.length > 1 ? 's' : ''}:</strong> {ex.rules.join('; ')}. Breaking a rule caps the mark at 4, even if every test passes.
          </p>
        )}
        {ex.code && <pre className="code-block">{ex.code}</pre>}

        <section aria-labelledby="ex-examples">
          <h2 id="ex-examples" className="label">Examples</h2>
          <ul className="example-list">
            {ex.visible_tests.map((t) => (
              <li key={t.call}><code>{t.call}</code> <span className="muted" aria-label="gives">→</span> <code>{t.expect ?? `raises ${t.raises}`}</code></li>
            ))}
          </ul>
          {ex.hidden_tests > 0 && (
            <p className="small muted">
              Submit also runs {ex.hidden_tests} hidden test{ex.hidden_tests > 1 ? 's' : ''} for the cases the task describes.
            </p>
          )}
        </section>

        <StuckBox exercise={ex.id} />

        {ex.recent && ex.recent.length > 0 && (
          <section aria-labelledby="ex-recent">
            <h2 id="ex-recent" className="label">Your recent runs</h2>
            <ul className="recent">
              {ex.recent.map((r) => (
                <li key={r.id}>
                  <span className="num">
                    {r.status !== 'done' ? r.status : r.mode === 'examples' ? `examples ${r.passed}/${r.total}` : `${r.mark}/10 · ${r.passed} of ${r.total} tests`}
                  </span>
                  <span className="small muted">{ago(r.created)}</span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </section>

      <section className={`ex-code ${tab === 'code' ? 'is-active' : ''}`} aria-label="Your code">
        <div className="editor-frame">
          <CodeEditor value={draft.code} onChange={draft.setCode} label={`Code for ${ex.function}`} />
        </div>
        <div className="editor-bar">
          <button className="btn" onClick={() => start('examples')} disabled={running || !draft.code.trim()}
            title={`Run the ${ex.visible_tests.length} example${ex.visible_tests.length === 1 ? '' : 's'} (${MOD}+Enter)`}>
            <CirclePlay size={16} strokeWidth={1.5} /> <span className="hide-sm">Run examples</span><span className="show-sm">Examples</span>
          </button>
          <button className="btn btn-primary" onClick={() => start('submit')} disabled={running || !draft.code.trim()}
            title={`Run every test and get your mark (${MOD}+Shift+Enter)`}>
            <Send size={16} strokeWidth={1.5} /> Submit
          </button>
          <button className="btn btn-ghost" onClick={onReset} title="Back to the starting code" aria-label="Reset to the starting code">
            <RotateCcw size={16} strokeWidth={1.5} />
          </button>
          <span className="small muted saved hide-sm">
            {draft.savedAt ? `Saved ${draft.savedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : ''}
          </span>
          <span className="small muted kbd-hint hide-sm"><kbd>{MOD}</kbd>+<kbd>Enter</kbd> examples</span>
        </div>
      </section>

      <section className={`ex-result ${tab === 'result' ? 'is-active' : ''}`} aria-label="Result" aria-live="polite">
        {runError && <p className="error-box" role="alert">{runError}</p>}
        {!hasResult && (
          <div className="result-empty">
            <p className="muted"><strong>Run examples</strong> checks the examples on the left in a second. <strong>Submit</strong> runs every test and gives your mark.</p>
            <p className="small muted">Code runs in a sandbox with no internet and a 10-second limit, so a mistake can't break anything.</p>
          </div>
        )}
        {running && <Running startedAt={started.current} mode={runMode} />}
        {run.data?.status === 'error' && <p className="error-box">{run.data.result?.message ?? 'Grading failed. Try running again.'}</p>}
        {run.data?.status === 'done' && run.data.result && (
          <ResultView r={run.data.result} seconds={run.data.seconds} onSubmit={() => start('submit')} />
        )}
      </section>
    </div>
  )
}

function Running({ startedAt, mode }: { startedAt: number; mode: RunMode }) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(t)
  }, [])
  const s = Math.max(0, Math.round((now - startedAt) / 1000))
  return (
    <div className="running">
      <p>{mode === 'examples' ? 'Running the examples' : 'Running every test'} in a safe sandbox… <span className="num muted">{s}s</span></p>
      {s >= 10 && <p className="small muted">Your code is taking a long time. Is there a loop that never ends?</p>}
    </div>
  )
}

function TestRow({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  return (
    <li className={`test-row ${ok ? 'is-pass' : 'is-fail'}`}>
      {ok ? <Check size={16} strokeWidth={2} className="t-icon" aria-hidden="true" /> : <X size={16} strokeWidth={2} className="t-icon" aria-hidden="true" />}
      <span className="visually-hidden">{ok ? 'passed:' : 'failed:'}</span>
      <div className="t-body">{children}</div>
    </li>
  )
}

function ResultView({ r, seconds, onSubmit }: { r: Result; seconds: number | null; onSubmit: () => void }) {
  const examples = r.mode === 'examples'
  const allPass = r.passed === r.total
  const clean = allPass && r.rules.length === 0 && !r.slow     // green only when nothing is wrong
  const failedByCall = new Map(r.visible_failed.map((v) => [v.call, v]))
  // older results (before per-test rows) only list failures: fall back to those
  const rows = r.visible ?? r.visible_failed.map((v) => ({ call: v.call, expected: v.expected, passed: false }))
  const hiddenTotal = r.hidden_total ?? r.hidden_failed
  const hiddenPassed = r.hidden_passed ?? 0

  return (
    <div className="result">
      <div className={`score ${clean ? 'is-pass' : ''}`}>
        {examples ? (
          <>
            <span className="score-main num">Examples: {r.passed} of {r.total} passed</span>
            <span className="small muted">Not a mark yet{seconds != null ? ` · checked in ${seconds}s` : ''}</span>
          </>
        ) : (
          <>
            <span className="score-main num">{r.mark}<span className="score-of">/10</span></span>
            <span className="small muted num">{r.passed} of {r.total} tests passed{seconds != null ? ` · checked in ${seconds}s` : ''}</span>
          </>
        )}
      </div>

      <ul className="test-rows" aria-label="Tests">
        {rows.map((t) => {
          const f = failedByCall.get(t.call)
          return (
            <TestRow key={t.call} ok={t.passed}>
              <p><code>{t.call}</code> → <code>{t.expected}</code>{!t.passed && f && <> · got <code>{f.got}</code></>}</p>
              {!t.passed && f && f.why !== 'returned a wrong value' && <p className="small muted">It {f.why}.</p>}
            </TestRow>
          )
        })}
        {!examples && hiddenTotal > 0 && (
          hiddenPassed === hiddenTotal ? (
            <TestRow ok><p>{hiddenTotal} hidden test{hiddenTotal > 1 ? 's' : ''} passed</p></TestRow>
          ) : (
            <TestRow ok={false}>
              <p>{hiddenTotal - hiddenPassed} of {hiddenTotal} hidden tests failed</p>
              <ul className="small muted how-list">
                {r.hidden_failed_how.map((h) => <li key={h.how}>{h.count} {h.count > 1 ? 'tests' : 'test'}: your code {h.how}</li>)}
              </ul>
            </TestRow>
          )
        )}
        {r.rules.map((rule) => <TestRow key={rule} ok={false}><p>Task rule: <Inline text={rule} /></p></TestRow>)}
        {r.slow && <TestRow ok={false}><p>Correct, but too slow on a large input.</p></TestRow>}
      </ul>

      {r.sandbox === 'flagged for review' && (
        <p className="note note-warn">Your code's output looked like a test result, so this run goes to your teacher to check.</p>
      )}

      {examples && allPass && r.rules.length === 0 ? (
        <div className="next-step">
          <h2 className="label">Next step</h2>
          <p>The examples pass. Submit to run the hidden tests too and get your mark.</p>
          <button className="btn btn-primary next-submit" onClick={onSubmit}><Send size={16} strokeWidth={1.5} /> Submit</button>
        </div>
      ) : (
        <div className="next-step">
          <h2 className="label">Next step</h2>
          <p><Inline text={r.next_step.text} /></p>
        </div>
      )}

      {r.quality.length > 0 && (
        <details className="quality-box">
          <summary className="label">Code quality · {r.quality.length}</summary>
          <ul className="quality">{r.quality.map((q) => <li key={q}><Inline text={q} /></li>)}</ul>
        </details>
      )}

      {r.lesson && (
        <p className="lesson-link small">
          Rewatch: <a href={r.lesson.url} target="_blank" rel="noreferrer">{r.lesson.title}</a>
        </p>
      )}
    </div>
  )
}
