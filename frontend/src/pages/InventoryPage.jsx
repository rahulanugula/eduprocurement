import React, { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { AlertTriangle, ArrowLeftRight, ClipboardCheck, Eye, Plus, RotateCcw, Search, ShoppingBag, Trash2 } from 'lucide-react'
import api, { extractError, formatCurrency } from '../api/client'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../components/ToastProvider'
import Modal from '../components/Modal'
import StatusBadge from '../components/StatusBadge'

export const CATALOGUE_TRAY_STORAGE_KEY = 'eduprocure_catalogue_tray'

const COUNT_UOMS = new Set(['Nos', 'Ream', 'Box', 'Pack', 'Set', 'Pair', 'Roll', 'Job', 'Ml', 'Gm'])

export default function InventoryPage() {
  const { user, hasRole } = useAuth()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const { addToast } = useToast()
  const [tab, setTab] = useState(searchParams.get('tab') || 'items')
  const [items, setItems] = useState([])
  const [stores, setStores] = useState([])
  const [txns, setTxns] = useState([])
  const [issues, setIssues] = useState([])
  const [adjustments, setAdjustments] = useState([])
  const [search, setSearch] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [lowOnly, setLowOnly] = useState(false)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')

  const [tray, setTray] = useState(() => {
    try {
      const saved = sessionStorage.getItem(CATALOGUE_TRAY_STORAGE_KEY)
      return saved ? JSON.parse(saved) : []
    } catch {
      return []
    }
  })

  const [itemModal, setItemModal] = useState(false)
  const [viewItem, setViewItem] = useState(null)
  const [txnModal, setTxnModal] = useState(null) // 'in', 'transfer', 'return', 'adjust'
  const [itemForm, setItemForm] = useState({
    name: '', category: 'Stationery & Classroom', item_type: 'Consumable',
    unit_of_measurement: 'Nos', reorder_level: 10, min_stock: 5, max_stock: 100,
    suggested_reorder_qty: 25, unit_cost: 0, default_store_id: 'STR-CENTRAL',
  })
  const [moveForm, setMoveForm] = useState({
    item_id: '', store_id: 'STR-CENTRAL', from_store_id: 'STR-CENTRAL', to_store_id: 'STR-SCI',
    quantity: 1, condition: 'Good', returned_by: '', department_name: '', issued_to_name: '',
    reference_issue_id: '', physical_qty: 0, reference_type: 'Manual', remarks: '',
  })

  const userRoles = user?.roles || (user?.role ? [user.role] : [])
  const isPureRequester = userRoles.length > 0 && userRoles.every((r) => r === 'Requester')
  const canManage = !isPureRequester && hasRole('Store Manager', 'System Administrator', 'Management/Admin', 'Asset Manager')
  const canApproveAdj = !isPureRequester && hasRole('Finance Officer', 'Principal', 'Management/Admin', 'System Administrator')
  const isReadOnlyInventory = !canManage
  const itemColumnCount = 3 + (isReadOnlyInventory ? 0 : 6) + (canManage || isPureRequester ? 1 : 0)

  const persistTray = (next) => {
    setTray(next)
    try {
      sessionStorage.setItem(CATALOGUE_TRAY_STORAGE_KEY, JSON.stringify(next))
    } catch {}
  }

  const addToTray = (item) => {
    const existing = tray.find((t) => t.item_id === item.id)
    if (existing) {
      addToast(`${item.name} is already in your requirement tray.`, 'info')
      return
    }
    const next = [
      ...tray,
      {
        item_id: item.id,
        item_code: item.item_code,
        item_name: item.name,
        category: item.category,
        item_type: item.item_type,
        unit_of_measurement: item.unit_of_measurement,
        quantity: 1,
        description: '',
      },
    ]
    persistTray(next)
    addToast(`Added ${item.name} to your requirement tray`, 'success')
  }

  const updateTrayQty = (itemId, rawQty) => {
    persistTray(tray.map((t) => (t.item_id === itemId ? { ...t, quantity: rawQty } : t)))
  }

  const removeFromTray = (itemId) => {
    persistTray(tray.filter((t) => t.item_id !== itemId))
  }

  const continueToRequirement = () => {
    navigate('/requirements?from_tray=1')
  }

  const loadAll = async () => {
    setLoading(true)
    setLoadError('')
    try {
      const [iRes, sRes, tRes, isRes, adjRes] = await Promise.all([
        api.get('/inventory/items'),
        isPureRequester ? Promise.resolve({ data: [] }) : api.get('/inventory/stores'),
        isPureRequester ? Promise.resolve({ data: [] }) : api.get('/inventory/transactions'),
        isPureRequester || hasRole('Store Manager', 'System Administrator', 'Management/Admin', 'Principal')
          ? api.get('/inventory/issues') : Promise.resolve({ data: [] }),
        canManage || canApproveAdj ? api.get('/inventory/adjustments') : Promise.resolve({ data: [] }),
      ])
      setItems(iRes.data || [])
      setStores(sRes.data || [])
      setTxns(tRes.data || [])
      setIssues(isRes.data || [])
      setAdjustments(adjRes.data || [])
    } catch (err) {
      const message = extractError(err)
      setLoadError(message)
      addToast(message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadAll()
  }, [])

  useEffect(() => {
    const requestedTab = searchParams.get('tab')
    setTab(requestedTab === 'issues' ? 'issues' : requestedTab || 'items')
  }, [searchParams])

  const createItem = async (e) => {
    e.preventDefault()
    try {
      await api.post('/inventory/items', {
        ...itemForm,
        reorder_level: Number(itemForm.reorder_level),
        min_stock: Number(itemForm.min_stock),
        max_stock: Number(itemForm.max_stock),
        suggested_reorder_qty: Number(itemForm.suggested_reorder_qty),
        unit_cost: Number(itemForm.unit_cost),
      })
      addToast('Item added to Item Master', 'success')
      setItemModal(false)
      loadAll()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const returnableOpenIssues = issues.filter(
    (iss) => iss.is_returnable && Number(iss.remaining_returnable_qty ?? (Number(iss.quantity) - Number(iss.returned_qty || 0))) > 0
  )

  const openReturnModal = (preselectedIssue = null) => {
    const iss = preselectedIssue || returnableOpenIssues[0]
    if (!iss) {
      addToast('No open returnable issues are available to return.', 'info')
      return
    }
    setMoveForm({
      ...moveForm,
      reference_issue_id: iss.id,
      item_id: iss.item_id,
      store_id: iss.store_id || 'STR-CENTRAL',
      returned_by: iss.alternate_recipient_name || iss.issued_to_name || '',
      quantity: 1,
      condition: 'Good',
      remarks: '',
    })
    setTxnModal('return')
  }

  const submitMovement = async (e) => {
    e.preventDefault()
    try {
      if (txnModal === 'in') {
        await api.post('/inventory/stock-in', {
          item_id: moveForm.item_id, store_id: moveForm.store_id, quantity: moveForm.quantity,
          reference_type: moveForm.reference_type, remarks: moveForm.remarks,
        })
      } else if (txnModal === 'transfer') {
        await api.post('/inventory/transfer', {
          item_id: moveForm.item_id, from_store_id: moveForm.from_store_id, to_store_id: moveForm.to_store_id,
          quantity: moveForm.quantity, remarks: moveForm.remarks,
        })
      } else if (txnModal === 'return') {
        await api.post('/inventory/return', {
          reference_issue_id: moveForm.reference_issue_id,
          item_id: moveForm.item_id,
          store_id: moveForm.store_id,
          quantity: moveForm.quantity,
          condition: moveForm.condition,
          returned_by: moveForm.returned_by,
          remarks: moveForm.remarks,
        })
      } else if (txnModal === 'adjust') {
        await api.post('/inventory/adjustments', {
          item_id: moveForm.item_id, store_id: moveForm.store_id, physical_qty: moveForm.physical_qty,
          reason: moveForm.remarks,
        })
      }
      addToast('Inventory transaction recorded', 'success')
      setTxnModal(null)
      loadAll()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const approveAdjustment = async (adjId, decision) => {
    try {
      await api.put(`/inventory/adjustments/${adjId}/approve?decision=${decision}`)
      addToast(`Adjustment ${decision}`, 'success')
      loadAll()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const categories = [...new Set(items.map((it) => it.category).filter(Boolean))].sort()
  const filteredItems = items.filter((it) => {
    if (!isPureRequester && lowOnly && !it.is_low_stock) return false
    if (categoryFilter && it.category !== categoryFilter) return false
    const term = search.trim().toLowerCase()
    if (term) {
      return (
        String(it.name || '').toLowerCase().includes(term)
        || String(it.item_code || '').toLowerCase().includes(term)
        || String(it.category || '').toLowerCase().includes(term)
      )
    }
    return true
  })

  const isReturnableFilter = searchParams.get('custody') === 'returnable'
  const visibleIssues = isReturnableFilter ? returnableOpenIssues : issues

  const selectedMoveItem = items.find((item) => item.id === moveForm.item_id)
  const selectedReturnIssue = issues.find((iss) => iss.id === moveForm.reference_issue_id)
  const activeUom = txnModal === 'return' ? (selectedReturnIssue?.unit_of_measurement || 'Nos') : (selectedMoveItem?.unit_of_measurement || 'Nos')
  const isCountMove = COUNT_UOMS.has(activeUom)

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">
            {isPureRequester ? 'Item Catalogue' : 'Inventory & Multi-Store Management'}
          </h2>
          <p className="text-xs text-slate-500">
            {isPureRequester
              ? 'Browse approved school items and add one or more to a single requirement. Availability is indicative and verified by the store after approval.'
              : 'Transaction-driven stock ledger: Available = On-Hand − Reserved − Quarantine.'}
          </p>
        </div>
        {canManage && (
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={() => setItemModal(true)} className="rounded-xl bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold px-3.5 py-2 inline-flex items-center gap-1.5">
              <Plus className="h-4 w-4" /> New Item
            </button>
            <button type="button" onClick={() => { setMoveForm({ ...moveForm, item_id: items[0]?.id || '', reference_type: 'Opening', quantity: 1 }); setTxnModal('in') }} className="rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold px-3.5 py-2">
              + Stock In
            </button>
            <button type="button" onClick={() => { setMoveForm({ ...moveForm, item_id: items[0]?.id || '', quantity: 1 }); setTxnModal('transfer') }} className="rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold px-3 py-2 inline-flex items-center gap-1">
              <ArrowLeftRight className="h-3.5 w-3.5" /> Transfer
            </button>
            <button type="button" onClick={() => openReturnModal()} className="rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold px-3 py-2 inline-flex items-center gap-1">
              <RotateCcw className="h-3.5 w-3.5" /> Return from Issue
            </button>
            <button type="button" onClick={() => { setMoveForm({ ...moveForm, item_id: items[0]?.id || '' }); setTxnModal('adjust') }} className="rounded-xl border border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100 text-xs font-semibold px-3 py-2 inline-flex items-center gap-1">
              <ClipboardCheck className="h-3.5 w-3.5" /> Adjust
            </button>
          </div>
        )}
      </div>

      {/* Requester Multi-line Requirement Tray */}
      {isPureRequester && tray.length > 0 && (
        <section className="rounded-2xl border border-brand-200 bg-brand-50/60 p-4 space-y-3" aria-label="Selected items for requirement">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-brand-900 flex items-center gap-2">
              <ShoppingBag className="h-4 w-4" />
              Selected Requirement Lines ({tray.length})
            </h3>
            <div className="flex gap-2">
              <button type="button" onClick={() => persistTray([])} className="rounded-lg border border-brand-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700">
                Clear tray
              </button>
              <button type="button" onClick={continueToRequirement} className="rounded-lg bg-brand-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-brand-700">
                Continue to Requirement
              </button>
            </div>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2">
            {tray.map((line) => {
              const step = COUNT_UOMS.has(line.unit_of_measurement) ? '1' : '0.001'
              return (
                <div key={line.item_id} className="flex items-center justify-between gap-2 rounded-xl bg-white border border-brand-100 p-2.5 text-xs">
                  <div className="min-w-0">
                    <p className="font-semibold text-slate-900 truncate">{line.item_name}</p>
                    <p className="text-[11px] text-slate-500">{line.unit_of_measurement}</p>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <input
                      type="number"
                      aria-label={`Quantity for ${line.item_name}`}
                      min={step}
                      step={step}
                      value={line.quantity}
                      onChange={(e) => updateTrayQty(line.item_id, e.target.value)}
                      className="w-16 rounded-lg border border-slate-300 px-2 py-1 text-right"
                    />
                    <button
                      type="button"
                      aria-label={`Remove ${line.item_name} from tray`}
                      onClick={() => removeFromTray(line.item_id)}
                      className="rounded-lg p-1 text-rose-600 hover:bg-rose-50"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        </section>
      )}

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2">
        {[
          ['items', `${isPureRequester ? 'Catalogue' : 'Item Master'} (${items.length})`],
          ['ledger', `Stock Ledger (${txns.length})`],
          ['issues', `${isPureRequester ? (isReturnableFilter ? 'My Returnable Items (Outstanding)' : 'My Returnable Items') : 'Internal Issues & Returnables'} (${visibleIssues.length})`],
          ['adjustments', `Adjustments (${adjustments.length})`],
          ['stores', `Store Locations (${stores.length})`],
        ].filter(([k]) => canManage || k === 'items' || (isPureRequester && k === 'issues')).map(([k, lbl]) => (
          <button
            type="button"
            key={k}
            onClick={() => setTab(k)}
            className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold transition ${
              tab === k ? 'bg-brand-600 text-white' : 'bg-white text-slate-600 border border-slate-200 hover:bg-slate-50'
            }`}
          >
            {lbl}
          </button>
        ))}
      </div>

      {tab === 'items' && (
        <>
          <div className="flex flex-wrap items-center gap-3 bg-white p-3.5 rounded-2xl border border-slate-200">
            <div className="relative flex-1 min-w-[220px]">
              <label htmlFor="catalogue-search" className="sr-only">Search item name or code</label>
              <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
              <input
                id="catalogue-search"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search item name or code..."
                className="w-full rounded-xl border border-slate-200 pl-9 pr-3 py-2 text-xs"
              />
            </div>
            <div>
              <label htmlFor="catalogue-category" className="sr-only">Filter by category</label>
              <select
                id="catalogue-category"
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs"
              >
                <option value="">All Categories</option>
                {categories.map((cat) => <option key={cat} value={cat}>{cat}</option>)}
              </select>
            </div>
            {!isPureRequester && (
              <label htmlFor="low-stock-toggle" className="flex items-center gap-2 text-xs font-medium text-rose-700">
                <input id="low-stock-toggle" type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} />
                Low-Stock Alerts Only
              </label>
            )}
            {(search || categoryFilter || lowOnly) && (
              <button
                type="button"
                onClick={() => { setSearch(''); setCategoryFilter(''); setLowOnly(false) }}
                className="text-xs font-semibold text-brand-700 hover:underline"
              >
                Reset filters
              </button>
            )}
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold">
                <tr>
                  <th className="px-4 py-3">Item Code & Name</th>
                  <th className="px-4 py-3">Category / Unit</th>
                  {!isReadOnlyInventory && <th className="px-4 py-3 text-right">On Hand</th>}
                  {!isReadOnlyInventory && <th className="px-4 py-3 text-right">Reserved</th>}
                  {!isReadOnlyInventory && <th className="px-4 py-3 text-right">Quarantine</th>}
                  <th className="px-4 py-3 text-right">{isPureRequester ? 'Availability' : 'Available'}</th>
                  {!isReadOnlyInventory && <th className="px-4 py-3 text-right">Open PO + PR</th>}
                  {!isReadOnlyInventory && <th className="px-4 py-3 text-right">Inv Position</th>}
                  {!isReadOnlyInventory && <th className="px-4 py-3 text-right">Valuation</th>}
                  {(canManage || isPureRequester) && <th className="px-4 py-3 text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {loading ? (
                  <tr><td colSpan={itemColumnCount} className="p-8 text-center text-slate-400">Loading catalogue...</td></tr>
                ) : loadError ? (
                  <tr><td colSpan={itemColumnCount} className="p-8 text-center text-rose-700">{loadError} <button type="button" onClick={loadAll} className="ml-2 underline">Try again</button></td></tr>
                ) : filteredItems.length === 0 ? (
                  <tr>
                    <td colSpan={itemColumnCount} className="p-8 text-center text-slate-500">
                      <p>No catalogue items match your search.</p>
                      {isPureRequester && (
                        <button type="button" onClick={() => navigate('/requirements?create=1')} className="mt-2 rounded-lg bg-brand-600 px-3 py-1.5 text-xs font-semibold text-white">
                          Describe a custom requirement
                        </button>
                      )}
                    </td>
                  </tr>
                ) : filteredItems.map((it) => (
                  <tr key={it.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3">
                      <span className="font-semibold text-brand-700">{it.item_code}</span>
                      <p className="font-semibold text-slate-900">{it.name}</p>
                      {!isPureRequester && it.is_low_stock && (
                        <span className="inline-flex items-center gap-1 mt-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-rose-50 text-rose-700 border border-rose-200">
                          <AlertTriangle className="h-3 w-3" /> Low Stock (Reorder ≤ {it.reorder_level})
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      {it.category}
                      <div className="text-[11px] text-slate-500">{it.item_type} • {it.unit_of_measurement}</div>
                    </td>
                    {!isReadOnlyInventory && <td className="px-4 py-3 text-right font-medium">{it.on_hand_qty}</td>}
                    {!isReadOnlyInventory && <td className="px-4 py-3 text-right text-amber-700">{it.reserved_qty}</td>}
                    {!isReadOnlyInventory && <td className="px-4 py-3 text-right text-rose-600">{it.quarantine_qty}</td>}
                    <td className="px-4 py-3 text-right font-bold">
                      {isPureRequester ? (
                        <span className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-medium ${
                          it.availability === 'Available' ? 'bg-emerald-50 text-emerald-700'
                            : it.availability === 'Currently Unavailable' ? 'bg-amber-50 text-amber-800'
                            : 'bg-slate-100 text-slate-600'
                        }`}>
                          {it.availability}
                        </span>
                      ) : (
                        <span className="text-emerald-700">{it.available_qty}</span>
                      )}
                    </td>
                    {!isReadOnlyInventory && <td className="px-4 py-3 text-right text-slate-600">PO: {it.incoming_po_qty} | PR: {it.open_pr_qty}</td>}
                    {!isReadOnlyInventory && (
                      <td className="px-4 py-3 text-right font-semibold">
                        {it.inventory_position}
                        {it.recommended_reorder_qty > 0 && (
                          <div className="text-[10px] text-amber-700">Suggest Reorder: {it.recommended_reorder_qty}</div>
                        )}
                      </td>
                    )}
                    {!isReadOnlyInventory && <td className="px-4 py-3 text-right font-semibold">{formatCurrency(it.total_valuation)}</td>}
                    {(canManage || isPureRequester) && (
                      <td className="px-4 py-3 text-right">
                        {isPureRequester ? (
                          <button
                            type="button"
                            onClick={() => addToTray(it)}
                            className="rounded-lg bg-brand-600 px-2.5 py-1.5 text-[11px] font-semibold text-white hover:bg-brand-700"
                          >
                            + Add to Requirement
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setViewItem(it)}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-brand-700 hover:bg-brand-50"
                            aria-label={`View ${it.name} details`}
                          >
                            <Eye className="h-3.5 w-3.5" /> View
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {tab === 'ledger' && (
        <div className="rounded-2xl border border-slate-200 bg-white overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600">
              <tr>
                <th className="px-4 py-3">Txn ID</th>
                <th className="px-4 py-3">Item</th>
                <th className="px-4 py-3">Store</th>
                <th className="px-4 py-3">Type</th>
                <th className="px-4 py-3 text-right">Qty</th>
                <th className="px-4 py-3 text-right">Store Bal</th>
                <th className="px-4 py-3">Reference</th>
                <th className="px-4 py-3">Actor & Remarks</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {txns.map((t) => (
                <tr key={t.id}>
                  <td className="px-4 py-2.5 font-semibold text-brand-700">{t.id}<div className="text-[10px] text-slate-400">{String(t.timestamp).slice(0, 19).replace('T', ' ')}</div></td>
                  <td className="px-4 py-2.5 font-medium">{t.item_name} ({t.unit_of_measurement || 'Nos'})</td>
                  <td className="px-4 py-2.5">{t.store_id}</td>
                  <td className="px-4 py-2.5"><StatusBadge status={t.txn_type} /></td>
                  <td className={`px-4 py-2.5 text-right font-bold ${t.quantity >= 0 ? 'text-emerald-700' : 'text-rose-700'}`}>{t.quantity > 0 ? `+${t.quantity}` : t.quantity}</td>
                  <td className="px-4 py-2.5 text-right">{t.balance_after_store_on_hand}</td>
                  <td className="px-4 py-2.5">{t.reference_type}: {t.reference_id}</td>
                  <td className="px-4 py-2.5 text-slate-600">{t.performed_by_name} — {t.remarks}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'issues' && (
        <div className="rounded-2xl border border-slate-200 bg-white overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600">
              <tr>
                <th className="px-4 py-3">Issue ID</th>
                <th className="px-4 py-3">Item / UOM</th>
                <th className="px-4 py-3">Department / Recipient</th>
                <th className="px-4 py-3 text-right">Issued</th>
                <th className="px-4 py-3 text-right">Returned</th>
                <th className="px-4 py-3 text-right">Remaining</th>
                <th className="px-4 py-3">Due Date</th>
                <th className="px-4 py-3">Receipt Status</th>
                <th className="px-4 py-3">Status</th>
                {canManage && <th className="px-4 py-3 text-right">Action</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {visibleIssues.length === 0 ? (
                <tr><td colSpan={canManage ? 10 : 9} className="p-8 text-center text-slate-400">No issued items to show.</td></tr>
              ) : visibleIssues.map((iss) => {
                const rem = iss.remaining_returnable_qty ?? (iss.is_returnable ? Math.max(0, Number(iss.quantity) - Number(iss.returned_qty || 0)) : 0)
                return (
                  <tr key={iss.id}>
                    <td className="px-4 py-3 font-semibold text-brand-700">{iss.id}</td>
                    <td className="px-4 py-3 font-medium">{iss.item_name}<div className="text-[11px] text-slate-500">{iss.unit_of_measurement || 'Nos'} • {iss.is_returnable ? 'Returnable' : 'Consumable'}</div></td>
                    <td className="px-4 py-3">{iss.department_name} / {iss.alternate_recipient_name || iss.issued_to_name}</td>
                    <td className="px-4 py-3 text-right font-semibold">{iss.effective_issued_qty ?? iss.quantity}</td>
                    <td className="px-4 py-3 text-right">{iss.returned_qty || 0}</td>
                    <td className="px-4 py-3 text-right font-semibold">{iss.is_returnable ? rem : '—'}</td>
                    <td className="px-4 py-3">
                      {iss.expected_return_date || '—'}
                      {iss.is_overdue && <span className="ml-1 inline-flex rounded-full bg-rose-100 px-1.5 py-0.5 text-[10px] font-bold text-rose-700">Overdue</span>}
                    </td>
                    <td className="px-4 py-3">{iss.receipt_status || 'Legacy — Unverified'}</td>
                    <td className="px-4 py-3"><StatusBadge status={iss.status} /></td>
                    {canManage && (
                      <td className="px-4 py-3 text-right">
                        {iss.is_returnable && rem > 0 && (
                          <button type="button" onClick={() => openReturnModal(iss)} className="rounded-lg bg-brand-600 px-2.5 py-1 text-[11px] font-semibold text-white">
                            Record Return
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'adjustments' && (
        <div className="rounded-2xl border border-slate-200 bg-white overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600">
              <tr>
                <th className="px-4 py-3">Adj ID</th>
                <th className="px-4 py-3">Item & Store</th>
                <th className="px-4 py-3 text-right">System</th>
                <th className="px-4 py-3 text-right">Physical</th>
                <th className="px-4 py-3 text-right">Variance</th>
                <th className="px-4 py-3">Reason & Maker</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {adjustments.map((a) => (
                <tr key={a.id}>
                  <td className="px-4 py-3 font-semibold">{a.id}</td>
                  <td className="px-4 py-3">{a.item_name} ({a.store_id})</td>
                  <td className="px-4 py-3 text-right">{a.system_qty}</td>
                  <td className="px-4 py-3 text-right">{a.physical_qty}</td>
                  <td className="px-4 py-3 text-right font-bold">{a.variance_qty}</td>
                  <td className="px-4 py-3">{a.reason} <span className="text-slate-400">by {a.requested_by_name}</span></td>
                  <td className="px-4 py-3"><StatusBadge status={a.status} /></td>
                  <td className="px-4 py-3 text-right">
                    {canApproveAdj && a.status === 'Pending Approval' && (
                      <div className="flex justify-end gap-1">
                        <button type="button" onClick={() => approveAdjustment(a.id, 'Approved')} className="rounded-lg bg-emerald-600 text-white px-2.5 py-1 text-[11px] font-semibold">Approve</button>
                        <button type="button" onClick={() => approveAdjustment(a.id, 'Rejected')} className="rounded-lg bg-rose-600 text-white px-2.5 py-1 text-[11px] font-semibold">Reject</button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'stores' && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {stores.map((s) => (
            <div key={s.id} className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-brand-700">{s.code}</span>
                <StatusBadge status={s.store_type} />
              </div>
              <h4 className="font-bold text-slate-900 mt-1">{s.name}</h4>
              <p className="text-xs text-slate-500 mt-1">{s.location}</p>
              <p className="text-xs text-slate-600 mt-2">In-Charge: <strong>{s.manager_name}</strong></p>
            </div>
          ))}
        </div>
      )}

      <Modal open={!!viewItem} onClose={() => setViewItem(null)} title={viewItem ? `${viewItem.item_code} — ${viewItem.name}` : 'Item Details'}>
        {viewItem && (
          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
            {Object.entries(viewItem).filter(([key]) => key !== '_id').map(([key, value]) => (
              <div key={key} className="rounded-xl border border-slate-100 bg-slate-50 px-3 py-2">
                <dt className="font-semibold text-slate-500">{key.replaceAll('_', ' ')}</dt>
                <dd className="mt-1 text-slate-900 break-words">
                  {value == null || value === '' ? '—' : typeof value === 'object' ? JSON.stringify(value) : /cost|valuation/i.test(key) ? formatCurrency(value) : String(value)}
                </dd>
              </div>
            ))}
          </dl>
        )}
      </Modal>

      <Modal open={itemModal} onClose={() => setItemModal(false)} title="Register Item in Master Catalog">
        <form onSubmit={createItem} className="space-y-3 text-xs">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div><label htmlFor="item-name" className="block font-semibold mb-1">Item Name *</label><input id="item-name" required value={itemForm.name} onChange={(e) => setItemForm({ ...itemForm, name: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
            <div><label htmlFor="item-category" className="block font-semibold mb-1">Category *</label><input id="item-category" required value={itemForm.category} onChange={(e) => setItemForm({ ...itemForm, category: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
            <div><label htmlFor="item-type" className="block font-semibold mb-1">Item Type</label>
              <select id="item-type" value={itemForm.item_type} onChange={(e) => setItemForm({ ...itemForm, item_type: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
                <option value="Consumable">Consumable</option><option value="Returnable">Returnable</option><option value="Capital Asset">Capital Asset</option>
              </select>
            </div>
            <div><label htmlFor="item-uom" className="block font-semibold mb-1">Unit of Measurement *</label>
              <select id="item-uom" value={itemForm.unit_of_measurement} onChange={(e) => setItemForm({ ...itemForm, unit_of_measurement: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
                {['Nos', 'Ream', 'Box', 'Pack', 'Set', 'Pair', 'Roll', 'Job', 'Kg', 'Litre', 'Metre', 'Ml', 'Gm'].map((u) => <option key={u} value={u}>{u}</option>)}
              </select>
            </div>
            <div><label htmlFor="item-reorder" className="block font-semibold mb-1">Reorder Level</label><input id="item-reorder" type="number" min="0" value={itemForm.reorder_level} onChange={(e) => setItemForm({ ...itemForm, reorder_level: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
            <div><label htmlFor="item-cost" className="block font-semibold mb-1">Unit Cost (INR)</label><input id="item-cost" type="number" min="0" step="0.01" value={itemForm.unit_cost} onChange={(e) => setItemForm({ ...itemForm, unit_cost: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setItemModal(false)} className="rounded-xl border px-4 py-2">Cancel</button>
            <button type="submit" className="rounded-xl bg-brand-600 text-white px-5 py-2 font-semibold">Create Item</button>
          </div>
        </form>
      </Modal>

      <Modal open={!!txnModal} onClose={() => setTxnModal(null)} title={txnModal === 'return' ? 'Record Issue-Linked Return' : `Inventory Transaction: ${txnModal?.toUpperCase()}`}>
        <form onSubmit={submitMovement} className="space-y-3 text-xs">
          {txnModal === 'return' ? (
            <div>
              <label htmlFor="return-issue-ref" className="block font-semibold mb-1">Original Issue Reference *</label>
              <select
                id="return-issue-ref"
                required
                value={moveForm.reference_issue_id}
                onChange={(e) => {
                  const iss = returnableOpenIssues.find((row) => row.id === e.target.value)
                  if (iss) {
                    setMoveForm({
                      ...moveForm,
                      reference_issue_id: iss.id,
                      item_id: iss.item_id,
                      store_id: iss.store_id,
                      returned_by: iss.alternate_recipient_name || iss.issued_to_name || '',
                      quantity: 1,
                    })
                  }
                }}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
              >
                {returnableOpenIssues.map((iss) => (
                  <option key={iss.id} value={iss.id}>
                    {iss.id} — {iss.item_name} (Remaining: {iss.remaining_returnable_qty} {iss.unit_of_measurement})
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <div>
              <label htmlFor="move-item-id" className="block font-semibold mb-1">Item *</label>
              <select id="move-item-id" required value={moveForm.item_id} onChange={(e) => setMoveForm({ ...moveForm, item_id: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
                {items.map((i) => <option key={i.id} value={i.id}>{i.name} ({i.item_code}) — Avail: {i.available_qty} {i.unit_of_measurement}</option>)}
              </select>
            </div>
          )}

          {txnModal === 'transfer' ? (
            <div className="grid grid-cols-2 gap-3">
              <div><label htmlFor="move-from-store" className="block font-semibold mb-1">From Store</label><select id="move-from-store" value={moveForm.from_store_id} onChange={(e) => setMoveForm({ ...moveForm, from_store_id: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">{stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></div>
              <div><label htmlFor="move-to-store" className="block font-semibold mb-1">To Store</label><select id="move-to-store" value={moveForm.to_store_id} onChange={(e) => setMoveForm({ ...moveForm, to_store_id: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">{stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></div>
            </div>
          ) : txnModal !== 'return' ? (
            <div><label htmlFor="move-store" className="block font-semibold mb-1">Store Location</label><select id="move-store" value={moveForm.store_id} onChange={(e) => setMoveForm({ ...moveForm, store_id: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">{stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></div>
          ) : (
            <div className="rounded-xl bg-slate-50 border border-slate-200 px-3 py-2 text-slate-700">
              Item: <strong>{selectedReturnIssue?.item_name}</strong> | Store: <strong>{selectedReturnIssue?.store_id}</strong> | Remaining: <strong>{selectedReturnIssue?.remaining_returnable_qty} {activeUom}</strong>
            </div>
          )}

          {txnModal === 'adjust' ? (
            <div><label htmlFor="move-phys-qty" className="block font-semibold mb-1">Actual Counted Physical Qty *</label><input id="move-phys-qty" type="number" min="0" step={isCountMove ? '1' : '0.001'} required value={moveForm.physical_qty} onChange={(e) => setMoveForm({ ...moveForm, physical_qty: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label htmlFor="move-qty" className="block font-semibold mb-1">Quantity *</label>
                <input
                  id="move-qty"
                  type="number"
                  min={isCountMove ? '1' : '0.001'}
                  step={isCountMove ? '1' : '0.001'}
                  max={txnModal === 'return' ? selectedReturnIssue?.remaining_returnable_qty : undefined}
                  required
                  value={moveForm.quantity}
                  onChange={(e) => setMoveForm({ ...moveForm, quantity: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2"
                />
              </div>
              <div>
                <label htmlFor="move-uom" className="block font-semibold mb-1">Unit</label>
                <input id="move-uom" readOnly value={activeUom} className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-slate-600" />
              </div>
            </div>
          )}

          {txnModal === 'return' && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="move-condition" className="block font-semibold mb-1">Condition</label>
                <select id="move-condition" value={moveForm.condition} onChange={(e) => setMoveForm({ ...moveForm, condition: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
                  <option value="Good">Good (Restock to Usable)</option>
                  <option value="Damaged">Damaged (Move to Blocked / Quarantine)</option>
                </select>
              </div>
              <div>
                <label htmlFor="move-returned-by" className="block font-semibold mb-1">Returned By *</label>
                <input id="move-returned-by" required value={moveForm.returned_by} onChange={(e) => setMoveForm({ ...moveForm, returned_by: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
              </div>
            </div>
          )}
          <div>
            <label htmlFor="move-remarks" className="block font-semibold mb-1">Reason / Remarks *</label>
            <input id="move-remarks" required value={moveForm.remarks} onChange={(e) => setMoveForm({ ...moveForm, remarks: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setTxnModal(null)} className="rounded-xl border px-4 py-2">Cancel</button>
            <button type="submit" className="rounded-xl bg-brand-600 text-white px-5 py-2 font-semibold">Post Transaction</button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
