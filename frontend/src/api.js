// All talking to the Python server lives here. The token is the user's bearer token.
const KEY = 'qa_token'

export const getToken = () => localStorage.getItem(KEY) || ''
export const setToken = (t) => localStorage.setItem(KEY, t)
export const clearToken = () => localStorage.removeItem(KEY)

const headers = (json) => ({
  Authorization: `Bearer ${getToken()}`,
  ...(json ? { 'Content-Type': 'application/json' } : {}),
})

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

export async function api(path, { method = 'GET', body, raw = false } = {}) {
  const res = await fetch(path, {
    method,
    headers: headers(body !== undefined),
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (res.status === 401) window.dispatchEvent(new Event('qa-auth-error'))
  if (!res.ok) {
    let detail = ''
    try {
      const j = await res.json()
      detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch {
      /* not JSON */
    }
    throw new ApiError(detail || `Request failed (${res.status})`, res.status)
  }
  if (raw) return res
  return res.status === 204 ? null : res.json()
}

// Server-sent events need the Authorization header, which EventSource cannot send,
// so the stream is read with fetch. Reconnects from the last seen id until the run ends.
export async function streamEvents(runId, onEvent, onEnd, signal) {
  let after = 0
  while (!signal.aborted) {
    try {
      const res = await fetch(`/runs/${runId}/events?after=${after}&follow=true`, {
        headers: headers(false),
        signal,
      })
      if (!res.ok) throw new ApiError('events unavailable', res.status)
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buf = ''
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        let i
        while ((i = buf.indexOf('\n\n')) >= 0) {
          const chunk = buf.slice(0, i)
          buf = buf.slice(i + 2)
          const kind = /^event: (.*)$/m.exec(chunk)?.[1]
          const data = /^data: (.*)$/m.exec(chunk)?.[1]
          if (!data) continue
          const payload = JSON.parse(data)
          if (kind === 'end') {
            onEnd(payload)
            return
          }
          after = Math.max(after, payload.id)
          onEvent(payload)
        }
      }
    } catch (e) {
      if (signal.aborted) return
      if (e instanceof ApiError && e.status === 403) return // role cannot stream: caller polls
    }
    await new Promise((r) => setTimeout(r, 1000))
  }
}

export async function openBlob(path) {
  const res = await api(path, { raw: true })
  const blob = await res.blob()
  window.open(URL.createObjectURL(blob), '_blank')
}
