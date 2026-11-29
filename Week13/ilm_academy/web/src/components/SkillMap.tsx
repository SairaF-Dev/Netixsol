import { Link } from 'react-router-dom'
import type { ConceptProgress } from '../api'
import { LEVELS, levelLabel, levelOf } from '../format'

export interface Lecture { id: string; label: string; short: string; concepts: ConceptProgress[] }

// "CS50P Lecture 2: Loops" -> "CS50P 2"
function shortLabel(label: string) {
  const m = label.match(/^(CS50P|MIT 6\.0001) Lecture (\d+)/)
  return m ? `${m[1] === 'CS50P' ? 'CS50P' : 'MIT'} ${m[2]}` : label
}

// cs50p-l2 < cs50p-l10 < mit6001-l6: course first, then lecture number
function lectureKey(id: string): [string, number] {
  const m = id.match(/^([a-z0-9]+)-l(\d+)$/)
  return m ? [m[1], Number(m[2])] : ['zzz', 0]
}

/** Concepts grouped by the lecture that teaches them, lectures in course order, concepts in learning order. */
export function byLecture(concepts: ConceptProgress[]): Lecture[] {
  const map = new Map<string, Lecture>()
  for (const c of concepts) {
    const l = map.get(c.lecture_id) ?? { id: c.lecture_id, label: c.lecture, short: shortLabel(c.lecture), concepts: [] }
    l.concepts.push(c)
    map.set(c.lecture_id, l)
  }
  return [...map.values()].sort((a, b) => {
    const [ca, na] = lectureKey(a.id), [cb, nb] = lectureKey(b.id)
    return ca === cb ? na - nb : ca < cb ? -1 : 1
  })
}

export const masteredIn = (l: Lecture) => l.concepts.filter((c) => levelOf(c.p_known, c.mastered) === 'mastered').length

/** One square per concept; the label says the concept and its level, so colour is never the only signal. */
export function Squares({ concepts, size = 'md' }: { concepts: ConceptProgress[]; size?: 'sm' | 'md' }) {
  return (
    <span className={`squares squares-${size}`}>
      {concepts.map((c) => {
        const lvl = levelOf(c.p_known, c.mastered)
        return (
          <Link key={c.id} to={`/student/question?concept=${c.id}`} className={`sq lvl-${lvl}`}
            aria-label={`${c.name}: ${levelLabel(lvl)}`} title={`${c.name}: ${levelLabel(lvl)}`} />
        )
      })}
    </span>
  )
}

export function Legend() {
  return (
    <ul className="legend" aria-label="What the squares mean">
      {LEVELS.map((l) => <li key={l.key}><span className={`sq lvl-${l.key}`} aria-hidden="true" /> {l.label}</li>)}
    </ul>
  )
}

/** The compact map for Today: a row per lecture. */
export function SkillMap({ concepts }: { concepts: ConceptProgress[] }) {
  return (
    <ul className="skillmap">
      {byLecture(concepts).map((l) => (
        <li key={l.id}>
          <span className="small muted sm-lecture" title={l.label}>{l.short}</span>
          <Squares concepts={l.concepts} size="sm" />
          <span className="small muted num sm-count">{masteredIn(l)}/{l.concepts.length}</span>
        </li>
      ))}
    </ul>
  )
}
