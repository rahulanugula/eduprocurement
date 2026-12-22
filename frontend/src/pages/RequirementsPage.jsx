import React, { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { CheckCircle2, Eye, PackageCheck, Plus, Search, Upload, XCircle } from 'lucide-react'
import api, { extractError, formatCurrency } from '../api/client'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../components/ToastProvider'
import Modal from '../components/Modal'
import StatusBadge from '../components/StatusBadge'
import WorkflowTimeline from '../components/WorkflowTimeline'

export default function RequirementsPage() {
  const [urlParams] = useSearchParams()
  const { user, hasRole } = useAuth()
  const { addToast } = useToast()
  const [reqs, setReqs] = useState([])
  const [items, setItems] = useState([])
  const [stores, setStores] = useState([])
  const [issues, setIssues] = useState([])
  const [catalogItemInput, setCatalogItemInput] = useState('')
  const [lineDrafts, setLineDrafts] = useState([])
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState(urlParams.get('status') || '')
  const [loading, setLoading] = useState(true)

  const [createOpen, setCreateOpen] = useState(false)
  const [detailReq, setDetailReq] = useState(null)
  const [stockModal, setStockModal] = useState(null)
  const [stockPreview, setStockPreview] = useState(null)
  const [reviewModal, setReviewModal] = useState(null)
  const [receiptIssue, setReceiptIssue] = useState(null)
  const [receiptForm, setReceiptForm] = useState({ received_qty: '', condition: 'Good', discrepancy_type: '', remarks: '' })

  const [form, setForm] = useState({
    item_id: '',
    item_name: '',
    category: 'Stationery & Classroom',
    item_type: 'Consumable',
    description: '',
    quantity: 10,
    unit_of_measurement: 'Nos',
    purpose: '',
    required_by_date: new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10),
    priority: 'Normal',
    attachments: [],
    submit_immediately: true,
  })

  const [stockForm, setStockForm] = useState({
    store_id: 'STR-CENTRAL',
    action: 'issue',
    issue_qty: '',
    substitute_item_id: '',
    is_returnable: false,
    expected_return_date: '',
    remarks: '',
  })

  const [reviewForm, setReviewForm] = useState({ decision: 'Approve', reason: '' })

  const loadData = async () => {
    setLoading(true)
    try {
      const [rRes, iRes, sRes, issueRes] = await Promise.all([
        api.get('/requirements'),
        api.get('/inventory/items'),
        api.get('/inventory/stores'),
        api.get('/inventory/issues'),
      ])
      setReqs(rRes.data || [])
      setItems(iRes.data || [])
      setStores(sRes.data || [])
      setIssues(issueRes.data || [])
    } catch (err) {
      addToast(extractError(err), 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [])

  useEffect(() => {
    setStatusFilter(urlParams.get('status') || '')
  }, [urlParams])

  const handleItemSelect = (itemId) => {
    const found = items.find((i) => i.id === itemId)
    if (found) {
      setForm((f) => ({
        ...f,
        item_id: found.id,
        item_name: found.name,
        category: found.category,
        item_type: found.item_type,
        unit_of_measurement: found.unit_of_measurement,
      }))
      setCatalogItemInput(`${found.name} (${found.item_code})`)
    } else {
      setForm((f) => ({ ...f, item_id: '' }))
      setCatalogItemInput('')
    }
  }

  const handleFileUpload = async (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    const fd = new FormData()
    fd.append('file', file)
    try {
      const res = await api.post('/admin/uploads', fd)
      setForm((f) => ({ ...f, attachments: [...f.attachments, res.data] }))
      addToast(`Uploaded ${res.data.filename}`, 'success')
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const handleCreate = async (e) => {
    e.preventDefault()
    try {
      const currentLine = {
        item_id: form.item_id || null, item_name: form.item_name,
        category: form.category, item_type: form.item_type,
        description: form.description, quantity: Number(form.quantity),
        unit_of_measurement: form.unit_of_measurement,
      }
      const lines = [...lineDrafts, ...(currentLine.item_name.trim() ? [currentLine] : [])]
      await api.post('/requirements', {
        ...form,
        lines,
      })
      addToast('Requirement raised successfully', 'success')
      setCreateOpen(false)
      setLineDrafts([])
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const openStockCheck = async (req) => {
    setStockModal(req)
    try {
      const res = await api.get(`/requirements/${req.id}/stock-availability`)
      setStockPreview(res.data)
      const firstStore = res.data.store_breakdown?.[0]?.store_id || req.preferred_store_id || 'STR-CENTRAL'
      setStockForm({
        store_id: firstStore,
        action: 'issue',
        issue_qty: '',
        substitute_item_id: '',
        is_returnable: req.item_type === 'Returnable',
        expected_return_date: '',
        remarks: '',
      })
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const executeStockCheck = async (e) => {
    e.preventDefault()
    try {
      const payload = {
        ...stockForm,
        issue_qty: stockForm.issue_qty === '' ? null : Number(stockForm.issue_qty),
        expected_return_date: stockForm.expected_return_date || null,
      }
      const res = await api.post(`/requirements/${stockModal.id}/stock-check`, payload)
      addToast(`Stock check updated: ${res.data.status}`, 'success')
      setStockModal(null)
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const handleReviewSubmit = async (e) => {
    e.preventDefault()
    try {
      const res = await api.put(`/requirements/${reviewModal.id}/review`, reviewForm)
      addToast(`Requirement ${res.data.id} → ${res.data.status}`, 'success')
      setReviewModal(null)
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const handleSubstituteDecision = async (reqId, accepted) => {
    try {
      await api.put(`/requirements/${reqId}/substitute-decision`, {
        accepted,
        remarks: accepted ? 'Requester accepted substitute item' : 'Requester declined substitute',
      })
      addToast(accepted ? 'Substitute accepted' : 'Substitute declined', 'info')
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const handleIssueReserved = async (reqId) => {
    try {
      await api.post(`/requirements/${reqId}/issue-reserved`)
      addToast('Reserved stock handed over and issued!', 'success')
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const submitReceipt = async (e) => {
    e.preventDefault()
    try {
      await api.post(`/requirements/issues/${receiptIssue.id}/receipt`, {
        ...receiptForm, received_qty: Number(receiptForm.received_qty),
      })
      addToast('Receipt report recorded', 'success')
      setReceiptIssue(null)
      loadData()
    } catch (err) { addToast(extractError(err), 'error') }
  }

  const canReview = hasRole('Department Head (HOD)', 'Principal', 'Management/Admin', 'System Administrator')
  const canStockCheck = hasRole('Store Manager', 'System Administrator', 'Management/Admin')
  const canRaiseRequirement = !hasRole('Store Manager')

  const filtered = reqs.filter((r) => {
    if (statusFilter && r.status !== statusFilter) return false
    const receiptFilter = urlParams.get('receipt')
    if (receiptFilter === 'pending' && !issues.some((issue) => issue.reference_id === r.id && (!issue.receipt_status || issue.receipt_status === 'Awaiting Acknowledgement'))) return false
    if (receiptFilter === 'disputed' && !issues.some((issue) => issue.reference_id === r.id && issue.receipt_status === 'Discrepancy - Under Review')) return false
    if (search) {
      const s = search.toLowerCase()
      return (
        r.id.toLowerCase().includes(s) ||
        r.item_name.toLowerCase().includes(s) ||
        r.department_name.toLowerCase().includes(s) ||
        r.requester_name.toLowerCase().includes(s)
      )
    }
    return true
  })

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Requirement Management & Stock-First Check</h2>
          <p className="text-xs text-slate-500">
            Every approved requirement undergoes mandatory Store Stock Check before any Purchase Requisition is allowed.
          </p>
        </div>
        {canRaiseRequirement && (
          <button
            onClick={() => setCreateOpen(true)}
            className="inline-flex items-center gap-2 rounded-xl bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold px-4 py-2.5 shadow-sm transition"
          >
            <Plus className="h-4 w-4" /> Raise Requirement
          </button>
        )}
      </div>

      {/* Filters */}
      <div className="flex flex-wrap gap-3 bg-white p-3.5 rounded-2xl border border-slate-200">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search REQ ID, item, department, requester..."
            className="w-full rounded-xl border border-slate-200 pl-9 pr-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-brand-500"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-xl border border-slate-200 px-3 py-2 text-xs bg-white"
        >
          <option value="">All Statuses</option>
          {['Draft', 'Submitted', 'Stock Check', 'Stock Reserved', 'Partially Fulfilled', 'Issued - Awaiting Acknowledgement', 'Receipt Discrepancy - Under Review', 'Fulfilled', 'Pending Stock', 'Returned for Modification', 'Rejected', 'Cancelled', 'Closed'].map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
      </div>

      {/* Table */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden shadow-xs">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold">
              <tr>
                <th className="px-4 py-3">Req ID</th>
                <th className="px-4 py-3">Item & Type</th>
                <th className="px-4 py-3">Department / Requester</th>
                <th className="px-4 py-3 text-right">Req Qty</th>
                <th className="px-4 py-3 text-right">Issued</th>
                <th className="px-4 py-3 text-right">Shortfall (PR)</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr><td colSpan={8} className="p-8 text-center text-slate-400">Loading requirements...</td></tr>
              ) : filtered.length === 0 ? (
                <tr><td colSpan={8} className="p-8 text-center text-slate-400">No requirements match your filters.</td></tr>
              ) : (
                filtered.map((r) => (
                  <tr key={r.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3 font-semibold text-brand-700 whitespace-nowrap">
                      {r.id}
                      <div className="text-[10px] text-slate-400 font-normal">Due: {r.required_by_date}</div>
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-semibold text-slate-900">{r.item_name}</p>
                      <p className="text-[11px] text-slate-500">{r.category} • {r.item_type} • {r.priority}</p>
                      {r.substitute_proposal?.status === 'Pending Requester Acceptance' && (
                        <div className="mt-1 rounded-lg bg-amber-50 border border-amber-200 p-1.5 text-[11px] text-amber-900">
                          Substitute proposed: <strong>{r.substitute_proposal.substitute_item_name}</strong>
                          <div className="flex gap-2 mt-1">
                            <button onClick={() => handleSubstituteDecision(r.id, true)} className="text-emerald-700 font-bold hover:underline">Accept</button>
                            <button onClick={() => handleSubstituteDecision(r.id, false)} className="text-rose-700 font-bold hover:underline">Decline</button>
                          </div>
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-medium text-slate-800">{r.department_name}</p>
                      <p className="text-[11px] text-slate-500">{r.requester_name}</p>
                    </td>
                    <td className="px-4 py-3 text-right font-medium">{r.quantity} {r.unit_of_measurement}</td>
                    <td className="px-4 py-3 text-right text-emerald-700 font-medium">{r.issued_qty || 0}</td>
                    <td className="px-4 py-3 text-right font-semibold text-violet-700">{r.outstanding_qty ?? r.quantity}</td>
                    <td className="px-4 py-3"><StatusBadge status={r.status} /></td>
                    <td className="px-4 py-3 text-right">
                      <div className="flex items-center justify-end gap-1.5">
                        <button
                          onClick={() => setDetailReq(r)}
                          className="rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-100"
                          title="View Details & Timeline"
                        >
                          <Eye className="h-3.5 w-3.5" />
                        </button>
                        {r.status === 'Draft' && r.requester_id === user?.id && (
                          <button
                            onClick={async () => {
                              await api.put(`/requirements/${r.id}/submit`)
                              addToast('Requirement submitted', 'success')
                              loadData()
                            }}
                            className="rounded-lg bg-sky-600 text-white px-2.5 py-1 text-[11px] font-semibold hover:bg-sky-700"
                          >
                            Submit
                          </button>
                        )}
                        {canReview && (r.status === 'Submitted' || r.status === 'Under Review') && (
                          <button
                            onClick={() => {
                              setReviewModal(r)
                              setReviewForm({ decision: 'Approve', reason: '' })
                            }}
                            className="rounded-lg bg-emerald-600 text-white px-2.5 py-1 text-[11px] font-semibold hover:bg-emerald-700"
                          >
                            Review
                          </button>
                        )}
                        {canStockCheck && (r.status === 'Stock Check' || r.status === 'Approved') && (
                          <button
                            onClick={() => openStockCheck(r)}
                            className="inline-flex items-center gap-1 rounded-lg bg-amber-600 text-white px-2.5 py-1 text-[11px] font-semibold hover:bg-amber-700"
                          >
                            <PackageCheck className="h-3.5 w-3.5" /> Stock Check
                          </button>
                        )}
                        {canStockCheck && r.status === 'Stock Reserved' && (
                          <button
                            onClick={() => handleIssueReserved(r.id)}
                            className="rounded-lg bg-indigo-600 text-white px-2.5 py-1 text-[11px] font-semibold hover:bg-indigo-700"
                          >
                            Handover Reserved
                          </button>
                        )}
                        {issues.filter((issue) => issue.reference_id === r.id && (!issue.receipt_status || issue.receipt_status === 'Awaiting Acknowledgement')).map((issue) => (
                          <button key={issue.id} onClick={() => {
                            setReceiptIssue(issue)
                            setReceiptForm({ received_qty: String(issue.quantity), condition: 'Good', discrepancy_type: '', remarks: '' })
                          }} className="rounded-lg bg-teal-600 text-white px-2.5 py-1 text-[11px] font-semibold">Confirm receipt</button>
                        ))}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Create Requirement Modal */}
      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Raise a Requirement" subtitle="Add one or more items to the same request.">
        <form onSubmit={handleCreate} className="space-y-4 text-xs">
          {lineDrafts.length > 0 && <div className="space-y-2 rounded-xl bg-slate-50 p-3">
            <p className="font-semibold text-slate-700">Items in this request</p>
            {lineDrafts.map((line, index) => <div key={`${line.item_id}-${index}`} className="flex items-center justify-between rounded-lg bg-white px-3 py-2">
              <span>{line.item_name} · {line.quantity} {line.unit_of_measurement}</span>
              <button type="button" aria-label={`Remove ${line.item_name}`} onClick={() => setLineDrafts((old) => old.filter((_, i) => i !== index))} className="text-rose-600">Remove</button>
            </div>)}
          </div>}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Link Catalog Item *</label>
              <input
                list="requirement-catalog-items"
                value={catalogItemInput}
                onChange={(e) => {
                  const value = e.target.value
                  setCatalogItemInput(value)
                  const found = items.find((it) => `${it.name} (${it.item_code})` === value)
                  if (found) handleItemSelect(found.id)
                  else setForm((f) => f.item_id
                    ? { ...f, item_id: '', item_name: '', category: 'Stationery & Classroom', item_type: 'Consumable', unit_of_measurement: 'Nos' }
                    : f)
                }}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
                placeholder="Search catalog or type a custom item"
              />
              <datalist id="requirement-catalog-items">
                {items.map((it) => (
                  <option key={it.id} value={`${it.name} (${it.item_code})`} />
                ))}
              </datalist>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Item / Service Name *</label>
              <input
                required={lineDrafts.length === 0}
                value={form.item_name}
                onChange={(e) => setForm({ ...form, item_name: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
                placeholder="e.g., Whiteboard Markers"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Category *</label>
              <select
                disabled={Boolean(form.item_id)}
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
              >
                {['Stationery & Classroom', 'Lab Equipment', 'IT Hardware', 'AV Equipment', 'Sports & Co-Curricular', 'Furniture', 'AMC & Facility Services', 'Software & Subscriptions'].map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Item Type *</label>
              <select
                disabled={Boolean(form.item_id)}
                value={form.item_type}
                onChange={(e) => setForm({ ...form, item_type: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
              >
                <option value="Consumable">Consumable</option>
                <option value="Returnable">Returnable</option>
                <option value="Capital Asset">Capital Asset</option>
                <option value="Service">Service</option>
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Quantity *</label>
              <input
                type="number"
                min={['Nos', 'No', 'Pcs', 'Pc', 'Pieces', 'Number of Items'].includes(form.unit_of_measurement) ? '1' : '0.01'}
                required
                value={form.quantity}
                step={['Nos', 'No', 'Pcs', 'Pc', 'Pieces', 'Number of Items'].includes(form.unit_of_measurement) ? '1' : 'any'}
                onChange={(e) => setForm({ ...form, quantity: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Unit of Measurement *</label>
              <input
                readOnly={Boolean(form.item_id)}
                required
                value={form.unit_of_measurement}
                onChange={(e) => setForm({ ...form, unit_of_measurement: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Required By Date *</label>
              <input
                type="date"
                required
                value={form.required_by_date}
                onChange={(e) => setForm({ ...form, required_by_date: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Priority</label>
              <select
                value={form.priority}
                onChange={(e) => setForm({ ...form, priority: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
              >
                <option value="Low">Low</option>
                <option value="Normal">Normal</option>
                <option value="High">High</option>
                <option value="Urgent">Urgent</option>
                <option value="Emergency">Emergency</option>
              </select>
            </div>
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Purpose & Justification (Optional)</label>
            <input
              value={form.purpose}
              onChange={(e) => setForm({ ...form, purpose: e.target.value })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2"
              placeholder="e.g., Grade 11 Chemistry Practical Term 2"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Specification / Description (Optional)</label>
            <textarea
              rows={2}
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2"
            />
          </div>
          <div className="flex items-center justify-between rounded-xl border border-dashed border-slate-300 p-3 bg-slate-50">
            <label className="inline-flex items-center gap-2 cursor-pointer text-brand-700 font-semibold">
              <Upload className="h-4 w-4" /> Attach Supporting Document
              <input type="file" onChange={handleFileUpload} className="hidden" />
            </label>
            <span className="text-[11px] text-slate-500">{form.attachments.length} attachment(s)</span>
          </div>
          <label className="flex items-center gap-2 text-slate-700">
            <input
              type="checkbox"
              checked={form.submit_immediately}
              onChange={(e) => setForm({ ...form, submit_immediately: e.target.checked })}
            />
            Submit immediately for HOD approval (uncheck to save as Draft)
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => {
              if (!form.item_name.trim() || Number(form.quantity) <= 0) return
              setLineDrafts((old) => [...old, { item_id: form.item_id || null, item_name: form.item_name, category: form.category, item_type: form.item_type, description: form.description, quantity: Number(form.quantity), unit_of_measurement: form.unit_of_measurement }])
              setForm((old) => ({ ...old, item_id: '', item_name: '', description: '', quantity: 1, unit_of_measurement: 'Nos' }))
              setCatalogItemInput('')
            }} className="mr-auto rounded-xl border border-brand-200 px-4 py-2 font-semibold text-brand-700">Add another item</button>
            <button type="button" onClick={() => setCreateOpen(false)} className="rounded-xl border border-slate-200 px-4 py-2 font-semibold">Cancel</button>
            <button type="submit" className="rounded-xl bg-brand-600 text-white px-5 py-2 font-semibold hover:bg-brand-700">Save Requirement</button>
          </div>
        </form>
      </Modal>

      {/* HOD Review Modal */}
      <Modal open={!!reviewModal} onClose={() => setReviewModal(null)} title={`Review Requirement ${reviewModal?.id}`} subtitle={`${reviewModal?.item_name} — ${reviewModal?.quantity} ${reviewModal?.unit_of_measurement}`}>
        <form onSubmit={handleReviewSubmit} className="space-y-4 text-xs">
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Decision</label>
            <select
              value={reviewForm.decision}
              onChange={(e) => setReviewForm({ ...reviewForm, decision: e.target.value })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2"
            >
              <option value="Approve">Approve (Route to Store Stock Check)</option>
              <option value="Return">Return for Modification</option>
              <option value="Reject">Reject</option>
              <option value="Cancel">Cancel</option>
            </select>
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Reason / Comments *</label>
            <textarea
              required={reviewForm.decision !== 'Approve'}
              rows={3}
              value={reviewForm.reason}
              onChange={(e) => setReviewForm({ ...reviewForm, reason: e.target.value })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setReviewModal(null)} className="rounded-xl border border-slate-200 px-4 py-2 font-semibold">Close</button>
            <button type="submit" className="rounded-xl bg-emerald-600 text-white px-5 py-2 font-semibold hover:bg-emerald-700">Confirm Decision</button>
          </div>
        </form>
      </Modal>

      <Modal open={!!receiptIssue} onClose={() => setReceiptIssue(null)} title="Confirm items received">
        <form onSubmit={submitReceipt} className="space-y-3 text-xs">
          <p>Issued: {receiptIssue?.quantity} {receiptIssue?.unit_of_measurement || ''}</p>
          <label className="block font-semibold">Quantity physically received
            <input type="number" min="0" step="any" required value={receiptForm.received_qty} onChange={(e) => setReceiptForm({ ...receiptForm, received_qty: e.target.value })} className="mt-1 w-full rounded-xl border px-3 py-2" />
          </label>
          <label className="block font-semibold">Condition
            <select value={receiptForm.condition} onChange={(e) => setReceiptForm({ ...receiptForm, condition: e.target.value })} className="mt-1 w-full rounded-xl border px-3 py-2"><option>Good</option><option>Damaged</option></select>
          </label>
          <label className="block font-semibold">Discrepancy type (if anything differs)
            <select value={receiptForm.discrepancy_type} onChange={(e) => setReceiptForm({ ...receiptForm, discrepancy_type: e.target.value })} className="mt-1 w-full rounded-xl border px-3 py-2"><option value="">No discrepancy</option><option>Shortage</option><option>Damaged</option><option>Wrong item</option><option>Not received</option></select>
          </label>
          <label className="block font-semibold">Details
            <textarea value={receiptForm.remarks} onChange={(e) => setReceiptForm({ ...receiptForm, remarks: e.target.value })} className="mt-1 w-full rounded-xl border px-3 py-2" rows={3} />
          </label>
          <div className="flex justify-end gap-2"><button type="button" onClick={() => setReceiptIssue(null)} className="rounded-xl border px-4 py-2">Cancel</button><button className="rounded-xl bg-brand-600 px-4 py-2 font-semibold text-white">Submit receipt</button></div>
        </form>
      </Modal>

      {/* Store Stock Check Modal */}
      <Modal open={!!stockModal} onClose={() => setStockModal(null)} title={`Store Stock Check — ${stockModal?.id}`} subtitle={stockPreview?.recommended_scenario || 'Checking inventory...'}>
        {stockPreview && (
          <form onSubmit={executeStockCheck} className="space-y-4 text-xs">
            <div className="rounded-xl bg-amber-50 border border-amber-200 p-3">
              <p className="font-bold text-amber-900">{stockPreview.recommended_scenario}</p>
              <p className="text-amber-800 mt-1">
                Requested: <strong>{stockPreview.outstanding_qty}</strong> | Total Available Across Stores: <strong>{stockPreview.total_available}</strong>
              </p>
              {stockPreview.store_breakdown?.length > 0 && (
                <div className="mt-2 grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {stockPreview.store_breakdown.map((sb) => (
                    <div key={sb.store_id} className="rounded-lg bg-white border border-amber-200 px-2.5 py-1.5 flex justify-between">
                      <span>{sb.store_name}</span>
                      <strong>{sb.available} avail</strong>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Store Location</label>
                <select
                  value={stockForm.store_id}
                  onChange={(e) => setStockForm({ ...stockForm, store_id: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2"
                >
                  {stores.map((s) => (
                    <option key={s.id} value={s.id}>{s.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Fulfilment Action</label>
                <select
                  value={stockForm.action}
                  onChange={(e) => setStockForm({ ...stockForm, action: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2"
                >
                  <option value="issue">Issue Available Stock / Route Shortfall to PR</option>
                  <option value="reserve">Reserve Stock for Later Pickup</option>
                  <option value="propose_substitute">Propose Substitute Item</option>
                </select>
              </div>
            </div>

            {stockForm.action === 'propose_substitute' ? (
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Select Substitute Item</label>
                <select
                  required
                  value={stockForm.substitute_item_id}
                  onChange={(e) => setStockForm({ ...stockForm, substitute_item_id: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2"
                >
                  <option value="">-- Choose Item --</option>
                  {items.filter((i) => i.available_qty > 0).map((i) => (
                    <option key={i.id} value={i.id}>{i.name} ({i.available_qty} avail)</option>
                  ))}
                </select>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Issue / Reserve Qty (blank = auto max available)</label>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={stockForm.issue_qty}
                    onChange={(e) => setStockForm({ ...stockForm, issue_qty: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2"
                    placeholder="Auto calculate"
                  />
                </div>
                <div className="flex items-center pt-5">
                  <label className="flex items-center gap-2 font-medium text-slate-700">
                    <input
                      type="checkbox"
                      checked={stockForm.is_returnable}
                      onChange={(e) => setStockForm({ ...stockForm, is_returnable: e.target.checked })}
                    />
                    Track as Returnable Issue
                  </label>
                </div>
              </div>
            )}

            <div>
              <label className="block font-semibold text-slate-700 mb-1">Store Remarks</label>
              <input
                value={stockForm.remarks}
                onChange={(e) => setStockForm({ ...stockForm, remarks: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
                placeholder="e.g., Issued from Central Store; balance routed to PR"
              />
            </div>

            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setStockModal(null)} className="rounded-xl border border-slate-200 px-4 py-2 font-semibold">Cancel</button>
              <button type="submit" className="rounded-xl bg-amber-600 text-white px-5 py-2 font-semibold hover:bg-amber-700">Execute Stock Check</button>
            </div>
          </form>
        )}
      </Modal>

      {/* Requirement Detail & Timeline Modal */}
      <Modal open={!!detailReq} onClose={() => setDetailReq(null)} title={`Requirement ${detailReq?.id}`} subtitle={`${detailReq?.item_name} — ${detailReq?.department_name}`}>
        {detailReq && (
          <div className="space-y-4 text-xs">
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 rounded-xl bg-slate-50 border border-slate-200 p-3">
              <div><span className="text-slate-400">Status</span><div className="mt-1"><StatusBadge status={detailReq.status} /></div></div>
              <div><span className="text-slate-400">Requested / Issued / Shortfall</span><p className="font-bold mt-1">{detailReq.quantity} / {detailReq.issued_qty || 0} / {detailReq.outstanding_qty}</p></div>
              <div><span className="text-slate-400">Est. Cost</span><p className="font-bold mt-1">{formatCurrency(detailReq.estimated_total_cost)}</p></div>
              <div><span className="text-slate-400">Issue Refs</span><p className="font-medium mt-1">{(detailReq.issue_ids || []).join(', ') || 'None'}</p></div>
              <div><span className="text-slate-400">Linked PRs</span><p className="font-medium mt-1">{(detailReq.pr_ids || []).join(', ') || 'None'}</p></div>
              <div><span className="text-slate-400">Purpose</span><p className="font-medium mt-1">{detailReq.purpose}</p></div>
            </div>
            <div>
              <h4 className="font-bold text-slate-800 mb-2">Approval & Fulfilment Timeline</h4>
              <WorkflowTimeline timeline={detailReq.timeline} />
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}
