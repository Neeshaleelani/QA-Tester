import { useEffect, useMemo, useRef, useState } from 'react'
import { api, streamEvents } from '../api.js'
import BrowserScreen from '../components/BrowserScreen.jsx'
import Pipeline from '../components/Pipeline.jsx'
import { Badge, Gauge, Sparkline, STATUS_META, TYPE_META, host } from '../components/ui.jsx'

const FINISHED = ['complete', 'failed', 'stopped']
const STAGE_TEXT = {
  queued: 'Starting up…',
  planning: 'Looking at the site and writing a test plan…',
  awaiting_approval: 'Waiting for your approval',
  running: 'Running the tests',
  analysing: 'Analysing what failed',
  writing: 'Writing the report',
  reviewing: 'Checking the report for unsupported claims',
  complete: 'Done',
  failed: 'The run failed',
  stopped: 'Stopped',
}

const emptyLive = () => ({ agents: {}, results: {}, feed: [], latencies: [], siteMap: null, codeMap: null, blocked: 0, slowest: null, last: 0 })

function path(url) {
  try {
    const u = new URL(url)
    return u.pathname + u.search
  } catch {
    return url || ''
  }
}

// Fold one server event into what the screen shows.
function apply(s, ev) {
  if (ev.id <= s.last) return s
  const n = { ...s, last: ev.id, agents: { ...s.agents }, results: { ...s.results } }
  const a = { ...(n.agents[ev.agent] || {}) }
  const line = (kind, text) => (n.feed = [...n.feed.slice(-199), { id: ev.id, kind, text, agent: ev.agent }])

  if (ev.event_type === 'node_start') {
    Object.assign(a, { active: true, done: false, error: false, rounds: (a.rounds || 0) + 1 })
    line('node', `${ev.agent} started`)
  } else if (ev.event_type === 'node_end') {
    Object.assign(a, { active: false, done: true })
  } else if (ev.event_type === 'tool_call') {
    a.calls = (a.calls || 0) + 1
    const ms = ev.latency_ms ?? 0
    n.latencies = [...n.latencies.slice(-119), ms]
    const p = path(ev.input?.url)
    if (!n.slowest || ms > n.slowest.ms) n.slowest = { ms, path: p }
    const st = ev.output?.status
    line('call', `${ev.input?.method || 'GET'} ${p || '/'}${st ? ` → ${st}` : ''} · ${ms}ms`)
  } else if (ev.event_type === 'test_result') {
    n.results[ev.input.test_id] = { status: ev.output.status, detail: ev.output.detail }
    line(ev.output.status, `${ev.input.test_id} ${ev.input.title} — ${ev.output.status.replace('_', ' ')}`)
  } else if (ev.event_type === 'site_map') {
    n.siteMap = ev.output
    line('node', `recon found ${ev.output.pages.length} page(s)`)
  } else if (ev.event_type === 'code_map') {
    n.codeMap = ev.output
    line('node', `code scan read ${ev.output.files} files, found ${ev.output.issues} issue(s)`)
  } else if (ev.event_type === 'error' || ev.event_type === 'budget_stop') {
    if (ev.tool_name) {
      n.blocked += 1
      line('blocked', `blocked by safety rules: ${(ev.error || '').slice(0, 110)}`)
    } else {
      a.error = true
      line('error', `${ev.agent}: ${(ev.error || 'error').slice(0, 110)}`)
    }
  }
  n.agents[ev.agent] = a
  return n
}

