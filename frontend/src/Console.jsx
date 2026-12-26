import React, { useCallback, useEffect, useRef, useState } from 'react'
import { api, fmtTime, getToken, setToken, startPolling, subscribe } from './api.js'

const STATUSES = ['active', 'resolved', 'handed_off', 'rto', 'opted_out', 'closed_abuse']
const LANGS = { en: 'English', hinglish: 'Hinglish', hi: 'Hindi', ta: 'Tamil' }
const REASONS = ['CUSTOMER_NOT_REACHABLE', 'ADDRESS_ISSUE', 'FUTURE_DELIVERY_REQUESTED', 'CUSTOMER_REFUSED', 'COD_NOT_READY']
const STATUS_LABEL = { active: 'In progress', resolved: 'Resolved', handed_off: 'Needs ops', rto: 'Return confirmed', opted_out: 'Opted out', closed_abuse: 'Closed (abuse)' }
const ACTION_LABEL = { reattempt: 'Re-attempt', address: 'Address', prepaid: 'Prepaid', rto: 'Return' }
// 'COD_NOT_READY' -> 'COD not ready'
const pretty = (s) => {
  const t = (s || '').toLowerCase().replace(/_/g, ' ').replace(/\b(ndr|cod|rto|tms)\b/g, (w) => w.toUpperCase())
  return t.charAt(0).toUpperCase() + t.slice(1)
}

function Metrics({ m }) {
  if (!m) return null
  const pct = (x) => (x == null ? '–' : `${Math.round(x * 100)}%`)
  const cards = [
    ['Contacted', m.contacted, `${m.ndrs} NDRs`],
    ['Replied', m.replied, pct(m.reply_rate)],
    ['Resolved', m.resolved, `${m.in_progress} in progress`],
    ['Rescued', pct(m.rescued_pct), `${m.rescued} shipments`],
    ['Returns', m.rto_confirmed, `${m.opted_out} opted out`],
    ['Needs ops', m.needs_attention, `${m.handed_off} handed off`],
    ['Median resolve time', m.median_minutes_to_resolve == null ? '–' : `${m.median_minutes_to_resolve} min`, `contact in ${m.median_minutes_attempt_to_contact ?? '–'} min`],
    ['₹ per rescue', m.inr_per_rescued_shipment == null ? '₹0' : `₹${m.inr_per_rescued_shipment}`, `${m.llm.calls} LLM calls, free tier`],
    ['RTO cost avoided', `₹${m.rto_cost_avoided_inr.toLocaleString('en-IN')}`, 'at ₹175 per RTO'],
  ]
  return (
    <div className="metrics">
      {cards.map(([k, v, sub]) => (
        <div key={k} className="metric"><div className="metric-k">{k}</div><div className="metric-v">{v}</div><div className="metric-sub">{sub}</div></div>
      ))}
    </div>
  )
}

