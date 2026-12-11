import { useEffect, useState } from 'react'
import { api, openBlob } from '../api.js'
import { Badge, Donut, SEVERITY_CLS, STATUS_META, TYPE_META, VERDICT_META } from '../components/ui.jsx'

const COLORS = { passed: '#3C8D40', failed: '#B3261E', flaky: '#8A5A0A', not_tested: '#9AA38A' }

function useCountUp(target, ms = 900) {
  const [v, setV] = useState(0)
  useEffect(() => {
    let raf
    const t0 = performance.now()
    const step = (t) => {
      const p = Math.min(1, (t - t0) / ms)
      setV(Math.round(target * (1 - Math.pow(1 - p, 3))))
      if (p < 1) raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
  }, [target, ms])
  return v
}

function Evidence({ id, onClose }) {
  const [text, setText] = useState('Loading…')
  useEffect(() => {
    api(`/evidence/${id}`, { raw: true })
      .then((r) => r.text())
      .then((t) => {
        try {
          setText(JSON.stringify(JSON.parse(t), null, 2))
        } catch {
          setText(t)
        }
      })
      .catch((e) => setText(`Could not load: ${e.message}`))
  }, [id])
  return (
    <div className="modal" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="card-head">
          <h2>Evidence</h2>
          <button className="btn btn-ghost" onClick={onClose}>
            Close
          </button>
        </div>
        <small className="muted">Stored with a SHA-256 hash and re-checked every time it is read.</small>
        <pre>{text}</pre>
      </div>
    </div>
  )
}

function Finding({ f, open, toggle, showEvidence }) {
  return (
    <article className={`finding sev-${f.severity} ${open ? 'open' : ''}`}>
      <button className="finding-head" onClick={toggle} aria-expanded={open}>
        <span className="fkey">{f.public_key}</span>
        <span className="ftitle">{f.title}</span>
        <Badge kind={SEVERITY_CLS[f.severity]}>{f.severity}</Badge>
        <Badge kind={f.confidence === 'verified' ? 'verified' : 'suspected'}>{f.confidence}</Badge>
        <span className="chev">{open ? '▾' : '▸'}</span>
      </button>
      {open && (
        <div className="finding-body">
          <div className="two">
            <div>
              <h4>What goes wrong</h4>
              <p>{f.plain_explanation}</p>
              <h4>Why it matters</h4>
              <p>{f.business_impact}</p>
            </div>
            <div>
              <h4>How to see it</h4>
              <ol>
                {f.reproduction_steps.map((s, i) => (
                  <li key={i}>{s}</li>
                ))}
              </ol>
              <div className="exp">
                <div>
                  <small>Expected</small>
                  <p>{f.expected_result}</p>
                </div>
                <div>
                  <small>Actually</small>
                  <p>{f.actual_result}</p>
                </div>
              </div>
            </div>
          </div>
          <div className="devnotes">
            <h4>For developers</h4>
            <dl>
              <dt>Likely cause</dt>
              <dd>{f.developer_notes.likely_cause}</dd>
              <dt>Suggested fix</dt>
              <dd>{f.developer_notes.suggested_fix}</dd>
              <dt>How to verify</dt>
              <dd>{f.developer_notes.how_to_verify}</dd>
            </dl>
            <div className="evlist">
              {f.evidence_ids.map((id, i) => (
                <button key={id} className="btn btn-small" onClick={() => showEvidence(id)}>
                  Evidence {i + 1}
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
    </article>
  )
}

export default function Report({ runId, go }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [open, setOpen] = useState(null)
  const [ev, setEv] = useState(null)
  const [tab, setTab] = useState('findings')

  useEffect(() => {
    api(`/runs/${runId}/report`)
      .then(setData)
      .catch((e) => setError(e.message))
  }, [runId])

  const r = data?.report
  const total = r ? r.scoreboard.passed + r.scoreboard.failed + r.scoreboard.flaky + r.scoreboard.not_run : 0
  const passedPct = useCountUp(total ? Math.round((r.scoreboard.passed / total) * 100) : 0)

  if (error) return <div className="alert alert-bad">{error} <a href="#/">Back</a></div>
  if (!r) return <div className="card">Loading the report…</div>

  const v = VERDICT_META[r.verdict] || VERDICT_META.not_ready
  const b = r.scoreboard
  const sev = [
    ['critical', b.critical],
    ['high', b.high],
    ['medium', b.medium],
    ['low', b.low],
  ]
  const maxSev = Math.max(1, ...sev.map(([, n]) => n))
  const groups = ['Fix now', 'Fix before release', 'Fix later']

  return (
    <div className="report">
      <section className={`verdict ${v.cls}`}>
        <div className="verdict-main">
          <div className="eyebrow">Verdict</div>
          <h1>
            <span className="v-emoji">{v.emoji}</span> {v.label}
          </h1>
          <p className="summary">{r.summary}</p>
          {r.notices.map((n) => (
            <div className="alert" key={n}>
              {n}
            </div>
          ))}
          <div className="verdict-actions">
            <button className="btn btn-light" onClick={() => openBlob(`/runs/${runId}/report/export?format=html`)}>
              Open printable report
            </button>
            <a className="btn btn-ghost-light" href="#/">
              New analysis
            </a>
          </div>
        </div>
        <div className="verdict-viz">
          <Donut
            parts={[
              { label: 'passed', value: b.passed, color: COLORS.passed },
              { label: 'failed', value: b.failed, color: COLORS.failed },
              { label: 'flaky', value: b.flaky, color: COLORS.flaky },
              { label: 'not tested', value: b.not_run, color: COLORS.not_tested },
            ]}
            center={`${passedPct}%`}
            sub="of tests passed"
          />
          <ul className="legend">
            <li><i style={{ background: COLORS.passed }} /> {b.passed} passed</li>
            <li><i style={{ background: COLORS.failed }} /> {b.failed} failed</li>
            {b.flaky > 0 && <li><i style={{ background: COLORS.flaky }} /> {b.flaky} flaky</li>}
            {b.not_run > 0 && <li><i style={{ background: COLORS.not_tested }} /> {b.not_run} not tested</li>}
          </ul>
        </div>
      </section>

      <div className="cols cols-report">
        <section className="card">
          <h2>Problems by severity</h2>
          <div className="sevbars">
            {sev.map(([name, n]) => (
              <div key={name} className="sevrow">
                <span>{name}</span>
                <div className="sevbar">
                  <i className={`sevfill sf-${name}`} style={{ width: `${(n / maxSev) * 100}%` }} />
                </div>
                <b>{n}</b>
              </div>
            ))}
          </div>
        </section>
        <section className="card">
          <h2>Working well</h2>
          {r.working_well.length ? (
            <ul className="ticks">
              {r.working_well.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          ) : (
            <p className="muted">No test passed completely yet.</p>
          )}
        </section>
      </div>

      <div className="tabs" role="tablist">
        {[
          ['findings', `Findings (${r.findings.length})`],
          ['next', 'What to do next'],
          ['tests', `All tests (${r.test_log.length})`],
          ['coverage', 'Coverage'],
          ['words', 'Plain words'],
        ].map(([id, label]) => (
          <button key={id} role="tab" aria-selected={tab === id} className={tab === id ? 'on' : ''} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>

      {tab === 'findings' && (
        <section className="findings">
          {r.findings.length === 0 && <div className="card">No problems were found in what was tested. 🎉</div>}
          {r.findings.map((f) => (
            <Finding key={f.public_key} f={f} open={open === f.public_key} toggle={() => setOpen(open === f.public_key ? null : f.public_key)} showEvidence={setEv} />
          ))}
        </section>
      )}

      {tab === 'next' && (
        <section className="card">
          {groups.map((g) => {
            const steps = r.next_steps.filter((s) => s.group === g)
            return steps.length ? (
              <div key={g} className="stepgroup">
                <h3>{g}</h3>
                <ul>
                  {steps.map((s, i) => (
                    <li key={i}>
                      {s.text} <Badge kind="neutral">{s.effort}</Badge>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null
          })}
          {r.recommendations.length > 0 && (
            <div className="stepgroup">
              <h3>Recommendations</h3>
              <ul>
                {r.recommendations.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            </div>
          )}
        </section>
      )}

      {tab === 'tests' && (
        <section className="card">
          <table className="table">
            <thead>
              <tr>
                <th>Result</th>
                <th>Test</th>
                <th>Type</th>
                <th>What happened</th>
              </tr>
            </thead>
            <tbody>
              {r.test_log.map((t) => {
                const m = STATUS_META[t.status]
                return (
                  <tr key={t.test_id}>
                    <td><span className={`pillstat ${m.cls}`}>{m.glyph} {m.label}</span></td>
                    <td>{t.title}</td>
                    <td>{TYPE_META[t.test_type]?.icon} {TYPE_META[t.test_type]?.label}</td>
                    <td className="muted">{t.actual_result || t.not_tested_reason}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </section>
      )}

      {tab === 'coverage' && (
        <section className="card">
          <table className="table">
            <thead>
              <tr>
                <th>Area</th>
                <th>Coverage</th>
                <th>Why</th>
              </tr>
            </thead>
            <tbody>
              {r.coverage.map((c) => (
                <tr key={c.area}>
                  <td>{c.area}</td>
                  <td><Badge kind={c.coverage === 'tested' ? 'verified' : c.coverage === 'partly' ? 'suspected' : 'neutral'}>{c.coverage.replace('_', ' ')}</Badge></td>
                  <td className="muted">{c.reason || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {tab === 'words' && (
        <section className="card">
          <dl className="glossary">
            {Object.entries(r.glossary).map(([k, val]) => (
              <div key={k}>
                <dt>{k}</dt>
                <dd>{val}</dd>
              </div>
            ))}
            {Object.keys(r.glossary).length === 0 && <p className="muted">No technical terms were used.</p>}
          </dl>
          {r.unresolved_issues.length > 0 && (
            <div className="alert">
              The reviewer still had {r.unresolved_issues.length} wording concern(s) after the last rewrite:
              <ul>{r.unresolved_issues.map((u, i) => <li key={i}>{u.detail}</li>)}</ul>
            </div>
          )}
        </section>
      )}

      <p className="muted foot">
        Every number above was computed by code from saved test results. The AI only wrote the wording.
      </p>
      {ev && <Evidence id={ev} onClose={() => setEv(null)} />}
    </div>
  )
}