function useElapsed(run) {
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 500)
    return () => clearInterval(t)
  }, [])
  if (!run) return '0:00'
  const iso = (x) => new Date(x + (String(x).endsWith('Z') ? '' : 'Z')).getTime()
  const start = iso(run.started_at || run.created_at)
  const end = run.finished_at ? iso(run.finished_at) : now
  const s = Math.max(0, Math.floor((end - start) / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

export default function Run({ runId, go }) {
  const [run, setRun] = useState(null)
  const [target, setTarget] = useState(null)
  const [live, setLive] = useState(emptyLive)
  const [error, setError] = useState('')
  const [feedback, setFeedback] = useState('')
  const [rejecting, setRejecting] = useState(false)
  const [busy, setBusy] = useState(false)
  const [streamDenied, setStreamDenied] = useState(false)
  const feedRef = useRef(null)
  const boardRef = useRef(null)
  const [tab, setTab] = useState('tests')
  const elapsed = useElapsed(run)

  // The run record (status, budgets, plan) is polled; details arrive through the event stream.
  useEffect(() => {
    let alive = true
    let timer
    async function tick() {
      try {
        const r = await api(`/runs/${runId}`)
        if (!alive) return
        setRun(r)
        if (!FINISHED.includes(r.status)) timer = setTimeout(tick, 1500)
      } catch (e) {
        if (alive) setError(e.message)
      }
    }
    tick()
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [runId])

  useEffect(() => {
    if (!run || target) return
    api('/targets')
      .then((ts) => setTarget(ts.find((t) => t.id === run.target_id) || null))
      .catch(() => {})
  }, [run, target])

  useEffect(() => {
    const ctl = new AbortController()
    streamEvents(
      runId,
      (ev) => setLive((s) => apply(s, ev)),
      () => api(`/runs/${runId}`).then(setRun).catch(() => {}),
      ctl.signal,
    ).then(() => {})
    // A role that cannot read the stream still gets the polled status.
    fetch(`/runs/${runId}/events?follow=false`, { headers: { Authorization: `Bearer ${localStorage.getItem('qa_token')}` } })
      .then((r) => r.status === 403 && setStreamDenied(true))
      .catch(() => {})
    return () => ctl.abort()
  }, [runId])

  useEffect(() => {
    if (feedRef.current) feedRef.current.scrollTop = feedRef.current.scrollHeight
  }, [live.feed.length, tab])

  // Keep the test being worked on in view (the lists have no scrollbar, they follow the action).
  const doneCount = Object.keys(live.results).length
  useEffect(() => {
    const el = boardRef.current?.querySelector('.st-run, .st-wait')
    el?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }, [doneCount, tab])

  // When the run completes, move on to the report.
  useEffect(() => {
    if (run?.status !== 'complete') return
    const t = setTimeout(() => go(`/report/${runId}`), 3200)
    return () => clearTimeout(t)
  }, [run?.status, runId, go])

  const cases = run?.plan?.content?.test_cases || []
  const testsByType = useMemo(() => {
    const m = {}
    for (const c of cases) {
      m[c.test_type] ||= { total: 0, done: 0 }
      m[c.test_type].total += 1
      if (live.results[c.id]) m[c.test_type].done += 1
    }
    return m
  }, [cases, live.results])

  const counts = useMemo(() => {
    const c = { passed: 0, failed: 0, flaky: 0, not_tested: 0 }
    Object.values(live.results).forEach((r) => (c[r.status] = (c[r.status] || 0) + 1))
    return c
  }, [live.results])

  const avg = live.latencies.length ? Math.round(live.latencies.reduce((a, b) => a + b, 0) / live.latencies.length) : 0

  async function decide(kind) {
    setBusy(true)
    try {
      if (kind === 'approve') await api(`/runs/${runId}/plan/approve`, { method: 'POST' })
      else await api(`/runs/${runId}/plan/reject`, { method: 'POST', body: { feedback: feedback || null } })
      setRejecting(false)
      setRun(await api(`/runs/${runId}`))
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function stop() {
    await api(`/runs/${runId}/stop`, { method: 'POST' }).catch((e) => setError(e.message))
  }

  if (!run) return <div className="card">{error ? <div className="alert alert-bad">{error}</div> : 'Loading…'}</div>

  const awaiting = run.status === 'awaiting_approval' && run.plan
  const running = !FINISHED.includes(run.status)
  const hasBrowser = cases.some((c) => c.test_type === 'functional')

  // Planned tests, with a live status. In each tester the first unfinished test is "testing".
  const firstOpen = {}
  const board = cases.map((c) => {
    const res = live.results[c.id]
    let status = res?.status || 'planned'
    if (!res && live.agents[c.test_type]?.active && !firstOpen[c.test_type]) {
      firstOpen[c.test_type] = true
      status = 'running'
    }
    return { ...c, status, detail: res?.detail }
  })

  const insights = (
    <>
      <div className="insights">
        <div>
          <b>{live.latencies.length}</b>
          <small>requests sent</small>
        </div>
        <div>
          <b>{avg}ms</b>
          <small>average answer</small>
        </div>
        <div title="Actions the safety layer refused (wrong host, destructive, over budget)">
          <b>{live.blocked}</b>
          <small>blocked by safety</small>
        </div>
      </div>
      <Sparkline values={live.latencies} />
      {live.slowest && (
        <p className="slowest">
          Slowest so far: <code>{live.slowest.path || '/'}</code> at <b>{live.slowest.ms}ms</b>
        </p>
      )}
      {live.codeMap && (
        <div className="mini">
          <h3>Source code scan</h3>
          <p className="muted">
            {live.codeMap.files} files read, {live.codeMap.routes} routes, {live.codeMap.issues} things to check.
            {live.codeMap.frameworks.length ? ` Framework: ${live.codeMap.frameworks.join(', ')}.` : ''} Plain code, no AI tokens.
          </p>
          {live.codeMap.notes.map((n) => (
            <p key={n} className="note">⚠ {n}</p>
          ))}
        </div>
      )}
      {live.siteMap && (
        <div className="mini">
          <h3>Site map found by Recon</h3>
          <ul className="sitemap">
            {live.siteMap.pages.map((p) => (
              <li key={p.path}>
                <code>{p.path}</code>
                <span>{p.title || '(no title)'}</span>
                <small>{p.status} · {p.links} links · {p.forms} forms</small>
              </li>
            ))}
          </ul>
          {live.siteMap.notes.map((n) => (
            <p key={n} className="note">⚠ {n}</p>
          ))}
        </div>
      )}
    </>
  )

  const testList =
    board.length === 0 ? (
      <p className="muted">The plan will appear here once the planner has looked at the site.</p>
    ) : (
      <ul className="tests" ref={boardRef}>
        {board.map((t) => {
          const m = STATUS_META[t.status]
          return (
            <li key={t.id} className={`test ${m.cls}`}>
              <span className="test-glyph">{t.status === 'running' ? <span className="spinner small" /> : m.glyph}</span>
              <div className="test-body">
                <div className="test-title">
                  <span title={TYPE_META[t.test_type]?.label}>{TYPE_META[t.test_type]?.icon}</span> {t.title}
                </div>
                {t.detail && <small>{t.detail}</small>}
              </div>
              <Badge kind={t.risk_level}>{t.risk_level}</Badge>
            </li>
          )
        })}
      </ul>
    )

  const tabs = [
    ['tests', `Tests ${Object.keys(live.results).length}/${cases.length}`],
    ['activity', 'Activity'],
    ...(hasBrowser ? [['insights', 'Insights']] : []),
  ]

  return (
    <div className="runpage">
      <section className="card runhead">
        <div className="runhead-main">
          <div className="eyebrow">Analysis of</div>
          <h1>{target ? host(target.base_url) : 'your site'}</h1>
        </div>
        <div className={`stagebar ${running ? 'busy' : ''}`}>
          {running && <span className="spinner" />}
          <b>{STAGE_TEXT[run.status] || run.status}</b>
          <span className="muted">· {elapsed}</span>
        </div>
        <div className="gauges">
          <Gauge label="AI tokens" used={run.tokens_used} total={run.token_budget} unit="tokens" />
          <Gauge label="Requests" used={run.tool_calls_used} total={run.tool_call_budget} unit="requests" />
        </div>
        {running && (
          <button className="btn btn-ghost" onClick={stop}>
            Stop
          </button>
        )}
      </section>

      <section className="card pipecard">
        <Pipeline agents={live.agents} run={run} testsByType={testsByType} />
      </section>

      {error && <div className="alert alert-bad">{error}</div>}
      {streamDenied && <div className="alert">Your role cannot watch live events, so only the status updates here.</div>}
      {(run.status === 'failed' || run.status === 'stopped') && (
        <div className="alert alert-bad">
          {run.status === 'failed' ? `The run failed. ${run.error || ''}` : 'The run was stopped.'} <a href="#/">Back to start</a>
        </div>
      )}
      {run.status === 'complete' && (
        <section className="card done-card">
          <div>
            <b>The report is ready ✨</b> <span className="muted">Opening it automatically…</span>
          </div>
          <a className="btn btn-primary" href={`#/report/${runId}`}>
            Open the report →
          </a>
        </section>
      )}
      {awaiting && (
        <section className="card approve">
          <div className="approve-head">
            <div className="approve-text">
              <b>Review the test plan</b>
              <p>{run.plan.risk_summary}</p>
            </div>
            <div className="approve-actions">
              <button className="btn btn-primary" disabled={busy} onClick={() => decide('approve')}>
                Approve and run
              </button>
              <button className="btn btn-ghost" disabled={busy} onClick={() => setRejecting((v) => !v)}>
                Ask for a different plan
              </button>
            </div>
          </div>
          {rejecting && (
            <div className="reject">
              <textarea placeholder="What should the plan do differently? (optional)" value={feedback} onChange={(e) => setFeedback(e.target.value)} />
              <button className="btn" disabled={busy} onClick={() => decide('reject')}>
                Send feedback and re-plan
              </button>
            </div>
          )}
        </section>
      )}

      <div className="runmain">
        {hasBrowser ? (
          <BrowserScreen runId={runId} polling={running && run.status !== 'awaiting_approval'} finished={!running} />
        ) : (
          <section className="card pane">
            <h2>What the agent is seeing</h2>
            <div className="panebody">{insights}</div>
          </section>
        )}

        <section className="card pane side">
          <div className="tabs tabs-tight" role="tablist">
            {tabs.map(([id, label]) => (
              <button key={id} role="tab" aria-selected={tab === id} className={tab === id ? 'on' : ''} onClick={() => setTab(id)}>
                {label}
              </button>
            ))}
            {tab === 'tests' && (
              <span className="tally">
                <span className="st-pass">{counts.passed}✓</span>
                <span className="st-fail">{counts.failed}✕</span>
                {counts.flaky > 0 && <span className="st-flaky">{counts.flaky}≈</span>}
              </span>
            )}
          </div>
          <div className="panebody">
            {tab === 'tests' && testList}
            {tab === 'insights' && insights}
            {tab === 'activity' && (
              <div className="feed" ref={feedRef}>
                {live.feed.length === 0 && <div className="muted">Waiting for the first event…</div>}
                {live.feed.map((f) => (
                  <div key={f.id} className={`feedline fl-${f.kind}`}>
                    <span className="fl-agent">{f.agent}</span>
                    <span>{f.text}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  )
}
