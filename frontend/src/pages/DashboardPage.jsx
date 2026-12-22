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

const COLORS = ['#1d49f5', '#059669', '#d97706', '#7c3aed', '#dc2626', '#0891b2']

export default function DashboardPage() {
  const { user, hasRole } = useAuth()
  const navigate = useNavigate()
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api
      .get('/reports/dashboard')
      .then((res) => setData(res.data))
      .finally(() => setLoading(false))
  }, [])

  if (loading || !data) {
    return (
      <div className="space-y-4 animate-pulse">
        <div className="h-8 w-64 bg-slate-200 rounded-lg" />
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          {[...Array(8)].map((_, i) => (
            <div key={i} className="h-24 bg-slate-200 rounded-2xl" />
          ))}
        </div>
      </div>
    )
  }

  const { kpis, charts, action_items } = data

  if (hasRole('Requester')) {
    const personalCards = [
      ['My requirements', kpis.total_requirements, '/requirements'],
      ['Awaiting review', kpis.pending_approvals, '/requirements?status=Submitted'],
      ['Returned for correction', kpis.returned_for_modification, '/requirements?status=Returned%20for%20Modification'],
      ['Ready for collection', kpis.ready_for_collection, '/requirements?status=Stock%20Reserved'],
      ['Receipts to acknowledge', kpis.awaiting_receipt, '/requirements?receipt=pending'],
      ['Receipt discrepancies', kpis.receipt_discrepancies, '/requirements?receipt=disputed'],
    ]
    return (
      <div className="space-y-6">
        <div>
          <h2 className="text-2xl font-bold text-slate-900">Welcome, {user?.full_name}</h2>
          <p className="mt-1 text-sm text-slate-500">Your requests and items that need your attention.</p>
          <button onClick={() => navigate('/requirements')} className="mt-4 rounded-xl bg-brand-600 px-4 py-2.5 text-xs font-semibold text-white">+ Raise a requirement</button>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {personalCards.map(([label, value, route]) => (
            <button key={label} onClick={() => navigate(route)} className="rounded-2xl border border-slate-200 bg-white p-5 text-left hover:border-brand-300">
              <p className="text-2xl font-bold text-slate-900">{value ?? 0}</p>
              <p className="mt-1 text-sm text-slate-600">{label}</p>
            </button>
          ))}
        </div>
        {action_items?.length > 0 && (
          <section className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
            <h3 className="font-semibold text-amber-900">Action required</h3>
            <div className="mt-3 space-y-2">
              {action_items.map((item) => <button key={item.id + item.type} onClick={() => navigate(item.route)} className="block w-full rounded-xl bg-white p-3 text-left text-sm">{item.id}: {item.title}</button>)}
            </div>
          </section>
        )}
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
          <h2 className="text-2xl font-bold text-slate-900">
            Welcome, {user?.full_name}
          </h2>
          <p className="text-sm text-slate-500">
            {user?.role} Cockpit — Real-time Procurement, Stores, Budget & Governance Telemetry
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {!hasRole('Store Manager') && (
            <button
              onClick={() => navigate('/requirements')}
              className="rounded-xl bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold px-4 py-2.5 shadow-sm transition"
            >
              + Raise Requirement
            </button>
          )}
          <button
            onClick={() => navigate('/reports')}
            className="rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-semibold px-4 py-2.5 transition"
          >
            MIS & Exports
          </button>
        </div>
      </div>

      {/* Role Action Queue */}
      {action_items && action_items.length > 0 && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-sm font-bold text-amber-900 flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-amber-600" />
              Decisions & Actions Required for {user?.role} ({action_items.length})
            </h3>
            <button onClick={() => navigate('/approvals')} className="text-xs font-semibold text-amber-900 hover:underline flex items-center gap-1">
              Open Queue <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
            {action_items.slice(0, 6).map((item) => (
              <button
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

      {/* 12 Dynamic KPI Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6 gap-4">
        {kpiCards.map((c) => {
          const Icon = c.icon
          return (
            <button
              key={c.label}
              onClick={() => navigate(c.to)}
              className="text-left rounded-2xl border border-slate-200 bg-white p-4 hover:border-brand-300 hover:shadow-md transition"
            >
              <div className="flex items-center justify-between">
                <div className={`h-9 w-9 rounded-xl flex items-center justify-center ${c.color}`}>
                  <Icon className="h-4 w-4" />
                </div>
              </div>
              <p className="mt-3 text-xl font-bold text-slate-900 truncate">{c.value}</p>
              <p className="text-xs text-slate-500 mt-0.5">{c.label}</p>
            </button>
          )
        })}
      </div>

      {/* 6 Dynamic Database Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* 1. Monthly Procurement Expenditure */}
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

        {/* 2. Department-wise Spending vs Budget */}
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

        {/* 3. Category-wise Procurement */}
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

        {/* 4. Vendor Performance */}
        <div className="rounded-2xl border border-slate-200 bg-white p-5">
          <h3 className="text-sm font-bold text-slate-900 mb-4">Vendor Performance (On-Time Delivery % & Quality %)</h3>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={charts.vendor_performance}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="vendor" tick={{ fontSize: 10 }} />
                <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend wrapperStyle={{ fontSize: 11 }} />
                <Bar dataKey="otd" name="On-Time Delivery %" fill="#059669" radius={[4, 4, 0, 0]} />
                <Bar dataKey="quality" name="Quality Acceptance %" fill="#1d49f5" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* 5. Inventory Availability */}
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

        {/* 6. Planned vs Unplanned Purchases */}
        <div className="rounded-2xl border border-slate-200 bg-white p-5">
          <h3 className="text-sm font-bold text-slate-900 mb-4">Planned (APP) vs Unplanned Procurement</h3>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={charts.planned_vs_unplanned}
                  dataKey="value"
                  nameKey="name"
                  cx="50%"
                  cy="50%"
                  innerRadius={48}
                  outerRadius={82}
                  label={({ name, value }) => `${name}: ${formatCurrency(value)}`}
                >
                  <Cell fill="#059669" />
                  <Cell fill="#d97706" />
                </Pie>
                <Tooltip formatter={(v) => formatCurrency(v)} />
                <Legend wrapperStyle={{ fontSize: 11 }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>
    </div>
  )
}
