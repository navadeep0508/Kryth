import { useState } from 'react'
import './theme.css'
import { Hero } from './Hero'

export default function App() {
  const [count, setCount] = useState(0)

  return (
    <main
      id="app-root"
      style={{ padding: 24, fontFamily: 'Arial, sans-serif' }}
    >
      <Hero />
      <div className="mt-3 flex items-center gap-3">
        <button
          id="tailwind-button"
          className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-500"
          onClick={() => setCount((value) => value + 1)}
        >
          Tailwind button
        </button>
        <img
          id="fixture-image"
          width={64}
          height={44}
          className="rounded border border-slate-300"
          alt="Sample"
          src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='64' height='44'%3E%3Crect width='64' height='44' fill='%23dbeafe'/%3E%3Ccircle cx='32' cy='22' r='12' fill='%232563eb'/%3E%3C/svg%3E"
        />
      </div>
      <div className="external-card mt-3" id="external-card">
        <h3 className="responsive-title" id="external-title">
          External stylesheet rule
        </h3>
        <p
          id="inline-style"
          style={{ color: 'var(--brand)', fontWeight: 600 }}
        >
          Inline style with a CSS variable
        </p>
      </div>
      <p className="mt-2 text-xs text-slate-500" id="counter">
        Clicks: {count}
      </p>
      <div className="mt-3" id="upload-demo">
        <input
          id="file-input"
          type="file"
          accept=".txt"
          defaultValue="demo.txt"
        />
      </div>
    </main>
  )
}
