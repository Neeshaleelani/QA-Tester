import { useState } from 'react'
import { api, setToken } from '../api.js'
import { Logo } from '../components/ui.jsx'

export default function Login({ onDone, health }) {
  const [token, setTok] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    setToken(token.trim())
    try {
      await api('/runs') // any authenticated call proves the token works
      onDone()
    } catch (err) {
      setError(err.status === 401 ? 'That token was not accepted.' : err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login">
      <div className="login-art" aria-hidden="true">
        <div className="orb o1" />
        <div className="orb o2" />
        <div className="orb o3" />
      </div>
      <form className="login-card" onSubmit={submit}>
        <Logo size={52} />
        <h1>QA Testing Agent</h1>
        <p>An AI QA team that tests a website and writes one report: the verdict first, the details after.</p>
        <label htmlFor="token">Access token</label>
        <input
          id="token"
          type="password"
          autoFocus
          placeholder="Paste your token"
          value={token}
          onChange={(e) => setTok(e.target.value)}
        />
        {error && <div className="alert alert-bad">{error}</div>}
        {health?.status === 'down' && <div className="alert alert-bad">The server is not reachable.</div>}
        <button className="btn btn-primary btn-wide" disabled={!token.trim() || busy}>
          {busy ? 'Checking…' : 'Enter'}
        </button>
        <small className="muted">The token comes from QA_API_TOKENS in backend/.env. In the demo server use demo-admin.</small>
      </form>
    </div>
  )
}
