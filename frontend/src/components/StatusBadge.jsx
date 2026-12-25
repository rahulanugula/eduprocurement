import React from 'react'

const STATUS_STYLES = {
  Approved: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  Fulfilled: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  Issued: 'bg-blue-50 text-blue-700 border-blue-200',
  'Vendor Acknowledged': 'bg-indigo-50 text-indigo-700 border-indigo-200',
  Accepted: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  Paid: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  Settled: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  Active: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  'In Use': 'bg-emerald-50 text-emerald-700 border-emerald-200',
  Awarded: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  Closed: 'bg-slate-100 text-slate-700 border-slate-300',
  'Matched — Ready for Payment': 'bg-emerald-50 text-emerald-700 border-emerald-200',
  'Approved — Ready for Settlement': 'bg-blue-50 text-blue-700 border-blue-200',
  'Approved Baseline': 'bg-emerald-50 text-emerald-700 border-emerald-200',
  'Within Budget': 'bg-emerald-50 text-emerald-700 border-emerald-200',
  Reserved: 'bg-indigo-50 text-indigo-700 border-indigo-200',
  Submitted: 'bg-sky-50 text-sky-700 border-sky-200',
  Open: 'bg-sky-50 text-sky-700 border-sky-200',
  Draft: 'bg-slate-100 text-slate-600 border-slate-200',
  Potential: 'bg-slate-100 text-slate-600 border-slate-200',
  'Stock Check': 'bg-amber-50 text-amber-800 border-amber-200',
  'Stock Reserved': 'bg-indigo-50 text-indigo-700 border-indigo-200',
  'Partially Reserved': 'bg-indigo-50 text-indigo-700 border-indigo-200',
  'Partially Fulfilled': 'bg-amber-50 text-amber-800 border-amber-200',
  'Partially Delivered': 'bg-amber-50 text-amber-800 border-amber-200',
  'Partially Accepted': 'bg-amber-50 text-amber-800 border-amber-200',
  'Partially Paid': 'bg-amber-50 text-amber-800 border-amber-200',
  'Pending Approval': 'bg-amber-50 text-amber-800 border-amber-200',
  'Pending Inspection': 'bg-amber-50 text-amber-800 border-amber-200',
  'Selection Pending Approval': 'bg-amber-50 text-amber-800 border-amber-200',
  'Payment Approval Pending': 'bg-amber-50 text-amber-800 border-amber-200',
  'Procurement Required': 'bg-violet-50 text-violet-700 border-violet-200',
  'RFQ Created': 'bg-violet-50 text-violet-700 border-violet-200',
  'Comparative Statement Ready': 'bg-indigo-50 text-indigo-700 border-indigo-200',
  'On Hold — Match Exception': 'bg-rose-50 text-rose-700 border-rose-200',
  'On Hold': 'bg-rose-50 text-rose-700 border-rose-200',
  'Insufficient — Exception Required': 'bg-rose-50 text-rose-700 border-rose-200',
  Rejected: 'bg-rose-50 text-rose-700 border-rose-200',
  Cancelled: 'bg-rose-50 text-rose-700 border-rose-200',
  Suspended: 'bg-rose-50 text-rose-700 border-rose-200',
  Blocked: 'bg-rose-50 text-rose-700 border-rose-200',
  Reversed: 'bg-rose-50 text-rose-700 border-rose-200',
  Disposed: 'bg-slate-200 text-slate-700 border-slate-300',
  'Returned for Modification': 'bg-orange-50 text-orange-700 border-orange-200',
  'Pending Disposal': 'bg-orange-50 text-orange-700 border-orange-200',
  'Issued - Awaiting Acknowledgement': 'bg-teal-50 text-teal-700 border-teal-200',
  'Receipt Discrepancy - Under Review': 'bg-rose-50 text-rose-700 border-rose-200',
  'Pending Stock': 'bg-amber-50 text-amber-800 border-amber-200',
  'Pending Classification': 'bg-slate-100 text-slate-700 border-slate-300',
  'External / Service Pending': 'bg-sky-50 text-sky-700 border-sky-200',
  'Pending Return': 'bg-amber-50 text-amber-800 border-amber-200',
  'Partially Returned': 'bg-blue-50 text-blue-700 border-blue-200',
  Returned: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  ISSUE_REVERSAL: 'bg-purple-50 text-purple-700 border-purple-200',
  RETURN_DAMAGED: 'bg-rose-50 text-rose-700 border-rose-200',
  RETURN_GOOD: 'bg-emerald-50 text-emerald-700 border-emerald-200',
}

export default function StatusBadge({ status }) {
  const cls = STATUS_STYLES[status] || 'bg-slate-100 text-slate-700 border-slate-200'
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border whitespace-nowrap ${cls}`}>
      {status || '—'}
    </span>
  )
}
