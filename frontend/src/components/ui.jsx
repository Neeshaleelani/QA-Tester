// Small shared building blocks: logo, badges, formatters, charts (hand-made SVG, no libraries).

export function Logo({ size = 30 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="9" fill="#B9D175" />
      <path d="M9 16.5l5 5 9-10" stroke="#450C3F" strokeWidth="3.6" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export const TYPE_META = {
  api: { icon: '🔌', label: 'API' },
  functional: { icon: '🖱️', label: 'Browser' },
  security: { icon: '🛡️', label: 'Security' },
  performance: { icon: '⚡', label: 'Speed' },
  code: { icon: '📦', label: 'Code' },
}

export const STATUS_META = {
  passed: { label: 'Passed', cls: 'st-pass', glyph: '✓' },
  failed: { label: 'Failed', cls: 'st-fail', glyph: '✕' },
  flaky: { label: 'Flaky', cls: 'st-flaky', glyph: '≈' },
  not_tested: { label: 'Not tested', cls: 'st-skip', glyph: '–' },
  planned: { label: 'Waiting', cls: 'st-wait', glyph: '·' },
  running: { label: 'Testing', cls: 'st-run', glyph: '…' },
}

export const VERDICT_META = {
  ready: { label: 'Ready to ship', cls: 'v-ready', emoji: '✅', line: 'No serious problems found in what was tested.' },
  ready_with_conditions: { label: 'Almost ready', cls: 'v-almost', emoji: '🟡', line: 'Ship after the listed fixes.' },
  not_ready: { label: 'Not ready', cls: 'v-not', emoji: '⛔', line: 'Serious problems were found. Fix them first.' },
}

export function Badge({ kind, children }) {
  return <span className={`badge badge-${kind}`}>{children}</span>
}

export const SEVERITY_CLS = { critical: 'critical', high: 'high', medium: 'medium', low: 'low' }

export function host(url) {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}

export function ago(iso) {
  if (!iso) return ''
  const s = Math.max(0, (Date.now() - new Date(iso + (iso.endsWith('Z') ? '' : 'Z')).getTime()) / 1000)
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return `${Math.floor(s / 86400)} d ago`
}

export function Gauge({ label, used, total, unit }) {
  const pct = total ? Math.min(100, Math.round((used / total) * 100)) : 0
  return (
    <div className="gauge" title={`${used.toLocaleString()} of ${total.toLocaleString()} ${unit}`}>
      <div className="gauge-top">
        <span>{label}</span>
        <b>{used.toLocaleString()}</b>
      </div>
      <div className="gauge-bar">
        <i style={{ width: `${pct}%` }} className={pct > 85 ? 'hot' : ''} />
      </div>
      <small>{pct}% of {total.toLocaleString()}</small>
    </div>
  )
}

// A tiny live chart of request latency. Dots are requests; the slowest one is highlighted.
export function Sparkline({ values, height = 70 }) {
  if (!values.length) return <div className="spark-empty">Waiting for the first request…</div>
  const w = 320
  const max = Math.max(...values, 50)
  const step = values.length > 1 ? w / (values.length - 1) : 0
  const pts = values.map((v, i) => [values.length > 1 ? i * step : w / 2, height - 8 - (v / max) * (height - 18)])
  const slowest = values.indexOf(Math.max(...values))
  const path = pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join(' ')
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${height}`} preserveAspectRatio="none" role="img" aria-label="Response times">
      <path d={`${path} L${pts[pts.length - 1][0]} ${height} L${pts[0][0]} ${height} Z`} fill="rgba(185,209,117,.35)" />
      <path d={path} fill="none" stroke="#450C3F" strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
      {values.length <= 60 &&
        pts.map(([x, y], i) => <circle key={i} cx={x} cy={y} r={i === slowest ? 4 : 2} fill={i === slowest ? '#B8500A' : '#450C3F'} />)}
    </svg>
  )
}

// A donut of how the tests ended.
export function Donut({ parts, size = 150, center, sub }) {
  const total = parts.reduce((a, p) => a + p.value, 0) || 1
  const r = 54
  const c = 2 * Math.PI * r
  let offset = 0
  return (
    <div className="donut" style={{ width: size, height: size }}>
      <svg viewBox="0 0 140 140" width={size} height={size} role="img" aria-label="Test results">
        <circle cx="70" cy="70" r={r} fill="none" stroke="#EDF3D6" strokeWidth="16" />
        {parts
          .filter((p) => p.value > 0)
          .map((p) => {
            const len = (p.value / total) * c
            const el = (
              <circle
                key={p.label}
                cx="70"
                cy="70"
                r={r}
                fill="none"
                stroke={p.color}
                strokeWidth="16"
                strokeDasharray={`${len} ${c - len}`}
                strokeDashoffset={-offset}
                transform="rotate(-90 70 70)"
              />
            )
            offset += len
            return el
          })}
      </svg>
      <div className="donut-center">
        <b>{center}</b>
        <small>{sub}</small>
      </div>
    </div>
  )
}
