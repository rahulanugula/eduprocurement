import React, { useEffect, useState } from 'react'
import { AlertTriangle, ArrowLeftRight, CheckCircle2, ClipboardCheck, Eye, Plus, RotateCcw, Search } from 'lucide-react'
import api, { extractError, formatCurrency } from '../api/client'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../components/ToastProvider'
import Modal from '../components/Modal'
import StatusBadge from '../components/StatusBadge'

const UOM_FULL_NAMES = {
  Nos: 'Number of Items',
  No: 'Number of Items',
  Ream: 'Reams',
  Set: 'Set',
  Sets: 'Sets',
  Pcs: 'Pieces',
  Pc: 'Piece',
  Kg: 'Kilograms',
  L: 'Litres',
  Ml: 'Millilitres',
}

const fullUomName = (unit) => UOM_FULL_NAMES[unit] || unit || '—'

export default function InventoryPage() {
  const { hasRole } = useAuth()
  const { addToast } = useToast()
  const [tab, setTab] = useState('items')
  const [items, setItems] = useState([])
  const [stores, setStores] = useState([])
  const [txns, setTxns] = useState([])
  const [issues, setIssues] = useState([])
  const [adjustments, setAdjustments] = useState([])
  const [search, setSearch] = useState('')
  const [lowOnly, setLowOnly] = useState(false)

  const [itemModal, setItemModal] = useState(false)
  const [viewItem, setViewItem] = useState(null)
  const [txnModal, setTxnModal] = useState(null) // 'in', 'out', 'transfer', 'return', 'adjust'
  const [itemForm, setItemForm] = useState({
    name: '', category: 'Stationery & Classroom', item_type: 'Consumable',
    unit_of_measurement: 'Number of Items', reorder_level: 10, min_stock: 5, max_stock: 100,
    suggested_reorder_qty: 25, unit_cost: 0, default_store_id: 'STR-CENTRAL',
  })
  const [moveForm, setMoveForm] = useState({
    item_id: '', store_id: 'STR-CENTRAL', from_store_id: 'STR-CENTRAL', to_store_id: 'STR-SCI',
    quantity: 1, condition: 'Good', returned_by: '', department_name: '', issued_to_name: '',
    physical_qty: 0, reference_type: 'Manual', remarks: '',
  })

  const canManage = hasRole('Store Manager', 'System Administrator', 'Management/Admin', 'Asset Manager')
  const canApproveAdj = hasRole('Finance Officer', 'Principal', 'Management/Admin', 'System Administrator')
  const isReadOnlyInventory = !canManage

  const loadAll = async () => {
    try {
      const [iRes, sRes, tRes, isRes, adjRes] = await Promise.all([
        api.get('/inventory/items'),
        api.get('/inventory/stores'),
        api.get('/inventory/transactions'),
        api.get('/inventory/issues'),
        api.get('/inventory/adjustments'),
      ])
      setItems(iRes.data || [])
      setStores(sRes.data || [])
      setTxns(tRes.data || [])
      setIssues(isRes.data || [])
      setAdjustments(adjRes.data || [])
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  useEffect(() => {
    loadAll()
  }, [])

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

  const submitMovement = async (e) => {
    e.preventDefault()
    try {
      if (txnModal === 'in') {
        await api.post('/inventory/stock-in', {
          item_id: moveForm.item_id, store_id: moveForm.store_id, quantity: Number(moveForm.quantity),
          reference_type: moveForm.reference_type, remarks: moveForm.remarks,
        })
      } else if (txnModal === 'out') {
        await api.post('/inventory/stock-out', {
          item_id: moveForm.item_id, store_id: moveForm.store_id, quantity: Number(moveForm.quantity),
          department_name: moveForm.department_name, issued_to_name: moveForm.issued_to_name, remarks: moveForm.remarks,
        })
      } else if (txnModal === 'transfer') {
        await api.post('/inventory/transfer', {
          item_id: moveForm.item_id, from_store_id: moveForm.from_store_id, to_store_id: moveForm.to_store_id,
          quantity: Number(moveForm.quantity), remarks: moveForm.remarks,
        })
      } else if (txnModal === 'return') {
        await api.post('/inventory/return', {
          item_id: moveForm.item_id, store_id: moveForm.store_id, quantity: Number(moveForm.quantity),
          condition: moveForm.condition, returned_by: moveForm.returned_by, remarks: moveForm.remarks,
        })
      } else if (txnModal === 'adjust') {
        await api.post('/inventory/adjustments', {
          item_id: moveForm.item_id, store_id: moveForm.store_id, physical_qty: Number(moveForm.physical_qty),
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

  const filteredItems = items.filter((it) => {
    if (lowOnly && !it.is_low_stock) return false
    if (search) {
      const s = search.toLowerCase()
      return it.name.toLowerCase().includes(s) || it.item_code.toLowerCase().includes(s)
    }
    return true
  })
  const selectedMoveItem = items.find((item) => item.id === moveForm.item_id)

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Inventory & Multi-Store Management</h2>
          <p className="text-xs text-slate-500">
            {isReadOnlyInventory
              ? 'Browse catalog items and see how much stock is currently available.'
              : 'Transaction-driven stock ledger: Available = On-Hand − Reserved − Quarantine. Replenishment considers Incoming POs & Reserved stock.'}
          </p>
        </div>
        {canManage && (
          <div className="flex flex-wrap gap-2">
            <button onClick={() => setItemModal(true)} className="rounded-xl bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold px-3.5 py-2 inline-flex items-center gap-1.5">
              <Plus className="h-4 w-4" /> New Item
            </button>
            <button onClick={() => { setMoveForm({ ...moveForm, item_id: items[0]?.id || '', reference_type: 'Opening' }); setTxnModal('in') }} title="Add stock quantity for an existing item" className="rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold px-3.5 py-2">
              + Add Item
            </button>
            <button onClick={() => { setMoveForm({ ...moveForm, item_id: items[0]?.id || '' }); setTxnModal('transfer') }} className="rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold px-3 py-2 inline-flex items-center gap-1">
              <ArrowLeftRight className="h-3.5 w-3.5" /> Transfer
            </button>
            <button onClick={() => { setMoveForm({ ...moveForm, item_id: items[0]?.id || '' }); setTxnModal('return') }} className="rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold px-3 py-2 inline-flex items-center gap-1">
              <RotateCcw className="h-3.5 w-3.5" /> Return
            </button>
            <button onClick={() => { setMoveForm({ ...moveForm, item_id: items[0]?.id || '' }); setTxnModal('adjust') }} className="rounded-xl border border-amber-200 bg-amber-50 text-amber-800 hover:bg-amber-100 text-xs font-semibold px-3 py-2 inline-flex items-center gap-1">
              <ClipboardCheck className="h-3.5 w-3.5" /> Adjust
            </button>
          </div>
        )}
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2">
        {[ 
          ['items', `Item Master (${items.length})`],
          ['ledger', `Stock Ledger (${txns.length})`],
          ['issues', `Internal Issues & Returnables (${issues.length})`],
          ['adjustments', `Adjustments (${adjustments.length})`],
          ['stores', `Store Locations (${stores.length})`],
        ].filter(([k]) => canManage || k === 'items').map(([k, lbl]) => (
          <button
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
              <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
              <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search item name or code..." className="w-full rounded-xl border border-slate-200 pl-9 pr-3 py-2 text-xs" />
            </div>
            <label className="flex items-center gap-2 text-xs font-medium text-rose-700">
              <input type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} />
              Low-Stock Alerts Only
            </label>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold">
                <tr>
                  <th className="px-4 py-3">Item Code & Name</th>
                  <th className="px-4 py-3">Category / Type</th>
                  {!isReadOnlyInventory && <th className="px-4 py-3 text-right">On Hand</th>}
                  {!isReadOnlyInventory && <th className="px-4 py-3 text-right">Reserved</th>}
                  {!isReadOnlyInventory && <th className="px-4 py-3 text-right">Quarantine</th>}
                  <th className="px-4 py-3 text-right">Available</th>
                  {!isReadOnlyInventory && <th className="px-4 py-3 text-right">Open PO + PR</th>}
                  {!isReadOnlyInventory && <th className="px-4 py-3 text-right">Inv Position</th>}
                  {!isReadOnlyInventory && <th className="px-4 py-3 text-right">Valuation</th>}
                  {canManage && <th className="px-4 py-3 text-right">Actions</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredItems.map((it) => (
                  <tr key={it.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3">
                      <span className="font-semibold text-brand-700">{it.item_code}</span>
                      <p className="font-semibold text-slate-900">{it.name}</p>
                      {it.is_low_stock && (
                        <span className="inline-flex items-center gap-1 mt-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-rose-50 text-rose-700 border border-rose-200">
                          <AlertTriangle className="h-3 w-3" /> Low Stock (Reorder ≤ {it.reorder_level})
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">{it.category}<div className="text-[11px] text-slate-400">{it.item_type} • {it.unit_of_measurement}</div></td>
                    {!isReadOnlyInventory && <td className="px-4 py-3 text-right font-medium">{it.on_hand_qty}</td>}
                    {!isReadOnlyInventory && <td className="px-4 py-3 text-right text-amber-700">{it.reserved_qty}</td>}
                    {!isReadOnlyInventory && <td className="px-4 py-3 text-right text-rose-600">{it.quarantine_qty}</td>}
                    <td className="px-4 py-3 text-right font-bold text-emerald-700">{it.available_qty}</td>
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
                    {canManage && (
                      <td className="px-4 py-3 text-right">
                        <button
                          type="button"
                          onClick={() => setViewItem(it)}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-brand-700 hover:bg-brand-50"
                          aria-label={`View ${it.name} details`}
                        >
                          <Eye className="h-3.5 w-3.5" /> View
                        </button>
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
                  <td className="px-4 py-2.5 font-medium">{t.item_name}</td>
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
                <th className="px-4 py-3">Item</th>
                <th className="px-4 py-3">Department / Issued To</th>
                <th className="px-4 py-3 text-right">Qty Issued</th>
                <th className="px-4 py-3 text-right">Returned</th>
                <th className="px-4 py-3">Returnable</th>
                <th className="px-4 py-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {issues.map((is) => (
                <tr key={is.id}>
                  <td className="px-4 py-3 font-semibold text-brand-700">{is.id}</td>
                  <td className="px-4 py-3 font-medium">{is.item_name}</td>
                  <td className="px-4 py-3">{is.department_name} / {is.issued_to_name}</td>
                  <td className="px-4 py-3 text-right font-semibold">{is.quantity}</td>
                  <td className="px-4 py-3 text-right">{is.returned_qty || 0}</td>
                  <td className="px-4 py-3">{is.is_returnable ? 'Yes (Returnable)' : 'Consumable'}</td>
                  <td className="px-4 py-3"><StatusBadge status={is.status} /></td>
                </tr>
              ))}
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
                        <button onClick={() => approveAdjustment(a.id, 'Approved')} className="rounded-lg bg-emerald-600 text-white px-2.5 py-1 text-[11px] font-semibold">Approve</button>
                        <button onClick={() => approveAdjustment(a.id, 'Rejected')} className="rounded-lg bg-rose-600 text-white px-2.5 py-1 text-[11px] font-semibold">Reject</button>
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

      {/* New Item Modal */}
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

      {/* New Item Modal */}
      <Modal open={itemModal} onClose={() => setItemModal(false)} title="Register Item in Master Catalog">
        <form onSubmit={createItem} className="space-y-3 text-xs">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div><label className="block font-semibold mb-1">Item Name *</label><input required value={itemForm.name} onChange={(e) => setItemForm({ ...itemForm, name: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
            <div><label className="block font-semibold mb-1">Category *</label><input required value={itemForm.category} onChange={(e) => setItemForm({ ...itemForm, category: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
            <div><label className="block font-semibold mb-1">Item Type</label>
              <select value={itemForm.item_type} onChange={(e) => setItemForm({ ...itemForm, item_type: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
                <option value="Consumable">Consumable</option><option value="Returnable">Returnable</option><option value="Capital Asset">Capital Asset</option>
              </select>
            </div>
            <div><label className="block font-semibold mb-1">Unit of Measurement *</label><input required value={itemForm.unit_of_measurement} onChange={(e) => setItemForm({ ...itemForm, unit_of_measurement: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" placeholder="e.g., Number of Items, Reams, Kilograms" /></div>
            <div><label className="block font-semibold mb-1">Reorder Level</label><input type="number" value={itemForm.reorder_level} onChange={(e) => setItemForm({ ...itemForm, reorder_level: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
            <div><label className="block font-semibold mb-1">Unit Cost (INR)</label><input type="number" value={itemForm.unit_cost} onChange={(e) => setItemForm({ ...itemForm, unit_cost: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setItemModal(false)} className="rounded-xl border px-4 py-2">Cancel</button>
            <button type="submit" className="rounded-xl bg-brand-600 text-white px-5 py-2 font-semibold">Create Item</button>
          </div>
        </form>
      </Modal>

      {/* Stock Movement Modal */}
      <Modal open={!!txnModal} onClose={() => setTxnModal(null)} title={`Inventory Transaction: ${txnModal?.toUpperCase()}`}>
        <form onSubmit={submitMovement} className="space-y-3 text-xs">
          <div>
            <label className="block font-semibold mb-1">Item *</label>
            <select required value={moveForm.item_id} onChange={(e) => setMoveForm({ ...moveForm, item_id: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
              {items.map((i) => <option key={i.id} value={i.id}>{i.name} ({i.item_code}) — Avail: {i.available_qty}</option>)}
            </select>
          </div>
          {txnModal === 'transfer' ? (
            <div className="grid grid-cols-2 gap-3">
              <div><label className="block font-semibold mb-1">From Store</label><select value={moveForm.from_store_id} onChange={(e) => setMoveForm({ ...moveForm, from_store_id: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">{stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></div>
              <div><label className="block font-semibold mb-1">To Store</label><select value={moveForm.to_store_id} onChange={(e) => setMoveForm({ ...moveForm, to_store_id: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">{stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></div>
            </div>
          ) : (
            <div><label className="block font-semibold mb-1">Store Location</label><select value={moveForm.store_id} onChange={(e) => setMoveForm({ ...moveForm, store_id: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">{stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></div>
          )}
          {txnModal === 'adjust' ? (
            <div><label className="block font-semibold mb-1">Actual Counted Physical Qty *</label><input type="number" step="0.01" required value={moveForm.physical_qty} onChange={(e) => setMoveForm({ ...moveForm, physical_qty: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
          ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div><label className="block font-semibold mb-1">Quantity *</label><input type="number" min="0.01" step="0.01" required value={moveForm.quantity} onChange={(e) => setMoveForm({ ...moveForm, quantity: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
            <div><label className="block font-semibold mb-1">Unit of Measurement</label><input readOnly value={fullUomName(selectedMoveItem?.unit_of_measurement)} className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-slate-600" /></div>
          </div>
          )}
          {txnModal === 'return' && (
            <div className="grid grid-cols-2 gap-3">
              <div><label className="block font-semibold mb-1">Condition</label><select value={moveForm.condition} onChange={(e) => setMoveForm({ ...moveForm, condition: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2"><option value="Good">Good (Restock)</option><option value="Damaged">Damaged (Quarantine)</option></select></div>
              <div><label className="block font-semibold mb-1">Returned By *</label><input required value={moveForm.returned_by} onChange={(e) => setMoveForm({ ...moveForm, returned_by: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
            </div>
          )}
          <div><label className="block font-semibold mb-1">Reason / Remarks *</label><input required value={moveForm.remarks} onChange={(e) => setMoveForm({ ...moveForm, remarks: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" /></div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setTxnModal(null)} className="rounded-xl border px-4 py-2">Cancel</button>
            <button type="submit" className="rounded-xl bg-brand-600 text-white px-5 py-2 font-semibold">Post Transaction</button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
