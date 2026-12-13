import React from 'react'
import { CheckCircle2, Clock } from 'lucide-react'

export default function WorkflowTimeline({ timeline = [] }) {
  if (!timeline.length) {
    return <p className="text-sm text-slate-500 italic">No workflow events recorded yet.</p>
  }
  return (
    <div className="space-y-3">
      {timeline.map((ev, idx) => (
        <div key={idx} className="flex gap-3">
          <div className="flex flex-col items-center">
            <div className="flex h-6 w-6 items-center justify-center rounded-full bg-brand-50 text-brand-600 border border-brand-200">
              {idx === timeline.length - 1 ? <Clock className="h-3.5 w-3.5" /> : <CheckCircle2 className="h-3.5 w-3.5" />}
            </div>
            {idx < timeline.length - 1 && <div className="w-px flex-1 bg-slate-200 my-1" />}
          </div>
          <div className="pb-2 flex-1">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-semibold text-slate-900">{ev.status}</span>
              <span className="text-xs text-slate-400">{String(ev.timestamp || '').slice(0, 19).replace('T', ' ')}</span>
            </div>
            <p className="text-xs text-slate-600 mt-0.5">{ev.note}</p>
            <p className="text-[11px] text-slate-400 mt-0.5">By: {ev.actor}</p>
          </div>
        </div>
      ))}
    </div>
  )
}
