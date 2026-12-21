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
