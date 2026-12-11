import { useCallback, useEffect, useState } from 'react'
import { api, clearToken, getToken } from './api.js'
import Login from './views/Login.jsx'
import Home from './views/Home.jsx'
import Run from './views/Run.jsx'
import Report from './views/Report.jsx'
import { Logo } from './components/ui.jsx'

// A tiny hash router: "#/" home, "#/run/<id>" live view, "#/report/<id>" the report.
function parseHash() {
  const [, kind, id] = window.location.hash.split('/')
  return { kind: kind || 'home', id }
}

export default function App() {
  const [authed, setAuthed] = useState(Boolean(getToken()))
  const [route, setRoute] = useState(parseHash())
  const [health, setHealth] = useState(null)

  useEffect(() => {
    const onHash = () => setRoute(parseHash())
    const onAuth = () => {
      clearToken()
      setAuthed(false)
    }
    window.addEventListener('hashchange', onHash)
    window.addEventListener('qa-auth-error', onAuth)
    return () => {
      window.removeEventListener('hashchange', onHash)
      window.removeEventListener('qa-auth-error', onAuth)
    }
  }, [])

  useEffect(() => {
    fetch('/health')
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setHealth({ status: 'down' }))
  }, [authed])

  const go = useCallback((hash) => {
    window.location.hash = hash
  }, [])

  if (!authed) return <Login onDone={() => setAuthed(true)} health={health} />

  return (
    <div className={`shell ${route.kind === 'run' ? 'fit' : ''}`}>
      <header className="topbar">
        <a className="brand" href="#/" onClick={() => go('/')}>
          <Logo /> <span>QA Testing Agent</span>
        </a>
        <div className="topbar-right">
          <span className={`pill ${health?.llm_configured ? 'pill-ok' : 'pill-warn'}`}>
            {health?.llm_configured ? 'AI model connected' : 'No AI model key'}
          </span>
          <button
            className="btn btn-ghost"
            onClick={() => {
              clearToken()
              setAuthed(false)
            }}
          >
            Sign out
          </button>
        </div>
      </header>
      <main className="page">
        {route.kind === 'run' && route.id ? (
          <Run key={route.id} runId={route.id} go={go} />
        ) : route.kind === 'report' && route.id ? (
          <Report key={route.id} runId={route.id} go={go} />
        ) : (
          <Home go={go} health={health} api={api} />
        )}
      </main>
    </div>
  )
}
