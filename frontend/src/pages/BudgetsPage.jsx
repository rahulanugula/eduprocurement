import React, { useEffect, useState } from 'react'
import { ArrowRightLeft, Landmark, Plus } from 'lucide-react'
import api, { extractError, formatCurrency } from '../api/client'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../components/ToastProvider'
import Modal from '../components/Modal'

export default function BudgetsPage() {
  const { hasRole } = useAuth()
  const { addToast } = useToast()
  const [budgets, setBudgets] = useState([])
  const [txns, setTxns] = useState([])
  const [depts, setDepts] = useState([])
  const [createOpen, setCreateOpen] = useState(false)
  const [transferOpen, setTransferOpen] = useState(false)
  const [form, setForm] = useState({
    fiscal_year: 'FY 2026-27', department_id: 'DEP-SCI', department_name: 'Science & Laboratories',
    category: 'Lab Equipment', budget_head_name: '', approved_budget: 100000,
  })
  const [trfForm, setTrfForm] = useState({ from_budget_id: '', to_budget_id: '', amount: 10000, reason: '' })

  const canManage = hasRole('Finance Officer', 'Principal', 'Management/Admin', 'System Administrator')

  const loadAll = async () => {
    try {
      const [bRes, tRes, dRes] = await Promise.all([
        api.get('/budgets'),
        api.get('/budgets/transactions'),
        api.get('/admin/departments'),
      ])
      setBudgets(bRes.data || [])
      setTxns(tRes.data || [])
      setDepts(dRes.data || [])
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  useEffect(() => {
    loadAll()
  }, [])

  const handleCreate = async (e) => {
    e.preventDefault()
    try {
      const dept = depts.find((d) => d.id === form.department_id)
      await api.post('/budgets', {
        ...form,
        department_name: dept ? dept.name : form.department_name,
        approved_budget: Number(form.approved_budget),
      })
      addToast('Budget head allocated', 'success')
      setCreateOpen(false)
      loadAll()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const handleTransfer = async (e) => {
    e.preventDefault()
    try {
      await api.post('/budgets/transfer', { ...trfForm, amount: Number(trfForm.amount) })
      addToast('Budget transfer completed', 'success')
      setTransferOpen(false)
      loadAll()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const totals = budgets.reduce(
    (acc, b) => ({
      approved: acc.approved + b.approved_budget,
      reserved: acc.reserved + b.reserved_budget,
      committed: acc.committed + b.committed_expenditure,
      actual: acc.actual + b.actual_expenditure,
      available: acc.available + b.available_budget,
    }),
    { approved: 0, reserved: 0, committed: 0, actual: 0, available: 0 }
  )

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Budget Management & Controls</h2>
          <p className="text-xs text-slate-500">
            Strictly distinguishes Approved Budget ≠ Reserved (PR) ≠ Committed (PO) ≠ Actual Expenditure (Paid) ≠ Available Budget.
          </p>
        </div>
        {canManage && (
          <div className="flex gap-2">
            <button onClick={() => setTransferOpen(true)} className="rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold px-3.5 py-2 inline-flex items-center gap-1.5">
              <ArrowRightLeft className="h-4 w-4" /> Budget Transfer
            </button>
            <button onClick={() => setCreateOpen(true)} className="rounded-xl bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold px-4 py-2 inline-flex items-center gap-1.5">
              <Plus className="h-4 w-4" /> Allocate Budget
            </button>
          </div>
        )}
      </div>

      {/* Summary Bar */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
        {[
          ['Approved Budget', totals.approved, 'text-slate-900'],
          ['Reserved (PR)', totals.reserved, 'text-indigo-700'],
          ['Committed (PO)', totals.committed, 'text-amber-700'],
          ['Actual Spend (Paid)', totals.actual, 'text-emerald-700'],
          ['Available Budget', totals.available, 'text-brand-700'],
        ].map(([lbl, val, cls]) => (
          <div key={lbl} className="rounded-2xl border border-slate-200 bg-white p-4">
            <p className="text-[11px] text-slate-500">{lbl}</p>
            <p className={`text-lg font-bold mt-1 ${cls}`}>{formatCurrency(val)}</p>
          </div>
        ))}
      </div>

      <div className="rounded-2xl border border-slate-200 bg-white overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600">
            <tr>
              <th className="px-4 py-3">Budget Head</th>
              <th className="px-4 py-3">Department & Category</th>
              <th className="px-4 py-3 text-right">Approved</th>
              <th className="px-4 py-3 text-right">Reserved</th>
              <th className="px-4 py-3 text-right">Committed</th>
              <th className="px-4 py-3 text-right">Actual</th>
              <th className="px-4 py-3 text-right">Available</th>
              <th className="px-4 py-3 text-right">Util %</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {budgets.map((b) => (
              <tr key={b.id} className="hover:bg-slate-50">
                <td className="px-4 py-3">
                  <span className="font-semibold text-brand-700">{b.budget_code}</span>
                  <p className="font-semibold text-slate-900">{b.budget_head_name}</p>
                  <p className="text-[10px] text-slate-400">{b.fiscal_year}</p>
                </td>
                <td className="px-4 py-3">{b.department_name}<div className="text-[11px] text-slate-500">{b.category}</div></td>
                <td className="px-4 py-3 text-right font-semibold">{formatCurrency(b.approved_budget)}</td>
                <td className="px-4 py-3 text-right text-indigo-700">{formatCurrency(b.reserved_budget)}</td>
                <td className="px-4 py-3 text-right text-amber-700">{formatCurrency(b.committed_expenditure)}</td>
                <td className="px-4 py-3 text-right text-emerald-700">{formatCurrency(b.actual_expenditure)}</td>
                <td className="px-4 py-3 text-right font-bold text-slate-900">{formatCurrency(b.available_budget)}</td>
                <td className="px-4 py-3 text-right">
                  <div className="inline-flex items-center gap-2">
                    <div className="w-16 h-2 rounded-full bg-slate-100 overflow-hidden">
                      <div className={`h-full ${b.utilization_pct > 85 ? 'bg-rose-500' : 'bg-brand-600'}`} style={{ width: `${Math.min(100, b.utilization_pct)}%` }} />
                    </div>
                    <span className="font-semibold">{b.utilization_pct}%</span>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Budget Ledger */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
        <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 font-bold text-xs text-slate-800 flex items-center gap-2">
          <Landmark className="h-4 w-4 text-brand-600" /> Recent Budget Transactions Ledger
        </div>
        <div className="overflow-x-auto max-h-72">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-500">
              <tr>
                <th className="px-4 py-2">Timestamp</th>
                <th className="px-4 py-2">Budget Head</th>
                <th className="px-4 py-2">Type</th>
                <th className="px-4 py-2 text-right">Amount</th>
                <th className="px-4 py-2 text-right">Available After</th>
                <th className="px-4 py-2">Reference & Notes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {txns.map((t) => (
                <tr key={t.id}>
                  <td className="px-4 py-2 text-slate-500">{String(t.timestamp).slice(0, 19).replace('T', ' ')}</td>
                  <td className="px-4 py-2 font-medium">{t.budget_head_name}</td>
                  <td className="px-4 py-2 font-semibold">{t.txn_type}</td>
                  <td className="px-4 py-2 text-right font-semibold">{formatCurrency(t.amount)}</td>
                  <td className="px-4 py-2 text-right">{formatCurrency(t.available_after)}</td>
                  <td className="px-4 py-2 text-slate-600">{t.reference_id} — {t.notes}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Allocate Department / Category Budget">
        <form onSubmit={handleCreate} className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <div><label className="block font-semibold mb-1">Fiscal Year</label><input required value={form.fiscal_year} onChange={(e) => setForm({ ...form, fiscal_year: e.target.value })} className="w-full rounded-xl border px-3 py-2" /></div>
            <div><label className="block font-semibold mb-1">Department</label>
              <select value={form.department_id} onChange={(e) => setForm({ ...form, department_id: e.target.value })} className="w-full rounded-xl border px-3 py-2">
                {depts.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            </div>
            <div><label className="block font-semibold mb-1">Category *</label><input required value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} className="w-full rounded-xl border px-3 py-2" /></div>
            <div><label className="block font-semibold mb-1">Approved Amount (INR) *</label><input type="number" min="1" required value={form.approved_budget} onChange={(e) => setForm({ ...form, approved_budget: e.target.value })} className="w-full rounded-xl border px-3 py-2" /></div>
          </div>
          <div><label className="block font-semibold mb-1">Budget Head Name *</label><input required value={form.budget_head_name} onChange={(e) => setForm({ ...form, budget_head_name: e.target.value })} className="w-full rounded-xl border px-3 py-2" placeholder="e.g., Science Lab Capital Equipment" /></div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setCreateOpen(false)} className="rounded-xl border px-4 py-2">Cancel</button>
            <button type="submit" className="rounded-xl bg-brand-600 text-white px-5 py-2 font-semibold">Allocate</button>
          </div>
        </form>
      </Modal>

      <Modal open={transferOpen} onClose={() => setTransferOpen(false)} title="Inter-Head Budget Transfer">
        <form onSubmit={handleTransfer} className="space-y-3 text-xs">
          <div><label className="block font-semibold mb-1">From Budget Head *</label>
            <select required value={trfForm.from_budget_id} onChange={(e) => setTrfForm({ ...trfForm, from_budget_id: e.target.value })} className="w-full rounded-xl border px-3 py-2">
              <option value="">-- Select --</option>
              {budgets.map((b) => <option key={b.id} value={b.id}>{b.budget_head_name} (Avail: {formatCurrency(b.available_budget)})</option>)}
            </select>
          </div>
          <div><label className="block font-semibold mb-1">To Budget Head *</label>
            <select required value={trfForm.to_budget_id} onChange={(e) => setTrfForm({ ...trfForm, to_budget_id: e.target.value })} className="w-full rounded-xl border px-3 py-2">
              <option value="">-- Select --</option>
              {budgets.map((b) => <option key={b.id} value={b.id}>{b.budget_head_name}</option>)}
            </select>
          </div>
          <div><label className="block font-semibold mb-1">Transfer Amount (INR) *</label><input type="number" min="1" required value={trfForm.amount} onChange={(e) => setTrfForm({ ...trfForm, amount: e.target.value })} className="w-full rounded-xl border px-3 py-2" /></div>
          <div><label className="block font-semibold mb-1">Reason *</label><input required value={trfForm.reason} onChange={(e) => setTrfForm({ ...trfForm, reason: e.target.value })} className="w-full rounded-xl border px-3 py-2" /></div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setTransferOpen(false)} className="rounded-xl border px-4 py-2">Cancel</button>
            <button type="submit" className="rounded-xl bg-brand-600 text-white px-5 py-2 font-semibold">Transfer Budget</button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
