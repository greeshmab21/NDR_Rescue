import React from 'react'
import Chat from './Chat.jsx'
import Console from './Console.jsx'

export default function App() {
  const path = window.location.pathname
  const m = path.match(/^\/chat\/([\w-]+)/)
  if (m) return <Chat id={m[1]} />
  if (path.startsWith('/console')) return <Console />
  return (
    <div className="landing">
      <h1>NDR Rescue</h1>
      <p>An AI agent that reaches customers after a failed cash-on-delivery attempt, fixes the problem in their language, and writes the result back to the Dellivery TMS.</p>
      <div className="landing-links">
        <a className="btn primary" href="/console">Open ops console</a>
        <a className="btn" href="https://github.com/greeshmab21/NDR_Rescue">Source code</a>
      </div>
      <p className="muted">Customers chat on <code>/chat/&lt;conversation id&gt;</code>. Use “New test NDR” in the console to start one.</p>
    </div>
  )
}
