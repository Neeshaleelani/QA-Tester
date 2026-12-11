import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { TYPE_META, VERDICT_META, ago, host } from '../components/ui.jsx'

const TYPES = ['functional', 'api', 'security', 'performance', 'code']
const BLURB = {
  functional: 'Uses the site in a real browser: open, click, type.',
  api: 'Sends requests and checks the answers.',
  security: 'Safe read-only checks: headers, cookies, exposed files.',
  performance: 'Times pages and compares with a limit.',
  code: 'Reads the source code on GitHub (no AI, no tokens): secrets, risky calls, missing checks.',
}

export default function Home({ go }) {
  const [targets, setTargets] = useState([])
  const [runs, setRuns] = useState([])
  const [canCreate, setCanCreate] = useState(true)
  const [targetId, setTargetId] = useState('')
  const [newUrl, setNewUrl] = useState('')
  const [owns, setOwns] = useState(false)
  const [repoUrl, setRepoUrl] = useState('')
  const [scope, setScope] = useState(TYPES.filter((t) => t !== 'code'))
  const [approval, setApproval] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [needRepo, setNeedRepo] = useState(false)
  const repoRef = useRef(null)

  useEffect(() => {
    api('/targets')
      .then((t) => {
        setTargets(t)
        if (t.length) setTargetId(t[0].id)
        else setTargetId('new')
      })
      .catch(() => setCanCreate(false)) // viewers and developers can only read
    api('/runs').then(setRuns).catch(() => {})
  }, [])

  const current = targets.find((t) => t.id === targetId)
  const hasRepo = Boolean(repoUrl.trim() || current?.repo_url)
  const repoOk = !repoUrl.trim() || /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/?$/.test(repoUrl.trim())
  const activeScope = scope.filter((t) => t !== 'code' || hasRepo)

  const toggle = (t) => {
    if (t === 'code' && !hasRepo) {
      setNeedRepo(true) // explain instead of silently doing nothing
      repoRef.current?.focus()
      return
    }
    setNeedRepo(false)
    flip(t)
  }
  const flip = (t) => setScope((s) => (s.includes(t) ? s.filter((x) => x !== t) : [...s, t]))

  async function start(e) {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      let id = targetId
      if (targetId === 'new') {
        let url = newUrl.trim()
        if (!/^https?:\/\//i.test(url)) url = `https://${url}`
        const made = await api('/targets', {
          method: 'POST',
          body: {
            name: host(url),
            base_url: url,
            environment: 'staging',
            is_allowlisted: owns,
            repo_url: repoUrl.trim() || null,
          },
        })
        id = made.id
      } else if (repoUrl.trim()) {
        await api(`/targets/${id}`, { method: 'PATCH', body: { repo_url: repoUrl.trim() } })
      }
      const run = await api('/runs', {
        method: 'POST',
        body: { target_id: id, scope: activeScope, approval_required: approval },
      })
      go(`/run/${run.id}`)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const ready = canCreate && activeScope.length > 0 && repoOk && (targetId !== 'new' || (newUrl.trim() && owns))

  return (
    <div className="home">
      <section className="hero">
        <h1>Test a website like a senior QA engineer would.</h1>
        <p>
          Give it an address. The agent looks at the site, plans the riskiest tests first, runs them with a real browser,
          checks security and speed, and writes a report a manager and a developer can both read.
        </p>
      </section>

      {canCreate ? (
        <form className="card new-run" onSubmit={start}>
          <h2>New analysis</h2>

          <label>Which site?</label>
          <select value={targetId} onChange={(e) => setTargetId(e.target.value)}>
            {targets.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name} ({t.base_url})
              </option>
            ))}
            <option value="new">+ A new site…</option>
          </select>

          {targetId === 'new' && (
            <div className="newsite">
              <input placeholder="https://your-small-site.example" value={newUrl} onChange={(e) => setNewUrl(e.target.value)} />
              <label className="check">
                <input type="checkbox" checked={owns} onChange={(e) => setOwns(e.target.checked)} />
                <span>I own this site or have permission to test it. Only this site will be touched.</span>
              </label>
            </div>
          )}

          <label>
            Source code on GitHub <small>(optional, public repositories only)</small>
          </label>
          {current?.repo_url && !repoUrl ? (
            <p className="muted">
              Using <code>{current.repo_url}</code>
            </p>
          ) : (
            <input ref={repoRef} placeholder="https://github.com/owner/repository" value={repoUrl} onChange={(e) => { setRepoUrl(e.target.value); setNeedRepo(false) }} />
          )}
          {needRepo && <div className="alert">Paste a public GitHub repository link here first, then pick Code.</div>}
          {!repoOk && <div className="alert alert-bad">That does not look like https://github.com/owner/repository</div>}

          <label>What should be tested?</label>
          <div className="chips">
            {TYPES.map((t) => (
              <button type="button" key={t} className={`chip ${activeScope.includes(t) ? 'on' : ''}`}
                onClick={() => toggle(t)}
              >
                <span className="chip-icon">{TYPE_META[t].icon}</span>
                <b>{TYPE_META[t].label}</b>
                <small>{BLURB[t]}</small>
              </button>
            ))}
          </div>

          <label className="check">
            <input type="checkbox" checked={approval} onChange={(e) => setApproval(e.target.checked)} />
            <span>Let me approve the test plan before anything runs (recommended)</span>
          </label>

          {error && <div className="alert alert-bad">{error}</div>}
          <button className="btn btn-primary btn-wide" disabled={!ready || busy}>
            {busy ? 'Starting…' : 'Start analysis →'}
          </button>
        </form>
      ) : (
        <div className="card">
          <h2>Read-only access</h2>
          <p className="muted">Your role can read runs and reports but not start new ones.</p>
        </div>
      )}

      <section className="card">
        <h2>Recent analyses</h2>
        {runs.length === 0 && <p className="muted">Nothing yet. Your first analysis will appear here.</p>}
        <ul className="runlist">
          {runs.slice(0, 12).map((r) => {
            const v = r.verdict && VERDICT_META[r.verdict]
            const finished = ['complete', 'failed', 'stopped'].includes(r.status)
            return (
              <li key={r.id}>
                <a href={finished && r.status === 'complete' ? `#/report/${r.id}` : `#/run/${r.id}`}>
                  <span className={`dot ${v ? v.cls : 'v-run'}`} />
                  <span className="run-main">
                    <b>{v ? v.label : r.status.replace('_', ' ')}</b>
                    <small>
                      {r.scope.join(' · ')} · {ago(r.created_at)}
                    </small>
                  </span>
                  <span className="run-tokens">{r.tool_calls_used} requests</span>
                </a>
              </li>
            )
          })}
        </ul>
      </section>
    </div>
  )
}
