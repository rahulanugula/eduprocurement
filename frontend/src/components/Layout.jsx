import React, { useEffect, useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import {
  Activity,
  Award,
  BarChart3,
  Bell,
  Boxes,
  Building2,
  CalendarRange,
  CheckCheck,
  CheckSquare,
  ClipboardCheck,
  ClipboardList,
  FileCheck2,
  FileText,
  Landmark,
  LayoutDashboard,
  LogOut,
  Menu,
  PackageCheck,
  RotateCcw,
  Scale,
  Settings,
  ShieldAlert,
  ShoppingCart,
  Users,
  Wallet,
  X,
} from 'lucide-react'
import api from '../api/client'
import { useAuth } from '../context/AuthContext'

const NAV_ITEMS = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, mod: 'dashboard' },
  { to: '/requirements', label: 'Requirements', icon: ClipboardList, mod: 'requirements' },
  { to: '/requisitions', label: 'Purchase Requisitions', icon: FileText, mod: 'requisitions' },
  { to: '/budgets', label: 'Budget Management', icon: Landmark, mod: 'budgets' },
  { to: '/sourcing', label: 'RFQ & Quotations', icon: Scale, mod: 'sourcing' },
  { to: '/vendors', label: 'Vendors', icon: Building2, mod: 'vendors' },
  { to: '/purchase-orders', label: 'Purchase Orders', icon: ShoppingCart, mod: 'purchase_orders' },
  { to: '/receiving', label: 'Goods Receipt / GRN', icon: PackageCheck, mod: 'receiving' },
  { to: '/inventory', label: 'Inventory & Stores', icon: Boxes, mod: 'inventory', altMod: 'inventory_view' },
  { to: '/invoices', label: 'Invoices & Payments', icon: Wallet, mod: 'invoices', altMod: 'payments' },
  { to: '/assets', label: 'Fixed Assets', icon: Award, mod: 'assets', altMod: 'assets_view' },
  { to: '/planning', label: 'Annual Planning', icon: CalendarRange, mod: 'annual_planning' },
  { to: '/contracts', label: 'Contracts & AMC', icon: FileCheck2, mod: 'contracts' },
  { to: '/approvals', label: 'Approvals Queue', icon: CheckSquare, mod: 'approvals' },
  { to: '/reports', label: 'Reports & MIS', icon: BarChart3, mod: 'reports' },
  { to: '/governance', label: 'Governance & Audit', icon: ShieldAlert, mod: 'audit' },
  { to: '/users', label: 'User Management', icon: Users, mod: 'users' },
  { to: '/settings', label: 'System Settings', icon: Settings, mod: 'settings' },
]

const REQUESTER_NAV_ITEMS = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/requirements', label: 'My Requirements', icon: ClipboardList },
  { to: '/inventory', label: 'Item Catalogue', icon: Boxes },
  { to: '/requirements?receipt=pending', label: 'Acknowledge Receipt', icon: ClipboardCheck },
  { to: '/inventory?tab=issues&custody=returnable', label: 'My Returnable Items', icon: RotateCcw },
]

