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
        <Route path="requisitions" element={<RequisitionsPage />} />
        <Route path="budgets" element={<BudgetsPage />} />
        <Route path="inventory" element={<InventoryPage />} />
        <Route path="sourcing" element={<ModulePage moduleKey="sourcing" />} />
        <Route path="vendors" element={<ModulePage moduleKey="vendors" />} />
        <Route path="purchase-orders" element={<ModulePage moduleKey="purchase-orders" />} />
        <Route path="receiving" element={<ModulePage moduleKey="receiving" />} />
        <Route path="invoices" element={<ModulePage moduleKey="invoices" />} />
        <Route path="assets" element={<ModulePage moduleKey="assets" />} />
        <Route path="planning" element={<ModulePage moduleKey="planning" />} />
        <Route path="contracts" element={<ModulePage moduleKey="contracts" />} />
        <Route path="approvals" element={<ApprovalsPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="governance" element={<ModulePage moduleKey="governance" />} />
        <Route path="users" element={<ModulePage moduleKey="users" />} />
        <Route path="settings" element={<ModulePage moduleKey="settings" />} />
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
