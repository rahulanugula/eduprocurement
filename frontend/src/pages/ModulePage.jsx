import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { Download, Eye, RefreshCw, Search } from 'lucide-react'
import api, { extractError, formatCurrency } from '../api/client'
import { useToast } from '../components/ToastProvider'
import Modal from '../components/Modal'
import StatusBadge from '../components/StatusBadge'

const MODULES = {
  sourcing: { title: 'RFQ & Quotations', endpoints: [['RFQs', '/sourcing/rfqs'], ['Quotations', '/sourcing/quotations']] },
  vendors: { title: 'Vendors', endpoints: [['Vendors', '/vendors']] },
  'purchase-orders': { title: 'Purchase Orders', endpoints: [['Purchase orders', '/purchase-orders']] },
  receiving: { title: 'Goods Receipt / GRN', endpoints: [['Goods receipts', '/receiving/grns']] },
  invoices: { title: 'Invoices & Payments', endpoints: [['Invoices', '/invoices'], ['Payments', '/invoices/payments']] },
  assets: { title: 'Fixed Assets', endpoints: [['Assets', '/assets']] },
  planning: { title: 'Annual Planning', endpoints: [['Annual plans', '/planning'], ['Consolidation', '/planning/consolidation']] },
  contracts: { title: 'Contracts & AMC', endpoints: [['Contracts', '/contracts']] },
  users: { title: 'User Management', endpoints: [['Users', '/admin/users'], ['Roles', '/admin/roles']] },
  governance: { title: 'Governance & Audit', endpoints: [['Audit log', '/admin/audit-logs'], ['Exceptions', '/admin/exceptions'], ['Conflicts of interest', '/admin/conflict-of-interest']] },
  settings: { title: 'System Settings', endpoints: [['Configurations', '/admin/configurations'], ['Departments', '/admin/departments'], ['Delegations', '/admin/delegations']] },
}

const APPROVAL_SOURCES = [
  ['Requirements', '/requirements', (x) => ['Submitted', 'Under Review'].includes(x.status)],
  ['Requisitions', '/requisitions', (x) => x.status === 'Submitted'],
  ['Purchase orders', '/purchase-orders', (x) => x.status === 'Pending Approval'],
  ['RFQ selections', '/sourcing/rfqs', (x) => x.selection_status === 'Pending Approval'],
  ['Payment proposals', '/invoices/payments', (x) => x.status === 'Pending Approval'],
  ['Exceptions', '/admin/exceptions', (x) => x.status === 'Pending Approval'],
  ['Annual plans', '/planning', (x) => ['Submitted', 'Pending Approval'].includes(x.status)],
]

function rowsFrom(data) {
  if (Array.isArray(data)) return data
  if (Array.isArray(data?.items)) return data.items
  if (Array.isArray(data?.value)) return data.value
  return data && typeof data === 'object' ? [data] : []
}

function displayValue(value) {
  if (value == null || value === '') return '—'
  if (typeof value === 'object') return Array.isArray(value) ? `${value.length} entries` : JSON.stringify(value)
  if (typeof value === 'number' && /amount|value|price|budget|cost|total|balance/i.test(String(value))) return formatCurrency(value)
  return String(value)
}

