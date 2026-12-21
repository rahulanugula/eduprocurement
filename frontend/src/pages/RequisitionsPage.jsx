import React, { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, Eye, Plus, ShieldAlert } from 'lucide-react'
import api, { extractError, formatCurrency } from '../api/client'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../components/ToastProvider'
import Modal from '../components/Modal'
import StatusBadge from '../components/StatusBadge'
import WorkflowTimeline from '../components/WorkflowTimeline'

export default function RequisitionsPage() {
  const { hasRole } = useAuth()
  const { addToast } = useToast()
  const [prs, setPrs] = useState([])
  const [eligibleReqs, setEligibleReqs] = useState([])
  const [budgets, setBudgets] = useState([])
  const [depts, setDepts] = useState([])
  const [createOpen, setCreateOpen] = useState(false)
  const [reviewModal, setReviewModal] = useState(null)
  const [detailPr, setDetailPr] = useState(null)

  const [selectedReqIds, setSelectedReqIds] = useState([])
  const [form, setForm] = useState({
    department_id: 'DEP-SCI', budget_id: '', procurement_category: 'Lab Equipment',
    justification: '', required_delivery_date: new Date(Date.now() + 14 * 86400000).toISOString().slice(0, 10),
    is_emergency: false, is_single_source: false, single_source_justification: '', is_planned: false,
    items: [],
  })
  const [reviewForm, setReviewForm] = useState({ decision: 'Approve', reason: '', override_splitting_warning: false })

  const canCreate = hasRole('Procurement Officer', 'Department Head (HOD)', 'Store Manager', 'Principal', 'Management/Admin', 'System Administrator')
  const canApprove = hasRole('Finance Officer', 'Principal', 'Management/Admin', 'System Administrator')

  const loadAll = async () => {
    try {
      const [pRes, rRes, bRes, dRes] = await Promise.all([
        api.get('/requisitions'),
        api.get('/requirements?for_procurement_only=true'),
        api.get('/budgets'),
        api.get('/admin/departments'),
      ])
      setPrs(pRes.data || [])
      setEligibleReqs((rRes.data || []).filter((r) => (r.outstanding_qty - (r.pr_linked_qty || 0)) > 0))
      setBudgets(bRes.data || [])
      setDepts(dRes.data || [])
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  useEffect(() => {
    loadAll()
  }, [])

  const toggleReqSelection = (req) => {
    const exists = selectedReqIds.includes(req.id)
    const nextIds = exists ? selectedReqIds.filter((id) => id !== req.id) : [...selectedReqIds, req.id]
    setSelectedReqIds(nextIds)

    const nextItems = nextIds.map((rid) => {
      const r = eligibleReqs.find((x) => x.id === rid)
      const rem = Math.max(0, Number(r.outstanding_qty) - Number(r.pr_linked_qty || 0))
      return {
        requirement_id: r.id,
        item_id: r.item_id || '',
        item_name: r.item_name,
        category: r.category,
        item_type: r.item_type,
        description: r.description,
        pr_type: 'From Requirement',
        quantity: rem,
        unit_of_measurement: r.unit_of_measurement,
        estimated_unit_price: r.estimated_unit_cost || 500,
      }
    })
    const first = eligibleReqs.find((x) => x.id === nextIds[0])
    setForm((f) => ({
      ...f,
      department_id: first?.department_id || f.department_id,
      procurement_category: first?.category || f.procurement_category,
      budget_id: budgets.find((b) => b.department_id === (first?.department_id || f.department_id))?.id || budgets[0]?.id || '',
      items: nextItems,
    }))
  }

  const handleCreate = async (e) => {
    e.preventDefault()
    try {
      const dept = depts.find((d) => d.id === form.department_id)
      const lineTypes = [...new Set(form.items.map((line) => line.pr_type || 'From Requirement'))]
      await api.post('/requisitions', {
        ...form,
        pr_type: lineTypes.length === 1 ? lineTypes[0] : 'Mixed',
        department_name: dept?.name || 'General Administration',
        items: form.items.map((ln) => ({
          ...ln,
          pr_type: ln.pr_type || 'From Requirement',
          quantity: Number(ln.quantity),
          estimated_unit_price: Number(ln.estimated_unit_price),
        })),
      })
      addToast('Purchase Requisition created & routed', 'success')
      setCreateOpen(false)
      setSelectedReqIds([])
      loadAll()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const handleReview = async (e) => {
    e.preventDefault()
    try {
      const res = await api.put(`/requisitions/${reviewModal.id}/review`, reviewForm)
      addToast(`PR ${res.data.id} → ${res.data.status}`, 'success')
      setReviewModal(null)
      loadAll()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Purchase Requisitions (PR) & Routing</h2>
          <p className="text-xs text-slate-500">
            Consolidate multiple stock-checked requirements into one PR. Auto-computes procurement route, anti-splitting checks & budget availability.
          </p>
        </div>
        {canCreate && (
          <button
            onClick={() => {
              setForm((f) => ({ ...f, budget_id: budgets[0]?.id || '', items: [] }))
              setCreateOpen(true)
            }}
            className="rounded-xl bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold px-4 py-2.5 inline-flex items-center gap-1.5"
          >
            <Plus className="h-4 w-4" /> Create PR ({eligibleReqs.length} Requirements Ready)
          </button>
        )}
      </div>

      <div className="rounded-2xl border border-slate-200 bg-white overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold">
            <tr>
              <th className="px-4 py-3">PR Number & Refs</th>
              <th className="px-4 py-3">Department & Budget Head</th>
              <th className="px-4 py-3">Procurement Route</th>
              <th className="px-4 py-3 text-right">Est. Value</th>
              <th className="px-4 py-3">Budget Status</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {prs.map((p) => (
              <tr key={p.id} className="hover:bg-slate-50">
                <td className="px-4 py-3">
                  <span className="font-semibold text-brand-700">{p.id}</span>
                  <div className="text-[11px] text-slate-500">Req: {(p.requirement_ids || []).join(', ') || p.pr_type}</div>
                  {p.splitting_warning && (
                    <span className="inline-flex items-center gap-1 mt-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-rose-50 text-rose-700 border border-rose-200">
                      <ShieldAlert className="h-3 w-3" /> Splitting Alert
                    </span>
                  )}
                </td>
                <td className="px-4 py-3">
                  <p className="font-medium text-slate-900">{p.department_name}</p>
                  <p className="text-[11px] text-slate-500">{p.budget_head_name}</p>
                </td>
                <td className="px-4 py-3">
                  <span className="font-medium text-slate-800">{p.procurement_route}</span>
                  <div className="text-[11px] text-slate-500">Min Quotes: {p.required_quotes} • Approver: {p.required_approver_role}</div>
                </td>
                <td className="px-4 py-3 text-right font-bold">{formatCurrency(p.total_estimated_value)}</td>
                <td className="px-4 py-3"><StatusBadge status={p.budget_status} /></td>
                <td className="px-4 py-3"><StatusBadge status={p.status} /></td>
                <td className="px-4 py-3 text-right">
                  <div className="flex justify-end gap-1.5">
                    <button onClick={() => setDetailPr(p)} className="rounded-lg border p-1.5 hover:bg-slate-100"><Eye className="h-3.5 w-3.5" /></button>
                    {canApprove && p.status === 'Submitted' && (
                      <button
                        onClick={() => { setReviewModal(p); setReviewForm({ decision: 'Approve', reason: 'Budget verified and approved', override_splitting_warning: false }) }}
                        className="rounded-lg bg-emerald-600 text-white px-2.5 py-1 text-[11px] font-semibold hover:bg-emerald-700"
                      >
                        Approve / Reserve
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Create PR Modal */}
      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Create Purchase Requisition" maxWidth="max-w-3xl" subtitle="Select approved requirements after stock check — only unissued shortfall quantities can be requisitioned.">
        <form onSubmit={handleCreate} className="space-y-4 text-xs">
          <div>
            <label className="block font-semibold text-slate-700 mb-1.5">1. Select Stock-Checked Requirements (N:1 Consolidation Supported)</label>
            {eligibleReqs.length === 0 ? (
              <p className="rounded-xl bg-slate-50 border p-3 text-slate-500">No requirements with outstanding shortfall awaiting PR. You may add a Stock Replenishment line below.</p>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-40 overflow-y-auto">
                {eligibleReqs.map((r) => (
                  <label key={r.id} className={`flex items-start gap-2 rounded-xl border p-2.5 cursor-pointer ${selectedReqIds.includes(r.id) ? 'border-brand-500 bg-brand-50/40' : 'border-slate-200'}`}>
                    <input type="checkbox" checked={selectedReqIds.includes(r.id)} onChange={() => toggleReqSelection(r)} className="mt-0.5" />
                    <div>
                      <p className="font-bold text-slate-900">{r.id} — {r.item_name}</p>
                      <p className="text-[11px] text-slate-600">Outstanding Shortfall: <strong>{r.outstanding_qty - (r.pr_linked_qty || 0)} {r.unit_of_measurement}</strong> (Issued: {r.issued_qty})</p>
                    </div>
                  </label>
                ))}
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div><label className="block font-semibold mb-1">Budget Head *</label>
              <select required value={form.budget_id} onChange={(e) => setForm({ ...form, budget_id: e.target.value })} className="w-full rounded-xl border px-3 py-2">
                {budgets.map((b) => <option key={b.id} value={b.id}>{b.budget_head_name} (Avail: {formatCurrency(b.available_budget)})</option>)}
              </select>
            </div>
            <div><label className="block font-semibold mb-1">Required Delivery Date *</label>
              <input type="date" required value={form.required_delivery_date} onChange={(e) => setForm({ ...form, required_delivery_date: e.target.value })} className="w-full rounded-xl border px-3 py-2" />
            </div>
          </div>

          {/* Line items */}
          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="font-semibold text-slate-700">2. PR Line Items</label>
              <button
                type="button"
                onClick={() => setForm((f) => ({ ...f, items: [...f.items, { requirement_id: '', item_id: '', item_name: '', category: f.procurement_category, item_type: 'Consumable', description: '', pr_type: 'Stock Replenishment', quantity: 1, unit_of_measurement: 'Nos', estimated_unit_price: 500 }] }))}
                className="text-brand-600 font-semibold hover:underline"
              >
                + Add Replenishment Line
              </button>
            </div>
            <div className="space-y-2">
              {form.items.map((ln, idx) => (
                <div key={idx} className="grid grid-cols-1 sm:grid-cols-12 gap-2 items-center bg-slate-50 p-2 rounded-xl border">
                  <input required placeholder="Item name" value={ln.item_name} onChange={(e) => { const arr = [...form.items]; arr[idx].item_name = e.target.value; setForm({ ...form, items: arr }) }} className="sm:col-span-4 rounded-lg border px-2 py-1.5 bg-white" />
                  <select aria-label={`PR Type for ${ln.item_name || `line ${idx + 1}`}`} value={ln.pr_type || 'From Requirement'} onChange={(e) => { const arr = [...form.items]; arr[idx].pr_type = e.target.value; setForm({ ...form, items: arr }) }} className="sm:col-span-3 rounded-lg border px-2 py-1.5 bg-white">
                    <option value="From Requirement">From Requirement</option>
                    <option value="Stock Replenishment">Stock Replenishment</option>
                    <option value="Annual Plan Consolidation">Annual Plan Consolidation</option>
                  </select>
                  <input type="number" min="0.01" step="0.01" required placeholder="Qty" value={ln.quantity} onChange={(e) => { const arr = [...form.items]; arr[idx].quantity = e.target.value; setForm({ ...form, items: arr }) }} className="sm:col-span-2 rounded-lg border px-2 py-1.5 bg-white" />
                  <input type="number" min="0" step="0.01" required placeholder="Est Price" value={ln.estimated_unit_price} onChange={(e) => { const arr = [...form.items]; arr[idx].estimated_unit_price = e.target.value; setForm({ ...form, items: arr }) }} className="sm:col-span-2 rounded-lg border px-2 py-1.5 bg-white" />
                  <span className="sm:col-span-1 text-right font-semibold">{formatCurrency(ln.quantity * ln.estimated_unit_price)}</span>
                </div>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="flex items-center gap-2"><input type="checkbox" checked={form.is_emergency} onChange={(e) => setForm({ ...form, is_emergency: e.target.checked })} /> Emergency Procurement (Expedited)</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={form.is_single_source} onChange={(e) => setForm({ ...form, is_single_source: e.target.checked })} /> Single-Source Exception</label>
          </div>

          <div><label className="block font-semibold mb-1">Procurement Justification *</label><input required value={form.justification} onChange={(e) => setForm({ ...form, justification: e.target.value })} className="w-full rounded-xl border px-3 py-2" /></div>

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setCreateOpen(false)} className="rounded-xl border px-4 py-2">Cancel</button>
            <button type="submit" disabled={form.items.length === 0} className="rounded-xl bg-brand-600 text-white px-5 py-2 font-semibold disabled:opacity-50">Submit PR</button>
          </div>
        </form>
      </Modal>

      {/* Approve PR Modal */}
      <Modal open={!!reviewModal} onClose={() => setReviewModal(null)} title={`Review PR ${reviewModal?.id}`} subtitle={`Estimated Value: ${formatCurrency(reviewModal?.total_estimated_value)} | Route: ${reviewModal?.procurement_route}`}>
        {reviewModal && (
          <form onSubmit={handleReview} className="space-y-4 text-xs">
            {reviewModal.splitting_warning && (
              <div className="rounded-xl bg-rose-50 border border-rose-200 p-3 text-rose-800">
                <p className="font-bold flex items-center gap-1"><AlertTriangle className="h-4 w-4" /> {reviewModal.splitting_warning.message}</p>
                <label className="flex items-center gap-2 mt-2 font-semibold">
                  <input type="checkbox" checked={reviewForm.override_splitting_warning} onChange={(e) => setReviewForm({ ...reviewForm, override_splitting_warning: e.target.checked })} />
                  Explicitly override purchase-splitting alert with justification
                </label>
              </div>
            )}
            <div><label className="block font-semibold mb-1">Decision</label>
              <select value={reviewForm.decision} onChange={(e) => setReviewForm({ ...reviewForm, decision: e.target.value })} className="w-full rounded-xl border px-3 py-2">
                <option value="Approve">Approve & Reserve Budget</option>
                <option value="Return">Return for Modification</option>
                <option value="Reject">Reject</option>
              </select>
            </div>
            <div><label className="block font-semibold mb-1">Remarks *</label><textarea required rows={3} value={reviewForm.reason} onChange={(e) => setReviewForm({ ...reviewForm, reason: e.target.value })} className="w-full rounded-xl border px-3 py-2" /></div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setReviewModal(null)} className="rounded-xl border px-4 py-2">Close</button>
              <button type="submit" className="rounded-xl bg-emerald-600 text-white px-5 py-2 font-semibold">Submit Decision</button>
            </div>
          </form>
        )}
      </Modal>

      <Modal open={!!detailPr} onClose={() => setDetailPr(null)} title={`PR Details — ${detailPr?.id}`}>
        {detailPr && (
          <div className="space-y-4 text-xs">
            <div className="rounded-xl bg-slate-50 border p-3 space-y-1">
              <p><strong>Justification:</strong> {detailPr.justification}</p>
              <p><strong>Route:</strong> {detailPr.procurement_route} (Min Quotes: {detailPr.required_quotes})</p>
              <p><strong>Total:</strong> {formatCurrency(detailPr.total_estimated_value)}</p>
            </div>
            <WorkflowTimeline timeline={detailPr.timeline} />
          </div>
        )}
      </Modal>
    </div>
  )
}
