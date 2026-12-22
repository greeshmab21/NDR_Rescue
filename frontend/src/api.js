const tokenKey = 'ndr_console_token'
export const getToken = () => localStorage.getItem(tokenKey) || ''
export const setToken = (t) => localStorage.setItem(tokenKey, t)

export async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch(path, {
    method,
    headers: { 'Content-Type': 'application/json', 'X-Console-Token': getToken() },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (res.status === 401) throw Object.assign(new Error('unauthorized'), { status: 401 })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw Object.assign(new Error(data.detail || data.error || res.statusText), { status: res.status, data })
  return data
}

export function subscribe(onEvent) {
  const es = new EventSource(`/api/console/stream?token=${encodeURIComponent(getToken())}`)
  es.onmessage = (e) => { try { onEvent(JSON.parse(e.data)) } catch { /* ignore */ } }
  return () => es.close()
}

export const fmtTime = (iso) => iso ? new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''

// Poll only while someone is looking. A hidden tab, or one nobody has touched for
// IDLE_MS, stops polling so the server's database can scale to zero. Polling
// resumes (with an immediate refresh) when the tab is shown or used again.
const IDLE_MS = 10 * 60 * 1000
export function startPolling(fn, ms) {
  let last = Date.now()
  let timer = null
  const active = () => document.visibilityState === 'visible' && Date.now() - last < IDLE_MS
  const tick = () => { if (active()) fn(); else stop() }
  const start = () => { if (!timer) { timer = setInterval(tick, ms) } }
  const stop = () => { if (timer) { clearInterval(timer); timer = null } }
  const wake = () => {
    const wasIdle = !timer
    last = Date.now()
    if (document.visibilityState !== 'visible') return stop()
    if (wasIdle) { fn(); start() }
  }
  const events = ['mousemove', 'keydown', 'click', 'scroll', 'touchstart', 'focus']
  events.forEach((e) => window.addEventListener(e, wake, { passive: true }))
  document.addEventListener('visibilitychange', wake)
  start()
  return () => {
    stop()
    events.forEach((e) => window.removeEventListener(e, wake))
    document.removeEventListener('visibilitychange', wake)
  }
}