export default function Layout() {
  const { user, logout, hasModule } = useAuth()
  const navigate = useNavigate()
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [notifOpen, setNotifOpen] = useState(false)
  const [notifications, setNotifications] = useState([])

  const fetchNotifs = () => {
    api
      .get('/notifications')
      .then((res) => setNotifications(res.data || []))
      .catch(() => {})
  }

  useEffect(() => {
    fetchNotifs()
    const timer = setInterval(fetchNotifs, 25000)
    return () => clearInterval(timer)
  }, [])

  const unreadCount = notifications.filter((n) => !n.is_read).length

  const markRead = async (n) => {
    try {
      await api.put(`/notifications/${n.id}/read`)
      fetchNotifs()
      setNotifOpen(false)
      if (n.action_url) navigate(n.action_url)
    } catch {}
  }

  const markAllRead = async () => {
    try {
      await api.put('/notifications/read-all')
      fetchNotifs()
    } catch {}
  }

  const PHASE1_OPERATIONAL_MODS = new Set(['dashboard', 'requirements', 'inventory', 'inventory_view'])

  const userRoles = user?.roles || (user?.role ? [user.role] : [])
  const isPureRequester = userRoles.length > 0 && userRoles.every((r) => r === 'Requester')
  const isPhase1ScopedStaff =
    userRoles.length > 0 &&
    !isPureRequester &&
    userRoles.every((r) => r === 'Requester' || r === 'Department Head (HOD)' || r === 'Store Manager')
  const visibleNav = isPureRequester
    ? REQUESTER_NAV_ITEMS
    : NAV_ITEMS.filter((item) => {
        const permitted = hasModule(item.mod) || (item.altMod && hasModule(item.altMod))
        if (!permitted) return false
        if (isPhase1ScopedStaff) {
          return PHASE1_OPERATIONAL_MODS.has(item.mod) || (item.altMod && PHASE1_OPERATIONAL_MODS.has(item.altMod))
        }
        return true
      })

  return (
    <div className="min-h-screen flex bg-slate-50">
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-slate-900/50 lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-40 w-64 bg-slate-900 text-slate-100 flex flex-col transition-transform duration-200 lg:static lg:translate-x-0 ${
          sidebarOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-800">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-xl bg-brand-600 flex items-center justify-center font-bold text-white shadow-md">
              EP
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight text-white">EduProcure</h1>
              <p className="text-[11px] text-slate-400">Prakriti School</p>
            </div>
          </div>
          <button
            type="button"
            aria-label="Close navigation menu"
            onClick={() => setSidebarOpen(false)}
            className="lg:hidden text-slate-400 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <nav aria-label="Main navigation" className="flex-1 overflow-y-auto px-3 py-4 space-y-1">
          {visibleNav.map((item) => {
            const Icon = item.icon
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === '/' || item.to === '/requirements' || item.to === '/inventory'}
                onClick={() => setSidebarOpen(false)}
                className={({ isActive }) =>
                  `flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-medium transition ${
                    isActive
                      ? 'bg-brand-600 text-white shadow-sm'
                      : 'text-slate-300 hover:bg-slate-800 hover:text-white'
                  }`
                }
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span className="truncate">{item.label}</span>
              </NavLink>
            )
          })}
        </nav>

        <div className="border-t border-slate-800 p-4">
          <div className="rounded-xl bg-slate-800/80 p-3">
            <p className="text-xs font-semibold text-white truncate">{user?.full_name}</p>
            <p className="text-[11px] text-brand-300 truncate">{user?.role}</p>
            <p className="text-[11px] text-slate-400 truncate mt-0.5">{user?.department_name || 'Campus Wide'}</p>
            <button
              type="button"
              onClick={() => {
                logout()
                navigate('/login')
              }}
              className="mt-3 w-full flex items-center justify-center gap-2 rounded-lg bg-slate-700 hover:bg-rose-600 text-xs font-medium text-white py-1.5 transition"
            >
              <LogOut className="h-3.5 w-3.5" />
              Sign Out
            </button>
          </div>
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-20 h-16 bg-white border-b border-slate-200 px-4 sm:px-6 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <button
              type="button"
              aria-label="Open navigation menu"
              onClick={() => setSidebarOpen(true)}
              className="lg:hidden rounded-lg p-2 text-slate-600 hover:bg-slate-100"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="hidden sm:flex items-center gap-2 text-xs text-slate-500">
              {isPureRequester ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-brand-50 border border-brand-200 px-2.5 py-0.5 text-brand-800 font-medium">
                  School Resource Requests — Phase 1
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 border border-amber-200 px-2.5 py-0.5 text-amber-800 font-medium">
                  <Activity className="h-3 w-3" />
                  Phase 1: Internal Stock Fulfilment (No PR)
                </span>
              )}
              {user?.is_demo && (
                <span className="inline-flex items-center rounded-full bg-slate-100 border border-slate-200 px-2.5 py-0.5 text-slate-600 font-medium">
                  Demo Environment
                </span>
              )}
            </div>
          </div>

          <div className="flex items-center gap-3 relative">
            <button
              type="button"
              aria-label={`Notifications, ${unreadCount} unread`}
              aria-expanded={notifOpen}
              onClick={() => setNotifOpen(!notifOpen)}
              className="relative rounded-xl border border-slate-200 bg-white p-2 text-slate-600 hover:bg-slate-50 transition"
            >
              <Bell className="h-5 w-5" />
              {unreadCount > 0 && (
                <span className="absolute -top-1 -right-1 h-5 min-w-5 px-1 rounded-full bg-rose-600 text-[10px] font-bold text-white flex items-center justify-center">
                  {unreadCount}
                </span>
              )}
            </button>

            {notifOpen && (
              <div className="absolute right-0 top-12 w-80 sm:w-96 rounded-2xl border border-slate-200 bg-white shadow-2xl z-50 overflow-hidden">
                <div className="flex items-center justify-between px-4 py-3 bg-slate-50 border-b border-slate-200">
                  <span className="text-sm font-semibold text-slate-800">Notifications ({unreadCount} unread)</span>
                  <button
                    type="button"
                    onClick={markAllRead}
                    className="text-xs text-brand-600 hover:underline flex items-center gap-1"
                  >
                    <CheckCheck className="h-3.5 w-3.5" /> Mark all read
                  </button>
                </div>
                <div className="max-h-80 overflow-y-auto divide-y divide-slate-100">
                  {notifications.length === 0 ? (
                    <p className="p-4 text-xs text-slate-500 text-center">No notifications</p>
                  ) : (
                    notifications.slice(0, 12).map((n) => (
                      <button
                        type="button"
                        key={n.id}
                        onClick={() => markRead(n)}
                        className={`w-full text-left px-4 py-3 hover:bg-slate-50 transition ${
                          n.is_read ? 'opacity-70' : 'bg-brand-50/30'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold text-slate-900">{n.title}</span>
                          <span
                            className={`text-[10px] px-1.5 py-0.5 rounded font-medium ${
                              n.severity === 'urgent'
                                ? 'bg-rose-100 text-rose-700'
                                : n.severity === 'warning'
                                ? 'bg-amber-100 text-amber-800'
                                : 'bg-blue-100 text-blue-700'
                            }`}
                          >
                            {n.category}
                          </span>
                        </div>
                        <p className="text-xs text-slate-600 mt-1 leading-snug">{n.message}</p>
                        {n.current_label && (
                          <div className="mt-1.5 flex items-center gap-2">
                            <span
                              className={`inline-flex rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                n.current_actionable
                                  ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                                  : 'bg-slate-100 text-slate-600 border border-slate-200'
                              }`}
                            >
                              {n.current_label}
                            </span>
                            {!n.current_actionable && (
                              <span className="text-[10px] text-slate-400">Historical event</span>
                            )}
                          </div>
                        )}
                      </button>
                    ))
                  )}
                </div>
              </div>
            )}

            <div className="hidden md:block text-right">
              <p className="text-xs font-semibold text-slate-800">{user?.full_name}</p>
              <p className="text-[11px] text-slate-500">{user?.role}</p>
            </div>
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6 max-w-[1600px] w-full mx-auto">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
