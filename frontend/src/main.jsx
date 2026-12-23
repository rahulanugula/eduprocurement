import React from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AuthProvider, useAuth } from './context/AuthContext'
import { ToastProvider } from './components/ToastProvider'
import Layout from './components/Layout'
import LoginPage from './pages/LoginPage'
import DashboardPage from './pages/DashboardPage'
import RequirementsPage from './pages/RequirementsPage'
import RequisitionsPage from './pages/RequisitionsPage'
import BudgetsPage from './pages/BudgetsPage'
import InventoryPage from './pages/InventoryPage'
import ModulePage, { ApprovalsPage, ReportsPage } from './pages/ModulePage'
import './index.css'

function RoleGuard({ modules, disallowPureRequester = false, children }) {
  const { user, hasModule } = useAuth()
  if (!user) return <Navigate to="/login" replace />
  const userRoles = user.roles || [user.role]
  const isPureRequester = userRoles.length > 0 && userRoles.every((r) => r === 'Requester')
  if (disallowPureRequester && isPureRequester) {
    return <Navigate to="/" replace />
  }
  if (modules && modules.length > 0 && !modules.some((m) => hasModule(m))) {
    return <Navigate to="/" replace />
  }
  return children
}

function SessionRoutes() {
  const { user, loading } = useAuth()

  if (loading) {
    return <div className="min-h-screen grid place-items-center text-sm text-slate-500">Loading EduProcure...</div>
  }

  return (
    <Routes>
      <Route path="/login" element={user ? <Navigate to="/" replace /> : <LoginPage />} />
      <Route element={user ? <Layout /> : <Navigate to="/login" replace />}>
        <Route index element={<DashboardPage />} />
        <Route path="requirements" element={<RequirementsPage />} />
        <Route path="inventory" element={<InventoryPage />} />
        <Route
          path="requisitions"
          element={<RoleGuard modules={['requisitions']} disallowPureRequester><RequisitionsPage /></RoleGuard>}
        />
        <Route
          path="budgets"
          element={<RoleGuard modules={['budgets']} disallowPureRequester><BudgetsPage /></RoleGuard>}
        />
        <Route
          path="sourcing"
          element={<RoleGuard modules={['sourcing']} disallowPureRequester><ModulePage moduleKey="sourcing" /></RoleGuard>}
        />
        <Route
          path="vendors"
          element={<RoleGuard modules={['vendors']} disallowPureRequester><ModulePage moduleKey="vendors" /></RoleGuard>}
        />
        <Route
          path="purchase-orders"
          element={<RoleGuard modules={['purchase_orders']} disallowPureRequester><ModulePage moduleKey="purchase-orders" /></RoleGuard>}
        />
        <Route
          path="receiving"
          element={<RoleGuard modules={['receiving']} disallowPureRequester><ModulePage moduleKey="receiving" /></RoleGuard>}
        />
        <Route
          path="invoices"
          element={<RoleGuard modules={['invoices', 'payments']} disallowPureRequester><ModulePage moduleKey="invoices" /></RoleGuard>}
        />
        <Route
          path="assets"
          element={<RoleGuard modules={['assets', 'assets_view']} disallowPureRequester><ModulePage moduleKey="assets" /></RoleGuard>}
        />
        <Route
          path="planning"
          element={<RoleGuard modules={['annual_planning']} disallowPureRequester><ModulePage moduleKey="planning" /></RoleGuard>}
        />
        <Route
          path="contracts"
          element={<RoleGuard modules={['contracts']} disallowPureRequester><ModulePage moduleKey="contracts" /></RoleGuard>}
        />
        <Route
          path="approvals"
          element={<RoleGuard modules={['approvals']} disallowPureRequester><ApprovalsPage /></RoleGuard>}
        />
        <Route
          path="reports"
          element={<RoleGuard modules={['reports']} disallowPureRequester><ReportsPage /></RoleGuard>}
        />
        <Route
          path="governance"
          element={<RoleGuard modules={['audit']} disallowPureRequester><ModulePage moduleKey="governance" /></RoleGuard>}
        />
        <Route
          path="users"
          element={<RoleGuard modules={['users']} disallowPureRequester><ModulePage moduleKey="users" /></RoleGuard>}
        />
        <Route
          path="settings"
          element={<RoleGuard modules={['settings']} disallowPureRequester><ModulePage moduleKey="settings" /></RoleGuard>}
        />
      </Route>
      <Route path="*" element={<Navigate to={user ? '/' : '/login'} replace />} />
    </Routes>
  )
}

function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <ToastProvider>
          <SessionRoutes />
        </ToastProvider>
      </AuthProvider>
    </BrowserRouter>
  )
}

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
