import React, { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  AlertTriangle,
  ArrowRight,
  Boxes,
  CheckCircle2,
  Clock,
  FileCheck2,
  FileText,
  IndianRupee,
  Package,
  Scale,
  ShoppingCart,
} from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import api, { formatCurrency } from '../api/client'
import { useAuth } from '../context/AuthContext'
import StatusBadge from '../components/StatusBadge'

const COLORS = ['#1d49f5', '#059669', '#d97706', '#7c3aed', '#dc2626', '#0891b2']

export default function DashboardPage() {
  const { user, hasRole } = useAuth()
  const navigate = useNavigate()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')

  const loadDashboard = async () => {
    setLoading(true)
    setLoadError('')
    try {
      const res = await api.get('/reports/dashboard')
      setData(res.data)
    } catch (err) {
      setLoadError(err?.response?.data?.detail || 'Dashboard data could not be loaded.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadDashboard()
  }, [])

  if (loading) {
    return (
      <div className="space-y-4 animate-pulse">
        <div className="h-8 w-64 bg-slate-200 rounded-lg" />
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          {[...Array(6)].map((_, i) => (
            <div key={i} className="h-24 bg-slate-200 rounded-2xl" />
          ))}
        </div>
      </div>
    )
  }

  if (!data) {
    return (
      <div role="alert" className="rounded-2xl border border-rose-200 bg-white p-6 text-sm text-slate-700">
        <p>{loadError || 'Dashboard data could not be loaded.'}</p>
        <button type="button" onClick={loadDashboard} className="mt-3 rounded-lg bg-brand-600 px-3 py-2 text-xs font-semibold text-white">
          Try again
        </button>
      </div>
    )
  }

  const { kpis, charts, action_items, recent_requirements } = data
  const userRoles = user?.roles || (user?.role ? [user.role] : [])
  const isPureRequester = userRoles.length > 0 && userRoles.every((r) => r === 'Requester')

  if (isPureRequester) {
    const personalCards = [
      { label: 'My Requirements', value: kpis.total_requirements, route: '/requirements', hint: 'All requests you raised' },
      { label: 'Awaiting Approval', value: kpis.pending_approvals, route: '/requirements?review=pending', hint: 'Submitted for department review' },
      { label: 'Action Required', value: kpis.action_required ?? ((kpis.returned_for_modification || 0) + (kpis.receipt_discrepancies || 0)), route: '/requirements?status=Returned%20for%20Modification', hint: 'Returned or open discrepancies' },
      { label: 'Ready for Collection', value: kpis.ready_for_collection, route: '/requirements?collection=ready', hint: 'Reserved for pickup' },
      { label: 'Acknowledge Receipt', value: kpis.awaiting_receipt, route: '/requirements?receipt=pending', hint: 'Handed-over items awaiting confirmation' },
      { label: 'Completed', value: kpis.completed_requirements ?? 0, route: '/requirements?status=Fulfilled', hint: 'Fulfilled & reconciled' },
      { label: 'My Returnable Items', value: kpis.returnable_custody, route: '/inventory?tab=issues&custody=returnable', hint: 'Items on temporary loan' },
    ]
    return (
      <div className="space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h2 className="text-2xl font-bold text-slate-900">Welcome, {user?.full_name}</h2>
            <p className="mt-1 text-sm text-slate-500">
              {user?.department_name || 'School Staff'} — Track your requests, collections, and receipts.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => navigate('/inventory')}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              Browse Item Catalogue
            </button>
            <button
              type="button"
              onClick={() => navigate('/requirements?create=1')}
              className="rounded-xl bg-brand-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-brand-700"
            >
              + Raise Requirement
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {personalCards.map((card) => (
            <button
              type="button"
              key={card.label}
              onClick={() => navigate(card.route)}
              className="rounded-2xl border border-slate-200 bg-white p-5 text-left hover:border-brand-300 hover:shadow-sm transition"
            >
              <p className="text-2xl font-bold text-slate-900">{card.value ?? 0}</p>
              <p className="mt-1 text-sm font-semibold text-slate-800">{card.label}</p>
              <p className="mt-0.5 text-xs text-slate-500">{card.hint}</p>
            </button>
          ))}
        </div>

        {action_items?.length > 0 && (
          <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
            <h3 className="text-sm font-semibold text-amber-900">Action Required ({action_items.length})</h3>
            <div className="mt-3 space-y-2">
              {action_items.map((item) => (
                <button
                  type="button"
                  key={`${item.id}-${item.type}`}
                  onClick={() => navigate(item.route)}
                  className="flex w-full items-center justify-between rounded-xl bg-white border border-amber-100 p-3 text-left text-xs hover:border-brand-300"
                >
                  <div>
                    <span className="font-semibold text-brand-700">{item.type}</span>
                    <span className="mx-2 text-slate-300">|</span>
                    <span className="text-slate-800">{item.title}</span>
                  </div>
                  <ArrowRight className="h-4 w-4 text-slate-400 shrink-0" />
                </button>
              ))}
            </div>
          </section>
        )}

        <section className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3">
            <h3 className="text-sm font-semibold text-slate-900">My Recent Requirements</h3>
            <button type="button" onClick={() => navigate('/requirements')} className="text-xs font-semibold text-brand-700 hover:underline">
              View all
            </button>
          </div>
          {!recent_requirements?.length ? (
            <p className="p-6 text-xs text-slate-500 text-center">You have not raised any requirements yet.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-600">
                  <tr>
                    <th className="px-4 py-3 font-semibold">Requirement No.</th>
                    <th className="px-4 py-3 font-semibold">Items / Purpose</th>
                    <th className="px-4 py-3 font-semibold">Required Date</th>
                    <th className="px-4 py-3 font-semibold">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {recent_requirements.map((req) => (
                    <tr key={req.id} className="hover:bg-slate-50 cursor-pointer" onClick={() => navigate('/requirements')}>
                      <td className="px-4 py-3 font-semibold text-brand-700 whitespace-nowrap">{req.id}</td>
                      <td className="px-4 py-3">
                        <p className="font-medium text-slate-900">{req.item_name}{req.lines?.length > 1 ? ` (+${req.lines.length - 1} more)` : ''}</p>
                        {req.purpose && <p className="text-[11px] text-slate-500">{req.purpose}</p>}
                      </td>
                      <td className="px-4 py-3 text-slate-600">{req.required_by_date || '—'}</td>
                      <td className="px-4 py-3"><StatusBadge status={req.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    )
  }

  const kpiCards = [
    { label: 'Total Requirements', value: kpis.total_requirements, icon: FileText, color: 'text-brand-600 bg-brand-50', to: '/requirements' },
    { label: 'Pending Approvals', value: kpis.pending_approvals, icon: Clock, color: 'text-amber-600 bg-amber-50', to: '/approvals' },
    { label: 'Approved Requirements', value: kpis.approved_requirements, icon: CheckCircle2, color: 'text-emerald-600 bg-emerald-50', to: '/requirements' },
    { label: 'Pending PRs', value: kpis.pending_prs, icon: FileText, color: 'text-violet-600 bg-violet-50', to: '/requisitions' },
    { label: 'Active RFQs', value: kpis.active_rfqs, icon: Scale, color: 'text-indigo-600 bg-indigo-50', to: '/sourcing' },
    { label: 'Pending Purchase Orders', value: kpis.pending_pos, icon: ShoppingCart, color: 'text-sky-600 bg-sky-50', to: '/purchase-orders' },
    { label: 'Goods Awaiting Receipt', value: kpis.goods_awaiting_receipt, icon: Package, color: 'text-blue-600 bg-blue-50', to: '/receiving' },
    { label: 'Low-Stock Alerts', value: kpis.low_stock_alerts, icon: Boxes, color: 'text-rose-600 bg-rose-50', to: '/inventory' },
    { label: 'Total Expenditure', value: formatCurrency(kpis.total_procurement_expenditure), icon: IndianRupee, color: 'text-emerald-700 bg-emerald-50', to: '/purchase-orders' },
    { label: 'Budget Utilization', value: `${kpis.budget_utilization_pct}%`, icon: IndianRupee, color: 'text-brand-700 bg-brand-50', to: '/budgets' },
    { label: 'Pending Vendor Invoices', value: kpis.pending_vendor_invoices, icon: AlertTriangle, color: 'text-rose-600 bg-rose-50', to: '/invoices' },
    { label: 'Contracts Expiring Soon', value: kpis.contracts_expiring_soon, icon: FileCheck2, color: 'text-amber-700 bg-amber-50', to: '/contracts' },
  ]

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-2xl font-bold text-slate-900">Welcome, {user?.full_name}</h2>
          <p className="text-sm text-slate-500">
            {user?.role} Workspace — Scoped operational overview
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {!hasRole('Store Manager') && (
            <button
              type="button"
              onClick={() => navigate('/requirements?create=1')}
              className="rounded-xl bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold px-4 py-2.5 shadow-sm transition"
            >
              + Raise Requirement
            </button>
          )}
          <button
            type="button"
            onClick={() => navigate('/reports')}
            className="rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-semibold px-4 py-2.5 transition"
          >
            MIS & Exports
          </button>
        </div>
      </div>

      {action_items && action_items.length > 0 && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-sm font-bold text-amber-900 flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-amber-600" />
              Actions Required ({action_items.length})
            </h3>
            <button type="button" onClick={() => navigate('/requirements')} className="text-xs font-semibold text-amber-900 hover:underline flex items-center gap-1">
              Open Queue <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
            {action_items.slice(0, 6).map((item) => (
              <button
                type="button"
                key={item.id + item.type}
                onClick={() => navigate(item.route)}
                className="text-left rounded-xl bg-white border border-amber-200/80 hover:border-brand-400 p-3 transition shadow-xs"
              >
                <div className="flex items-center justify-between text-[11px] font-semibold text-brand-700">
                  <span>{item.type}</span>
                  <span>{item.id}</span>
                </div>
                <p className="text-xs font-medium text-slate-800 mt-1 truncate">{item.title}</p>
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6 gap-4">
        {kpiCards.map((c) => {
          const Icon = c.icon
          return (
            <button
              type="button"
              key={c.label}
              onClick={() => navigate(c.to)}
              className="text-left rounded-2xl border border-slate-200 bg-white p-4 hover:border-brand-300 hover:shadow-md transition"
            >
              <div className={`h-9 w-9 rounded-xl flex items-center justify-center ${c.color}`}>
                <Icon className="h-4 w-4" />
              </div>
              <p className="mt-3 text-xl font-bold text-slate-900 truncate">{c.value}</p>
              <p className="text-xs text-slate-500 mt-0.5">{c.label}</p>
            </button>
          )
        })}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {charts.monthly_expenditure?.length > 0 && (
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <h3 className="text-sm font-bold text-slate-900 mb-4">Monthly Procurement Expenditure (PO Value)</h3>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={charts.monthly_expenditure}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip formatter={(v) => formatCurrency(v)} />
                  <Line type="monotone" dataKey="spend" name="PO Expenditure" stroke="#1d49f5" strokeWidth={2.5} dot={{ r: 4 }} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {charts.department_spending?.length > 0 && (
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <h3 className="text-sm font-bold text-slate-900 mb-4">Department-Wise Approved Budget vs Committed & Actual</h3>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={charts.department_spending}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="department" tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip formatter={(v) => formatCurrency(v)} />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Bar dataKey="approved" name="Approved Budget" fill="#94a3b8" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="committed_and_actual" name="Committed + Actual" fill="#1d49f5" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {charts.inventory_availability?.length > 0 && (
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <h3 className="text-sm font-bold text-slate-900 mb-4">Inventory Availability vs Reorder Thresholds</h3>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={charts.inventory_availability}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="name" tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Bar dataKey="available" name="Available Qty" fill="#059669" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="reorder_level" name="Reorder Level" fill="#d97706" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {charts.category_procurement?.length > 0 && (
          <div className="rounded-2xl border border-slate-200 bg-white p-5">
            <h3 className="text-sm font-bold text-slate-900 mb-4">Category-Wise Procurement Value</h3>
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={charts.category_procurement}
                    dataKey="value"
                    nameKey="category"
                    cx="50%"
                    cy="50%"
                    outerRadius={82}
                    label={({ name, percent }) => `${name.slice(0, 14)} ${(percent * 100).toFixed(0)}%`}
                  >
                    {charts.category_procurement.map((_, idx) => (
                      <Cell key={idx} fill={COLORS[idx % COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip formatter={(v) => formatCurrency(v)} />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