function DataSection({ title, rows, loading, query, onView }) {
  const filtered = rows.filter((row) => JSON.stringify(row).toLowerCase().includes(query.toLowerCase()))
  const columns = [...new Set(filtered.flatMap((row) => Object.keys(row || {})))].filter((key) => !['_id', 'hashed_password', 'read_by', 'timeline'].includes(key)).slice(0, 7)
  return (
    <section className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
      <div className="border-b border-slate-100 px-4 py-3 flex items-center justify-between">
        <h3 className="font-semibold text-sm text-slate-800">{title}</h3><span className="text-xs text-slate-500">{filtered.length} records</span>
      </div>
      {loading ? <div className="p-6 text-sm text-slate-400">Loading records…</div> : filtered.length === 0 ? <div className="p-6 text-sm text-slate-500">No matching records.</div> : (
        <div className="overflow-x-auto"><table className="w-full text-left text-xs"><thead className="bg-slate-50 text-slate-600"><tr>{columns.map((col) => <th key={col} className="px-4 py-3 font-semibold whitespace-nowrap">{col.replaceAll('_', ' ')}</th>)}{onView && <th className="px-4 py-3 text-right font-semibold">Actions</th>}</tr></thead><tbody className="divide-y divide-slate-100">{filtered.map((row, i) => <tr key={row.id || row.code || i} className="hover:bg-slate-50">{columns.map((col) => <td key={col} className="px-4 py-3 max-w-64 truncate" title={displayValue(row[col])}>{col === 'status' ? <StatusBadge status={row[col]} /> : displayValue(row[col])}</td>)}{onView && <td className="px-4 py-3 text-right"><button type="button" onClick={() => onView(row)} className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-brand-700 hover:bg-brand-50"><Eye className="h-3.5 w-3.5" /> View</button></td>}</tr>)}</tbody></table></div>
      )}
    </section>
  )
}

export default function ModulePage({ moduleKey }) {
  const { addToast } = useToast()
  const config = MODULES[moduleKey]
  const [sections, setSections] = useState([])
  const [loading, setLoading] = useState(true)
  const [query, setQuery] = useState('')
  const [viewRecord, setViewRecord] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    const results = await Promise.all(config.endpoints.map(async ([title, path]) => {
      try { const response = await api.get(path); return { title, rows: rowsFrom(response.data), error: '' } }
      catch (err) { return { title, rows: [], error: extractError(err) } }
    }))
    setSections(results)
    const failed = results.filter((section) => section.error)
    if (failed.length) addToast(`${failed[0].title}: ${failed[0].error}`, 'error')
    setLoading(false)
  }, [config, addToast])

  useEffect(() => { load() }, [load])

  const csv = useMemo(() => sections.flatMap(({ title, rows }) => rows.map((row) => ({ section: title, ...row }))), [sections])
  const exportCsv = () => {
    if (!csv.length) return addToast('There are no records to export', 'info')
    const columns = [...new Set(csv.flatMap((row) => Object.keys(row)))].filter((key) => !['_id', 'hashed_password'].includes(key))
    const quote = (value) => `"${String(typeof value === 'object' ? JSON.stringify(value ?? '') : value ?? '').replaceAll('"', '""')}"`
    const content = [columns.map(quote).join(','), ...csv.map((row) => columns.map((col) => quote(row[col])).join(','))].join('\n')
    const url = URL.createObjectURL(new Blob([content], { type: 'text/csv;charset=utf-8' }))
    const link = document.createElement('a'); link.href = url; link.download = `${moduleKey}-export.csv`; link.click(); URL.revokeObjectURL(url)
  }

  if (!config) return <div className="rounded-2xl bg-white border p-6">Unknown module.</div>
  return <div className="space-y-5">
    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3"><div><h2 className="text-xl font-bold text-slate-900">{config.title}</h2><p className="text-xs text-slate-500 mt-1">Live workspace records and exports.</p></div><div className="flex gap-2"><button onClick={load} className="rounded-xl border bg-white px-3 py-2 text-xs font-semibold inline-flex items-center gap-2"><RefreshCw className="h-4 w-4"/>Refresh</button><button onClick={exportCsv} className="rounded-xl bg-brand-600 px-3 py-2 text-xs font-semibold text-white inline-flex items-center gap-2"><Download className="h-4 w-4"/>Export CSV</button></div></div>
    <label className="flex items-center gap-2 rounded-xl border bg-white px-3 py-2.5 max-w-md"><Search className="h-4 w-4 text-slate-400"/><input aria-label="Search records" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search this workspace" className="w-full text-sm outline-none"/></label>
    {sections.map((section) => <React.Fragment key={section.title}>{section.error ? <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">{section.title} could not load: {section.error}</div> : <DataSection title={section.title} rows={section.rows} loading={loading} query={query} onView={['receiving', 'assets'].includes(moduleKey) ? (row) => setViewRecord({ title: section.title, row }) : undefined}/>}</React.Fragment>)}
    <Modal open={!!viewRecord} onClose={() => setViewRecord(null)} title={viewRecord ? `${viewRecord.title} Details` : 'Details'}>
      {viewRecord && (
        <dl className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          {Object.entries(viewRecord.row).filter(([key]) => !['_id', 'hashed_password'].includes(key)).map(([key, value]) => (
            <div key={key} className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-2">
              <dt className="font-semibold text-slate-500">{key.replaceAll('_', ' ')}</dt>
              <dd className="mt-1 text-slate-900 break-words">{displayValue(value)}</dd>
            </div>
          ))}
        </dl>
      )}
    </Modal>
  </div>
}

export function ApprovalsPage() {
  const [sections, setSections] = useState([])
  const [loading, setLoading] = useState(true)
  const load = useCallback(async () => {
    setLoading(true)
    const results = await Promise.all(APPROVAL_SOURCES.map(async ([title, path, predicate]) => {
      try { const response = await api.get(path); return { title, rows: rowsFrom(response.data).filter(predicate), error: '' } }
      catch (err) { return { title, rows: [], error: extractError(err) } }
    }))
    setSections(results); setLoading(false)
  }, [])
  useEffect(() => { load() }, [load])
  return <div className="space-y-5"><div className="flex items-center justify-between"><div><h2 className="text-xl font-bold">Approvals Queue</h2><p className="text-xs text-slate-500 mt-1">Pending decisions across procurement workflows.</p></div><button onClick={load} className="rounded-xl border bg-white px-3 py-2 text-xs font-semibold inline-flex items-center gap-2"><RefreshCw className="h-4 w-4"/>Refresh</button></div>{sections.map((section) => <DataSection key={section.title} title={section.title} rows={section.rows} loading={loading} query=""/>)}</div>
}

export function ReportsPage() {
  const [reports, setReports] = useState([])
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => { api.get('/reports/catalog').then((res) => setReports(rowsFrom(res.data))).catch((err) => setError(extractError(err))) }, [])
  const openReport = async (key) => { setError(''); try { const res = await api.get(`/reports/preview/${key}`); setPreview({ key, data: res.data }) } catch (err) { setError(extractError(err)) } }
  const download = async (key, format) => {
    try {
      const response = await api.get(`/reports/export/${key}?fmt=${format === 'xlsx' ? 'excel' : 'pdf'}`, { responseType: 'blob' })
      const url = URL.createObjectURL(response.data)
      const a = document.createElement('a'); a.href = url; a.download = `${key}.${format === 'xlsx' ? 'xlsx' : 'pdf'}`; a.click(); URL.revokeObjectURL(url)
    } catch (err) { setError(extractError(err)) }
  }
  return <div className="space-y-5"><div><h2 className="text-xl font-bold">Reports & MIS</h2><p className="text-xs text-slate-500 mt-1">Preview operational reports or download Excel and PDF exports.</p></div>{error && <p className="rounded-xl bg-rose-50 border border-rose-200 p-3 text-sm text-rose-700">{error}</p>}<div className="grid sm:grid-cols-2 xl:grid-cols-3 gap-3">{reports.map((r) => <article key={r.key} className="rounded-2xl border bg-white p-4"><p className="font-semibold text-sm">{r.name}</p><p className="text-xs text-slate-500 mt-1">{r.module}</p><div className="flex gap-2 mt-4"><button onClick={() => openReport(r.key)} className="rounded-lg bg-brand-600 text-white px-3 py-1.5 text-xs font-semibold">Preview</button><button onClick={() => download(r.key, 'xlsx')} className="rounded-lg border px-3 py-1.5 text-xs">Excel</button><button onClick={() => download(r.key, 'pdf')} className="rounded-lg border px-3 py-1.5 text-xs">PDF</button></div></article>)}</div>{preview && <section className="rounded-2xl border bg-white p-4"><h3 className="font-semibold">Preview: {preview.key}</h3><pre className="mt-3 max-h-96 overflow-auto rounded-xl bg-slate-50 p-3 text-xs">{JSON.stringify(preview.data, null, 2)}</pre></section>}</div>
}
