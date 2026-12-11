import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'

// A small browser window that shows what the test browser is doing, step by step.
// Screenshots come from the server (kept in memory there, not in the database).
const STEP_MS = 650 // how long each screenshot stays when several arrive at once

export default function BrowserScreen({ runId, polling, finished }) {
  const [history, setHistory] = useState([])
  const [current, setCurrent] = useState(null)
  const [pinned, setPinned] = useState(null)
  const last = useRef(0)
  const queue = useRef([])

  useEffect(() => {
    let alive = true
    let timer
    async function poll() {
      try {
        const r = await api(`/runs/${runId}/frames?after=${last.current}`)
        if (!alive) return
        if (r.frames.length) {
          last.current = r.latest
          queue.current.push(...r.frames)
          setHistory((h) => [...h, ...r.frames].slice(-40))
        }
      } catch {
        /* the live view is optional: a failed poll must never disturb the run */
      }
      if (alive && polling) timer = setTimeout(poll, 800)
    }
    poll()
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [runId, polling])

  // Play the screenshots back one by one, so a fast test is still easy to follow.
  useEffect(() => {
    const t = setInterval(() => {
      if (queue.current.length) setCurrent(queue.current.shift())
    }, STEP_MS)
    return () => clearInterval(t)
  }, [])

  const shown = pinned ? history.find((f) => f.seq === pinned) || current : current
  const state = shown ? (shown.ok === true ? 'ok' : shown.ok === false ? 'bad' : 'doing') : 'wait'
  const live = !pinned && polling

  return (
    <section className="card bscreen">
      <div className="card-head">
        <h2>Browser view</h2>
        <span
          className={`livechip ${live ? 'on' : ''}`}
          title="The purple outline marks the element being used. In light mode images are hidden to keep your computer fast."
        >
          {live ? '● live' : pinned ? 'paused on a step' : 'finished'}
        </span>
      </div>

      <div className={`bwin bwin-${state}`}>
        <div className="bbar">
          <span className="bdots">
            <i /> <i /> <i />
          </span>
          <span className="burl">
            <span aria-hidden="true">🔒</span> {shown ? shown.url : 'about:blank'}
          </span>
          {shown?.title && <span className="btitle">{shown.title}</span>}
        </div>
        <div className="bview">
          {shown ? (
            <img key={shown.seq} src={`data:image/jpeg;base64,${shown.image}`} alt={shown.label} className="bimg" />
          ) : (
            <div className="bempty">
              <span className="spinner" />
              <p>{finished ? 'No browser test ran in this analysis.' : 'Waiting for the browser to open the first page…'}</p>
            </div>
          )}
        </div>
        <div className={`bcaption bc-${state}`}>
          <span className="bglyph">{state === 'ok' ? '✓' : state === 'bad' ? '✕' : state === 'doing' ? '…' : ''}</span>
          <span className="blabel">{shown ? shown.label : 'The test browser is starting'}</span>
          {shown && (
            <span className="bchip" title={shown.test_title}>
              {shown.test_id} · {shown.test_title}
              {shown.attempt > 1 && <em> · checking again</em>}
            </span>
          )}
        </div>
      </div>

      {history.length > 0 && (
        <div className="film" aria-label="Steps so far">
          {history.slice(-12).map((f) => (
            <button
              key={f.seq}
              className={`thumb t-${f.ok === true ? 'ok' : f.ok === false ? 'bad' : 'doing'} ${shown?.seq === f.seq ? 'sel' : ''}`}
              onClick={() => setPinned(f.seq)}
              title={f.label}
            >
              <img src={`data:image/jpeg;base64,${f.image}`} alt="" />
            </button>
          ))}
          {pinned && (
            <button className="btn btn-small" onClick={() => setPinned(null)}>
              Back to live
            </button>
          )}
        </div>
      )}
    </section>
  )
}