function Detail({ id, onChange }) {
  const [c, setC] = useState(null)
  const [text, setText] = useState('')
  const [act, setAct] = useState({ action: 'reattempt', date: '', slot: 'morning', line1: '', landmark: '', pincode: '' })
  const [msg, setMsg] = useState('')
  const load = useCallback(async () => { if (id) setC(await api(`/api/console/conversations/${id}`)) }, [id])
  useEffect(() => { setC(null); load() }, [load])
  useEffect(() => subscribe((ev) => { if (ev.id === id || ev.kind === 'tick') load() }), [id, load])
  const [voice, setVoice] = useState(false)
  useEffect(() => { fetch('/healthz').then((r) => r.json()).then((h) => setVoice(!!h.voice)).catch(() => {}) }, [])
  if (!id) return <div className="detail empty">Select a conversation</div>
  if (!c) return <div className="detail empty">Loading…</div>

  const callNow = async () => {
    try { await api(`/api/console/conversations/${id}/call`, { method: 'POST', body: {} }); setMsg('Calling… the result appears in the timeline in a few minutes.'); load() } catch (err) { setMsg(`Call not placed: ${err.message}`) }
  }
  const toggle = async () => { await api(`/api/console/conversations/${id}/takeover`, { method: 'POST', body: { on: !c.human_takeover } }); load(); onChange() }
  const send = async (e) => {
    e.preventDefault(); if (!text.trim()) return
    try { await api(`/api/console/conversations/${id}/messages`, { method: 'POST', body: { text } }); setText(''); load() } catch (err) { setMsg(err.message) }
  }
  const doAction = async (e) => {
    e.preventDefault()
    const payload = act.action === 'reattempt' ? { date: act.date, slot: act.slot }
      : act.action === 'address' ? { line1: act.line1, landmark: act.landmark, pincode: act.pincode, city: c.city }
      : act.action === 'rto' ? { reason: 'Confirmed by ops' } : {}
    const r = await api(`/api/console/conversations/${id}/actions`, { method: 'POST', body: { action: act.action, payload } })
    setMsg(r.ok ? 'Written to TMS.' : `TMS refused: ${r.error}`); load(); onChange()
  }
  const ndr = c.ndr || {}
  return (
    <div className="detail">
      <div className="detail-head">
        <div>
          <div className="detail-title">{c.customer || 'Customer'} · {c.awb}</div>
          <div className="muted">{ndr.brand} · {(ndr.items || [{}])[0].name} · ₹{ndr.cod_amount} COD · {c.city} · {c.phone}</div>
          <div className="tags">
            <span className={`tag st-${c.status}`}>{STATUS_LABEL[c.status] || c.status}</span>
            <span className="tag">{pretty(c.reason_code)}</span>
            {c.language && <span className="tag">{LANGS[c.language] || c.language}</span>}
            {c.outcome && <span className="tag">Outcome: {pretty(c.outcome)}</span>}
            <span className="tag">{ndr.courier_remark}</span>
          </div>
        </div>
        <div className="detail-actions">
          <a className="btn" href={`/chat/${c.id}`} target="_blank" rel="noreferrer">Customer view</a>
          {voice && !['opted_out', 'rto', 'resolved', 'closed_abuse'].includes(c.status) && (
            <button className="btn" onClick={callNow} title="Voice call through Bolna (rings the verified test phone in this demo)">Call now</button>
          )}
          <button className={`btn ${c.human_takeover ? 'warn' : 'primary'}`} onClick={toggle}>{c.human_takeover ? 'Hand back to bot' : 'Take over'}</button>
        </div>
      </div>
      <div className="detail-cols">
        <section className="convo">
          <h3>Conversation</h3>
          <div className="msgs">
            {c.messages.map((m) => (
              <div key={m.id} className={`msg ${m.direction === 'in' ? 'in' : 'out'} ${m.author}`}>
                <div className="msg-meta">{m.author} · {fmtTime(m.at)}</div>
                <div>{m.text}</div>
              </div>
            ))}
          </div>
          {c.human_takeover ? (
            <form className="row" onSubmit={send}>
              <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Reply as Dellivery team…" />
              <button className="btn primary">Send</button>
            </form>
          ) : <p className="muted small">The bot is handling this chat. Take over to reply yourself.</p>}
          <form className="action-box" onSubmit={doAction}>
            <h4>Write an outcome to the TMS</h4>
            <div className="row">
              <select value={act.action} onChange={(e) => setAct({ ...act, action: e.target.value })}>
                <option value="reattempt">Re-attempt</option><option value="address">Address update</option>
                <option value="prepaid">Switch to prepaid</option><option value="rto">Confirm return (RTO)</option>
              </select>
              {act.action === 'reattempt' && <>
                <input type="date" value={act.date} onChange={(e) => setAct({ ...act, date: e.target.value })} required />
                <select value={act.slot} onChange={(e) => setAct({ ...act, slot: e.target.value })}><option>morning</option><option>afternoon</option><option>evening</option></select>
              </>}
              {act.action === 'address' && <>
                <input placeholder="House, street" value={act.line1} onChange={(e) => setAct({ ...act, line1: e.target.value })} required />
                <input placeholder="Landmark" value={act.landmark} onChange={(e) => setAct({ ...act, landmark: e.target.value })} />
                <input placeholder="Pincode" value={act.pincode} onChange={(e) => setAct({ ...act, pincode: e.target.value })} required />
              </>}
              <button className="btn">Write</button>
            </div>
            {msg && <div className="small muted">{msg}</div>}
          </form>
        </section>
        <section className="tl">
          <h3>Shipment timeline</h3>
          <ol className="timeline">
            {c.timeline.map((e) => (
              <li key={e.id} className={`ev ev-${e.type}`}>
                <span className="ev-type">{pretty(e.type)}</span>
                <span className="ev-time">{fmtTime(e.at)}</span>
                <span className="ev-detail">{Object.entries(e.detail || {}).filter(([k, v]) => v !== null && v !== '' && k !== 'payload').map(([k, v]) => `${k.replace(/_/g, ' ')}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ')}</span>
              </li>
            ))}
          </ol>
          <h3>TMS writes</h3>
          {c.writes.length === 0 ? <p className="muted small">None yet.</p> : (
            <table className="mini"><thead><tr><th>Action</th><th>Status</th><th>Tries</th><th>Idempotency key</th></tr></thead>
              <tbody>{c.writes.map((w) => <tr key={w.idem_key}><td>{w.action}</td><td>{w.status}</td><td>{w.attempts}</td><td className="mono">{w.idem_key.slice(0, 22)}…</td></tr>)}</tbody></table>
          )}
        </section>
      </div>
    </div>
  )
}

function Brands() {
  const [rows, setRows] = useState([])
  const load = async () => setRows(await api('/api/console/brands'))
  useEffect(() => { load() }, [])
  const save = async (b) => { await api(`/api/console/brands/${encodeURIComponent(b.brand)}`, { method: 'PUT', body: b }); load() }
  const toggle = (b, key, val) => {
    const set = new Set(b[key]); set.has(val) ? set.delete(val) : set.add(val)
    save({ ...b, [key]: [...set] })
  }
  return (
    <div className="brands">
      <p className="muted">Per-brand rules the agent follows. Turning off an action means the agent will not offer it.</p>
      <table className="list"><thead><tr><th>Brand</th><th>Tone</th><th>Allowed actions</th><th>Languages</th><th>Support contact</th></tr></thead>
        <tbody>{rows.map((b) => (
          <tr key={b.brand}>
            <td>{b.brand}</td>
            <td><select value={b.tone} onChange={(e) => save({ ...b, tone: e.target.value })}><option>friendly</option><option>formal</option></select></td>
            <td>{Object.keys(ACTION_LABEL).map((a) => <label key={a} className="chk"><input type="checkbox" checked={b.allowed_actions.includes(a)} onChange={() => toggle(b, 'allowed_actions', a)} />{ACTION_LABEL[a]}</label>)}</td>
            <td>{Object.keys(LANGS).map((l) => <label key={l} className="chk"><input type="checkbox" checked={b.languages.includes(l)} onChange={() => toggle(b, 'languages', l)} />{LANGS[l]}</label>)}</td>
            <td><input defaultValue={b.ops_contact} onBlur={(e) => e.target.value !== b.ops_contact && save({ ...b, ops_contact: e.target.value })} /></td>
          </tr>))}</tbody></table>
    </div>
  )
}

export default function Console() {
  const [tab, setTab] = useState('convs')
  const [filters, setFilters] = useState({ status: '', reason: '', language: '', brand: '', q: '', attention: '' })
  const [list, setList] = useState({ items: [], total: 0, facets: { brands: [], reasons: [] } })
  const [metrics, setMetrics] = useState(null)
  const [sel, setSel] = useState(new URLSearchParams(window.location.search).get('c') || null)
  const [authNeeded, setAuthNeeded] = useState(false)
  const [demo, setDemo] = useState({ reason_code: 'CUSTOMER_NOT_REACHABLE', language: 'hi' })
  const [note, setNote] = useState('')
  const timer = useRef(null)

  const load = useCallback(async () => {
    try {
      const qs = new URLSearchParams(Object.entries(filters).filter(([, v]) => v !== '')).toString()
      const [l, m] = await Promise.all([api(`/api/console/conversations?limit=100&${qs}`), api('/api/console/metrics')])
      setList(l); setMetrics(m); setAuthNeeded(false)
    } catch (e) { if (e.status === 401) setAuthNeeded(true) }
  }, [filters])
  useEffect(() => { load() }, [load])
  useEffect(() => subscribe(() => { clearTimeout(timer.current); timer.current = setTimeout(load, 400) }), [load])
  useEffect(() => startPolling(load, 15000), [load])

  const select = (id) => { setSel(id); window.history.replaceState(null, '', `/console?c=${id}`) }
  const newDemo = async () => {
    setNote('Creating a test NDR in the TMS sandbox…')
    try { const r = await api('/api/demo/new', { method: 'POST', body: { ...demo, customer_name: 'Test Customer' } }); setNote(''); select(r.conversation_id); window.open(r.chat_path, '_blank'); load() }
    catch (e) { setNote(`Could not create: ${e.message}`) }
  }
  const pollNow = async () => { setNote('Polling the NDR feed…'); try { const r = await api('/api/console/poll?pages=2', { method: 'POST' }); setNote(`Polled: ${r.started} new conversations.`); load() } catch (e) { setNote(e.message) } }

  if (authNeeded) {
    return (
      <div className="landing"><h2>Ops console</h2>
        <form onSubmit={(e) => { e.preventDefault(); setToken(e.target.t.value); load() }}>
          <input name="t" placeholder="Console token" defaultValue={getToken()} /> <button className="btn primary">Open</button>
        </form></div>
    )
  }
  const f = (k) => (e) => setFilters({ ...filters, [k]: e.target.value })
  return (
    <div className="console">
      <header className="topbar">
        <div className="brandmark">NDR Rescue <span className="muted">Dellivery ops console</span></div>
        <nav>
          <button className={tab === 'convs' ? 'tab on' : 'tab'} onClick={() => setTab('convs')}>Conversations</button>
          <button className={tab === 'brands' ? 'tab on' : 'tab'} onClick={() => setTab('brands')}>Brand settings</button>
        </nav>
        <div className="demo">
          <select value={demo.reason_code} onChange={(e) => setDemo({ ...demo, reason_code: e.target.value })}>{REASONS.map((r) => <option key={r} value={r}>{pretty(r)}</option>)}</select>
          <select value={demo.language} onChange={(e) => setDemo({ ...demo, language: e.target.value })}>{Object.entries(LANGS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <button className="btn primary" onClick={newDemo}>New test NDR</button>
          <button className="btn" onClick={pollNow}>Poll feed</button>
        </div>
      </header>
      {note && <div className="note">{note}</div>}
      <Metrics m={metrics} />
      {tab === 'brands' ? <Brands /> : (
        <div className="split">
          <aside className="listpane">
            <div className="filters">
              <input placeholder="Search AWB or city" value={filters.q} onChange={f('q')} />
              <select value={filters.attention} onChange={f('attention')}><option value="">All chats</option><option value="true">Needs ops</option></select>
              <select value={filters.status} onChange={f('status')}><option value="">All statuses</option>{STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}</select>
              <select value={filters.reason} onChange={f('reason')}><option value="">All reasons</option>{REASONS.map((r) => <option key={r} value={r}>{pretty(r)}</option>)}</select>
              <select value={filters.language} onChange={f('language')}><option value="">All languages</option>{Object.entries(LANGS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
              <select value={filters.brand} onChange={f('brand')}><option value="">All brands</option>{list.facets.brands.map((b) => <option key={b}>{b}</option>)}</select>
            </div>
            <div className="list-count">{list.total} conversations</div>
            <ul className="convlist">
              {list.items.map((c) => (
                <li key={c.id} className={`${sel === c.id ? 'sel' : ''} ${c.needs_attention ? 'attn' : ''}`} onClick={() => select(c.id)}>
                  <div className="cl-top"><b>{c.customer || '—'}</b><span className="muted">{c.awb}</span></div>
                  <div className="cl-sub">{c.brand} · {pretty(c.reason_code)} · {LANGS[c.language] || c.language}</div>
                  <div className="cl-foot"><span className={`tag st-${c.status}`}>{STATUS_LABEL[c.status] || c.status}</span>{c.human_takeover && <span className="tag warn">Human</span>}<span className="muted">{fmtTime(c.updated_at)}</span></div>
                </li>
              ))}
            </ul>
          </aside>
          <Detail id={sel} onChange={load} />
        </div>
      )}
    </div>
  )
}
