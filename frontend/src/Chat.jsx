import React, { useEffect, useRef, useState } from 'react'
import { startPolling } from './api.js'

export default function Chat({ id }) {
  const [data, setData] = useState(null)
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const [err, setErr] = useState('')
  const end = useRef(null)

  const load = async () => {
    const r = await fetch(`/api/chat/${id}`)
    if (!r.ok) { setErr('This chat link is not valid.'); return }
    setData(await r.json())
  }
  useEffect(() => { load(); return startPolling(load, 3000) }, [id])
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth' }) }, [data?.messages?.length])

  const send = async (e) => {
    e.preventDefault()
    const t = text.trim()
    if (!t || sending) return
    setSending(true); setText('')
    setData((d) => d && { ...d, messages: [...d.messages, { id: 'tmp', author: 'customer', direction: 'in', text: t, at: new Date().toISOString() }] })
    try {
      const r = await fetch(`/api/chat/${id}/messages`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: t }) })
      setData(await r.json())
    } finally { setSending(false) }
  }

  if (err) return <div className="chat-shell"><p className="center muted">{err}</p></div>
  if (!data) return <div className="chat-shell"><p className="center muted">Loading…</p></div>
  return (
    <div className="chat-shell">
      <header className="chat-head">
        <div className="avatar">D</div>
        <div>
          <div className="chat-title">Dellivery · {data.brand}</div>
          <div className="chat-sub">Order {data.awb} · {data.item}</div>
        </div>
      </header>
      <main className="chat-body">
        {data.messages.map((m) => (
          <div key={m.id + m.at} className={`bubble ${m.direction === 'in' ? 'me' : 'them'}`}>
            {m.author === 'agent' && <div className="bubble-tag">Dellivery team</div>}
            <div className="bubble-text">{m.text}</div>
            <div className="bubble-time">{new Date(m.at).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}</div>
          </div>
        ))}
        {sending && <div className="bubble them typing">…</div>}
        <div ref={end} />
      </main>
      <form className="chat-input" onSubmit={send}>
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a message" autoFocus />
        <button type="submit" disabled={!text.trim() || sending}>Send</button>
      </form>
    </div>
  )
}
