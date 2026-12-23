import React from 'react'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../api/client', () => ({
  default: {
    get: vi.fn((url) => {
      if (url === '/notifications') return Promise.resolve({ data: [] })
      if (url === '/inventory/items') {
        return Promise.resolve({
          data: [
            {
              id: 'ITM-00001',
              item_code: 'ITM-00001',
              name: 'Whiteboard Markers',
              category: 'Stationery & Classroom',
              item_type: 'Consumable',
              unit_of_measurement: 'Nos',
              availability: 'Available',
            },
          ],
        })
      }
      if (url === '/inventory/issues') return Promise.resolve({ data: [] })
      if (url === '/reports/dashboard') {
        return Promise.resolve({
          data: {
            kpis: {
              total_requirements: 2,
              pending_approvals: 1,
              action_required: 0,
              ready_for_collection: 0,
              awaiting_receipt: 1,
              completed_requirements: 0,
              returnable_custody: 0,
            },
            charts: {},
            action_items: [],
            recent_requirements: [],
          },
        })
      }
      return Promise.resolve({ data: [] })
    }),
    put: vi.fn(() => Promise.resolve({ data: {} })),
    post: vi.fn(() => Promise.resolve({ data: {} })),
  },
  extractError: (err) => err?.message || 'Error',
  formatCurrency: (val) => `₹${val}`,
}))

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    user: {
      id: 'USR-REQ',
      full_name: 'Ananya Sharma',
      role: 'Requester',
      roles: ['Requester'],
      department_name: 'Science & Laboratories',
      allowed_modules: ['dashboard', 'requirements', 'inventory_view', 'notifications'],
    },
    hasRole: (...roles) => roles.includes('Requester'),
    hasModule: (m) => ['dashboard', 'requirements', 'inventory_view', 'notifications'].includes(m),
    logout: vi.fn(),
  }),
}))

vi.mock('../components/ToastProvider', () => ({
  useToast: () => ({ addToast: vi.fn() }),
}))

import Layout from '../components/Layout'
import DashboardPage from '../pages/DashboardPage'
import InventoryPage from '../pages/InventoryPage'

describe('WP4 requester workspace UX', () => {
  it('shows teacher-friendly navigation labels for pure Requester', async () => {
    render(
      <MemoryRouter>
        <Layout />
      </MemoryRouter>
    )
    expect(screen.getByText('My Requirements')).toBeInTheDocument()
    expect(screen.getByText('Item Catalogue')).toBeInTheDocument()
    expect(screen.getByText('Acknowledge Receipt')).toBeInTheDocument()
    expect(screen.getByText('My Returnable Items')).toBeInTheDocument()
    expect(screen.queryByText('Purchase Requisitions')).not.toBeInTheDocument()
    expect(screen.queryByText('Reports & MIS')).not.toBeInTheDocument()
  })

  it('renders requester dashboard cards without procurement charts', async () => {
    render(
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>
    )
    expect(await screen.findByText('Welcome, Ananya Sharma')).toBeInTheDocument()
    expect(screen.getByText('Acknowledge Receipt')).toBeInTheDocument()
    expect(screen.queryByText('Total Expenditure')).not.toBeInTheDocument()
    expect(screen.queryByText('Pending PRs')).not.toBeInTheDocument()
  })

  it('renders Item Catalogue without low-stock filter or valuation UI for Requester', async () => {
    render(
      <MemoryRouter>
        <InventoryPage />
      </MemoryRouter>
    )
    expect(await screen.findByText('Item Catalogue')).toBeInTheDocument()
    expect(await screen.findByText('Whiteboard Markers')).toBeInTheDocument()
    expect(screen.queryByText('Low-Stock Alerts Only')).not.toBeInTheDocument()
    expect(screen.queryByText('Valuation')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /\+ Add to Requirement/i })).toBeInTheDocument()
  })
})
