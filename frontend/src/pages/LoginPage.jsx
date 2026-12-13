import React, { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Lock, Mail, ShieldCheck, Sparkles } from 'lucide-react'
import api, { extractError } from '../api/client'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../components/ToastProvider'

export default function LoginPage() {
  const { login, user } = useAuth()
  const { addToast } = useToast()
  const navigate = useNavigate()
  const [email, setEmail] = useState('admin@prakriti.edu.in')
  const [password, setPassword] = useState('Demo@123')
  const [submitting, setSubmitting] = useState(false)
  const [demoAccounts, setDemoAccounts] = useState([])

  useEffect(() => {
    if (user) navigate('/', { replace: true })
  }, [user, navigate])

  useEffect(() => {
    api
      .get('/auth/demo-accounts')
      .then((res) => setDemoAccounts(res.data || []))
      .catch(() => {})
  }, [])

  const handleSubmit = async (e) => {
    e.preventDefault()
    setSubmitting(true)
    try {
      await login(email, password)
      addToast('Signed in to EduProcure', 'success')
      navigate('/')
    } catch (err) {
      addToast(extractError(err), 'error')
    } finally {
      setSubmitting(false)
    }
  }

  const quickLogin = async (demoEmail) => {
    setEmail(demoEmail)
    setPassword('Demo@123')
    setSubmitting(true)
    try {
      await login(demoEmail, 'Demo@123')
      addToast(`Signed in as ${demoEmail}`, 'success')
      navigate('/')
    } catch (err) {
      addToast(extractError(err), 'error')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-900 via-brand-950 to-slate-900 flex items-center justify-center p-4">
      <div className="w-full max-w-5xl grid grid-cols-1 lg:grid-cols-12 rounded-3xl overflow-hidden shadow-2xl border border-slate-800 bg-white">
        {/* Left Branding & Sign-in */}
        <div className="lg:col-span-6 p-8 sm:p-10 flex flex-col justify-center">
          <div className="flex items-center gap-3 mb-6">
            <div className="h-11 w-11 rounded-2xl bg-brand-600 text-white font-bold text-lg flex items-center justify-center shadow-lg">
              EP
            </div>
            <div>
              <h1 className="text-2xl font-bold text-slate-900">EduProcure</h1>
              <p className="text-xs text-slate-500">Prakriti School Procurement, Stores & Inventory ERP</p>
            </div>
          </div>

          <h2 className="text-lg font-semibold text-slate-800 mb-1">Sign in to your role workspace</h2>
          <p className="text-xs text-slate-500 mb-6">
            Role-based access with Segregation of Duties, Stock-First Fulfilment & 3-Way Invoice Matching.
          </p>

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Email Address</label>
              <div className="relative">
                <Mail className="h-4 w-4 text-slate-400 absolute left-3 top-3" />
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 pl-9 pr-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
                  placeholder="name@prakriti.edu.in"
                />
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Password</label>
              <div className="relative">
                <Lock className="h-4 w-4 text-slate-400 absolute left-3 top-3" />
                <input
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 pl-9 pr-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand-500"
                />
              </div>
            </div>
            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-xl bg-brand-600 hover:bg-brand-700 text-white font-semibold py-2.5 text-sm shadow-md transition disabled:opacity-60"
            >
              {submitting ? 'Signing in...' : 'Sign In'}
            </button>
          </form>

          <div className="mt-6 rounded-xl bg-slate-50 border border-slate-200 p-3 flex items-start gap-2.5 text-xs text-slate-600">
            <ShieldCheck className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
            <span>
              <strong>Governance Note:</strong> Every approval enforces Segregation of Duties (makers cannot approve their own transactions).
            </span>
          </div>
        </div>

        {/* Right Demo Role Switcher */}
        <div className="lg:col-span-6 bg-slate-50 border-t lg:border-t-0 lg:border-l border-slate-200 p-6 sm:p-8 flex flex-col">
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-brand-600" />
              <h3 className="text-sm font-bold text-slate-800">Demo Accounts (All 11 RBAC Roles)</h3>
            </div>
            <span className="text-[11px] font-medium px-2 py-0.5 rounded-full bg-amber-100 text-amber-800">
              Password: Demo@123
            </span>
          </div>
          <p className="text-xs text-slate-500 mb-4">
            Click any role below to sign in and test its dedicated dashboard, permissions, and approval queues (clearly marked as Demo Data).
          </p>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 overflow-y-auto max-h-[380px] pr-1">
            {demoAccounts.map((acc) => (
              <button
                key={acc.email}
                type="button"
                onClick={() => quickLogin(acc.email)}
                className="text-left rounded-xl border border-slate-200 bg-white hover:border-brand-400 hover:bg-brand-50/40 p-2.5 transition group"
              >
                <p className="text-xs font-bold text-slate-900 group-hover:text-brand-700 truncate">{acc.role}</p>
                <p className="text-[11px] text-slate-600 truncate">{acc.full_name}</p>
                <p className="text-[10px] text-slate-400 truncate mt-0.5">{acc.email}</p>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
