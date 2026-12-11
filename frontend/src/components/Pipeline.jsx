import { TYPE_META } from './ui.jsx'

// The animated "team at work" strip. Each box lights up while that agent is working.
const FLOW = [
  { id: 'recon', icon: '🔭', label: 'Recon', hint: 'looks at the site' },
  { id: 'code_scan', icon: '📦', label: 'Code scan', hint: 'reads the repo' },
  { id: 'planner', icon: '🧠', label: 'Planner', hint: 'writes the plan' },
  { id: 'approval', icon: '🤝', label: 'Approval', hint: 'you say go' },
  { id: 'testers' },
  { id: 'analyst', icon: '🔬', label: 'Analyst', hint: 'groups failures' },
  { id: 'writer', icon: '✍️', label: 'Writer', hint: 'plain English' },
  { id: 'reviewer', icon: '🧐', label: 'Reviewer', hint: 'checks claims' },
]
const ORDER = ['planning', 'awaiting_approval', 'running', 'analysing', 'writing', 'reviewing', 'complete']

function Node({ icon, label, hint, state, extra }) {
  return (
    <div className={`node node-${state}`}>
      <div className="node-ring">
        <span className="node-icon">{icon}</span>
        {state === 'done' && <i className="node-tick">✓</i>}
        {state === 'error' && <i className="node-tick node-bad">!</i>}
      </div>
      <b>{label}</b>
      <small>{extra || hint}</small>
    </div>
  )
}

export default function Pipeline({ agents, run, testsByType }) {
  const status = run?.status
  const past = (s) => ORDER.indexOf(status) > ORDER.indexOf(s)

  function stateOf(id) {
    const a = agents[id] || {}
    if (a.error && !a.active) return 'error'
    if (a.active) return 'active'
    if (a.done) return 'done'
    return 'idle'
  }

  function approvalState() {
    if (!run?.approval_required) return 'skipped'
    if (status === 'awaiting_approval') return 'active'
    if (past('awaiting_approval') || status === 'complete') return 'done'
    return 'idle'
  }

  return (
    <div className="pipeline">
      {FLOW.filter((n) => n.id !== 'code_scan' || testsByType.code || agents.code_scan?.active).map((n, i) => (
        <div className="stage" key={n.id}>
          {i > 0 && <span className="link" aria-hidden="true" />}
          {n.id === 'testers' ? (
            <div className="testers">
              {Object.keys(TYPE_META).map((t) => {
                const tests = testsByType[t] || { total: 0, done: 0 }
                if (!tests.total && !(agents[t] && (agents[t].active || agents[t].done))) return null
                const st = stateOf(t)
                const reqs = agents[t]?.calls || 0
                return (
                  <Node
                    key={t}
                    icon={TYPE_META[t].icon}
                    label={TYPE_META[t].label}
                    state={st}
                    extra={tests.total ? `${tests.done}/${tests.total} tests · ${reqs} req` : `${reqs} req`}
                  />
                )
              })}
            </div>
          ) : n.id === 'approval' ? (
            <Node icon={n.icon} label={n.label} hint={n.hint} state={approvalState()} extra={approvalState() === 'skipped' ? 'not required' : undefined} />
          ) : (
            <Node
              icon={n.icon}
              label={n.label}
              hint={n.hint}
              state={stateOf(n.id)}
              extra={(n.id === 'writer' || n.id === 'reviewer') && agents[n.id]?.rounds > 1 ? `round ${agents[n.id].rounds}` : undefined}
            />
          )}
        </div>
      ))}
    </div>
  )
}
