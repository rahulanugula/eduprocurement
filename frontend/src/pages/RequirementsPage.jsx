import React, { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Eye, PackageCheck, Plus, Search, Upload } from 'lucide-react'
import api, { extractError, formatCurrency } from '../api/client'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../components/ToastProvider'
import Modal from '../components/Modal'
import StatusBadge from '../components/StatusBadge'
import WorkflowTimeline from '../components/WorkflowTimeline'
import { CATALOGUE_TRAY_STORAGE_KEY } from './InventoryPage'

const COUNT_UOMS = new Set(['Nos', 'Ream', 'Box', 'Pack', 'Set', 'Pair', 'Roll', 'Job', 'Ml', 'Gm'])
const ALL_UOMS = ['Nos', 'Ream', 'Box', 'Pack', 'Set', 'Pair', 'Roll', 'Job', 'Kg', 'Litre', 'Metre', 'Ml', 'Gm']
const STATUS_OPTIONS = [
  'Draft', 'Submitted', 'Stock Check', 'Stock Reserved', 'Partially Fulfilled',
  'Issued - Awaiting Acknowledgement', 'Receipt Discrepancy - Under Review',
  'Fulfilled', 'Pending Stock', 'Pending Classification', 'External / Service Pending',
  'Returned for Modification', 'Rejected', 'Cancelled', 'Closed',
]

const defaultDueDate = () => new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10)

const initialRequirementForm = () => ({
  item_id: '', item_name: '', category: 'Stationery & Classroom', item_type: 'Consumable',
  description: '', quantity: 1, unit_of_measurement: 'Nos', purpose: '',
  required_by_date: defaultDueDate(),
  priority: 'Normal', attachments: [],
})

export default function RequirementsPage() {
  const [urlParams, setUrlParams] = useSearchParams()
  const { user, hasRole } = useAuth()
  const { addToast } = useToast()
  const [reqs, setReqs] = useState([])
  const [items, setItems] = useState([])
  const [stores, setStores] = useState([])
  const [issues, setIssues] = useState([])
  const [catalogItemInput, setCatalogItemInput] = useState('')
  const [lineDrafts, setLineDrafts] = useState([])
  const [catalogSearch, setCatalogSearch] = useState('')
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState(urlParams.get('status') || '')
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  const [createOpen, setCreateOpen] = useState(false)
  const [editingReq, setEditingReq] = useState(null)
  const [detailReq, setDetailReq] = useState(null)
  const [stockModal, setStockModal] = useState(null)
  const [stockPreview, setStockPreview] = useState(null)
  const [stockLoading, setStockLoading] = useState(false)
  const [reviewModal, setReviewModal] = useState(null)
  const [cancelModal, setCancelModal] = useState(null)
  const [cancelReason, setCancelReason] = useState('')
  const [shortCloseModal, setShortCloseModal] = useState(null)
  const [shortCloseForm, setShortCloseForm] = useState({ quantity: '', reason: '' })
  const [handoverModal, setHandoverModal] = useState(null)
  const [handoverForm, setHandoverForm] = useState({
    issue_qty: '', handover_condition: 'Good', expected_return_date: '', remarks: '',
  })
  const [releaseModal, setReleaseModal] = useState(null)
  const [releaseForm, setReleaseForm] = useState({ quantity: '', reason: '' })
  const [receiptIssue, setReceiptIssue] = useState(null)
  const [receiptForm, setReceiptForm] = useState({
    received_qty: '', accepted_qty: '', condition: 'Good', discrepancy_type: '', remarks: '',
  })
  const stockPreviewToken = useRef(0)
  const [discrepancyIssue, setDiscrepancyIssue] = useState(null)
  const [discrepancyForm, setDiscrepancyForm] = useState({
    action: 'request_reconfirmation', quantity: '', remarks: '', evidence_ref: '',
  })

  const [form, setForm] = useState(initialRequirementForm)
  const [stockForm, setStockForm] = useState({
    store_id: 'STR-CENTRAL',
    action: 'issue',
    issue_qty: '',
    substitute_item_id: '',
    handover_condition: 'Good',
    expected_return_date: '',
    remarks: '',
  })
  const [reviewForm, setReviewForm] = useState({ decision: 'Approve', reason: '' })
  const [useLineDecisions, setUseLineDecisions] = useState(false)
  const [lineDecisions, setLineDecisions] = useState({})
  const [reviewError, setReviewError] = useState('')
  const [createError, setCreateError] = useState('')
  const createErrorRef = useRef(null)

  const userRoles = user?.roles || (user?.role ? [user.role] : [])
  const isPureRequester = userRoles.length > 0 && userRoles.every((r) => r === 'Requester')
  const canReview = !isPureRequester && hasRole('Department Head (HOD)', 'Principal', 'Management/Admin', 'System Administrator')
  const canStockCheck = !isPureRequester && hasRole('Store Manager', 'System Administrator', 'Management/Admin')
  const canResolveDiscrepancy = !isPureRequester && hasRole('Management/Admin', 'Principal', 'System Administrator')
  const canRaiseRequirement = !hasRole('Store Manager') || isPureRequester

  const resetRequirementEditor = () => {
    setEditingReq(null)
    setLineDrafts([])
    setCatalogItemInput('')
    setCatalogSearch('')
    setCreateError('')
    setForm(initialRequirementForm())
  }

  const closeRequirementEditor = () => {
    const dirty = Boolean(
      editingReq || lineDrafts.length || form.item_id || form.item_name.trim()
      || form.description.trim() || form.purpose.trim() || form.attachments.length
    )
    if (dirty && !window.confirm('Discard these unsaved requirement changes?')) return
    setCreateOpen(false)
    resetRequirementEditor()
  }

  const loadData = async () => {
    setLoading(true)
    setLoadError('')
    try {
      const [rRes, iRes, sRes, issueRes] = await Promise.all([
        api.get('/requirements'),
        api.get('/inventory/items'),
        isPureRequester ? Promise.resolve({ data: [] }) : api.get('/inventory/stores'),
        isPureRequester || hasRole('Store Manager', 'Principal', 'Management/Admin', 'System Administrator')
          ? api.get('/inventory/issues') : Promise.resolve({ data: [] }),
      ])
      setReqs(rRes.data || [])
      setItems(iRes.data || [])
      setStores(sRes.data || [])
      setIssues(issueRes.data || [])
    } catch (err) {
      const message = extractError(err)
      setLoadError(message)
      addToast(message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [])

  useEffect(() => {
    setStatusFilter(urlParams.get('status') || '')
  }, [urlParams])

  // Open exact issue modal when ?issue_id=ISS-... is present
  useEffect(() => {
    const requestedIssueId = urlParams.get('issue_id')
    if (!requestedIssueId || issues.length === 0) return
    const targetIssue = issues.find((i) => i.id === requestedIssueId)
    if (targetIssue && (targetIssue.receipt_status === 'Awaiting Acknowledgement' || Number(targetIssue.pending_ack_qty || 0) > 0)) {
      setReceiptIssue(targetIssue)
      setReceiptForm({
        received_qty: String(targetIssue.pending_ack_qty || targetIssue.quantity),
        accepted_qty: String(targetIssue.pending_ack_qty || targetIssue.quantity),
        condition: 'Good',
        discrepancy_type: '',
        remarks: '',
      })
    } else if (targetIssue && targetIssue.receipt_status === 'Discrepancy - Under Review' && (canStockCheck || canResolveDiscrepancy)) {
      setDiscrepancyIssue(targetIssue)
    }
    const next = new URLSearchParams(urlParams)
    next.delete('issue_id')
    setUrlParams(next, { replace: true })
  }, [urlParams, issues])

  // Open blank create modal when ?create=1
  useEffect(() => {
    if (urlParams.get('create') === '1' && !urlParams.get('item_id')) {
      resetRequirementEditor()
      setCreateOpen(true)
      const next = new URLSearchParams(urlParams)
      next.delete('create')
      setUrlParams(next, { replace: true })
    }
  }, [urlParams])

  // Consume multi-line tray from Item Catalogue (?from_tray=1)
  useEffect(() => {
    if (urlParams.get('from_tray') !== '1') return
    try {
      const raw = sessionStorage.getItem(CATALOGUE_TRAY_STORAGE_KEY)
      const saved = raw ? JSON.parse(raw) : []
      if (saved.length > 0) {
        setEditingReq(null)
        setForm(initialRequirementForm())
        setCatalogItemInput('')
        setLineDrafts(saved)
        setCreateOpen(true)
        sessionStorage.removeItem(CATALOGUE_TRAY_STORAGE_KEY)
      }
    } catch {}
    const next = new URLSearchParams(urlParams)
    next.delete('from_tray')
    setUrlParams(next, { replace: true })
  }, [urlParams])

  // Legacy single-item link (?item_id=...)
  useEffect(() => {
    const requestedItemId = urlParams.get('item_id')
    if (!requestedItemId || items.length === 0) return
    const selected = items.find((item) => item.id === requestedItemId)
    if (selected) {
      setEditingReq(null)
      setLineDrafts([])
      setForm({
        ...initialRequirementForm(), item_id: selected.id, item_name: selected.name,
        category: selected.category, item_type: selected.item_type,
        unit_of_measurement: selected.unit_of_measurement,
      })
      setCatalogItemInput(`${selected.name} (${selected.item_code})`)
      setCreateOpen(true)
    } else {
      addToast('That catalogue item is no longer available.', 'error')
    }
    const next = new URLSearchParams(urlParams)
    next.delete('item_id')
    next.delete('create')
    setUrlParams(next, { replace: true })
  }, [urlParams, items])

  const handleItemSelect = (itemId) => {
    const found = items.find((i) => i.id === itemId)
    if (found) {
      setForm((f) => ({
        ...f,
        item_id: found.id,
        item_name: found.name,
        category: found.category,
        item_type: found.item_type,
        unit_of_measurement: found.unit_of_measurement,
      }))
      setCatalogItemInput(`${found.name} (${found.item_code})`)
    } else {
      setForm((f) => ({ ...f, item_id: '' }))
      setCatalogItemInput('')
    }
  }

  const handleFileUpload = async (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    const fd = new FormData()
    fd.append('file', file)
    try {
      const res = await api.post('/admin/uploads', fd)
      setForm((f) => ({ ...f, attachments: [...f.attachments, res.data] }))
      addToast(`Uploaded ${res.data.filename}`, 'success')
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const downloadAttachment = async (file) => {
    try {
      const response = await api.get(file.url, { baseURL: '', responseType: 'blob' })
      const blobUrl = URL.createObjectURL(response.data)
      const link = document.createElement('a')
      link.href = blobUrl
      link.download = file.filename || 'attachment'
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000)
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const toggleCatalogItemInDrafts = (item) => {
    setLineDrafts((old) => {
      const exists = old.some((line) => line.item_id === item.id)
      if (exists) {
        return old.filter((line) => line.item_id !== item.id)
      }
      return [
        ...old,
        {
          item_id: item.id,
          item_name: item.name,
          category: item.category,
          item_type: item.item_type,
          description: '',
          quantity: 1,
          unit_of_measurement: item.unit_of_measurement || 'Nos',
        },
      ]
    })
  }

  const updateDraftLine = (index, patch) => {
    setLineDrafts((old) => old.map((line, i) => (i === index ? { ...line, ...patch } : line)))
  }

  const addCurrentLineToDrafts = () => {
    if (!form.item_name.trim()) {
      addToast('Enter or select an item before adding a line.', 'error')
      return
    }
    setLineDrafts((old) => [
      ...old,
      {
        item_id: form.item_id || null,
        item_name: form.item_name,
        category: form.category,
        item_type: form.item_type,
        description: form.description,
        quantity: form.quantity,
        unit_of_measurement: form.unit_of_measurement,
      },
    ])
    setForm((old) => ({ ...old, item_id: '', item_name: '', description: '', quantity: 1, unit_of_measurement: 'Nos' }))
    setCatalogItemInput('')
  }

  const saveRequirement = async (submitImmediately) => {
    if (submitting) return
    setCreateError('')
    const currentLine = {
      item_id: form.item_id || null,
      item_name: form.item_name,
      category: form.category,
      item_type: form.item_type,
      description: form.description,
      quantity: form.quantity,
      unit_of_measurement: form.unit_of_measurement,
    }
    const lines = [...lineDrafts, ...(currentLine.item_name.trim() ? [currentLine] : [])]
    if (!lines.length) {
      const msg = 'Add at least one item line before saving or submitting.'
      setCreateError(msg)
      addToast(msg, 'error')
      setTimeout(() => createErrorRef.current?.focus(), 0)
      return
    }
    setSubmitting(true)
    try {
      const requestBody = {
        ...form,
        submit_immediately: submitImmediately,
        expected_revision: editingReq?.revision,
        lines,
      }
      if (editingReq) {
        await api.put(`/requirements/${editingReq.id}`, requestBody)
        if (submitImmediately) {
          await api.put(`/requirements/${editingReq.id}/submit`)
        }
      } else {
        await api.post('/requirements', requestBody)
      }
      addToast(
        submitImmediately ? 'Requirement submitted for review' : 'Requirement saved as draft',
        'success'
      )
      setCreateOpen(false)
      resetRequirementEditor()
      loadData()
    } catch (err) {
      const msg = extractError(err)
      setCreateError(msg)
      addToast(msg, 'error')
      setTimeout(() => createErrorRef.current?.focus(), 0)
    } finally {
      setSubmitting(false)
    }
  }

  const openEditRequirement = (req) => {
    const existingLines = req.lines?.length ? req.lines : [{
      id: `${req.id}-L001`,
      item_id: req.item_id || null, item_name: req.item_name, category: req.category,
      item_type: req.item_type, description: req.description || '', quantity: req.quantity,
      unit_of_measurement: req.unit_of_measurement,
    }]
    setEditingReq(req)
    setLineDrafts(existingLines.map((line) => ({ ...line })))
    setForm({
      ...initialRequirementForm(),
      purpose: req.purpose || '',
      required_by_date: req.required_by_date || defaultDueDate(),
      priority: req.priority || 'Normal',
      attachments: req.attachments || [],
    })
    setCatalogItemInput('')
    setCreateOpen(true)
  }

  const submitExistingRequirement = async (req) => {
    try {
      await api.put(`/requirements/${req.id}/submit?expected_revision=${req.revision || 1}`)
      addToast('Requirement submitted for review', 'success')
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const submitCancel = async (e) => {
    e.preventDefault()
    try {
      await api.post(`/requirements/${cancelModal.id}/cancel`, {
        reason: cancelReason,
        expected_revision: cancelModal.revision,
      })
      addToast(`Requirement ${cancelModal.id} cancelled`, 'success')
      setCancelModal(null)
      setCancelReason('')
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const submitShortClose = async (e) => {
    e.preventDefault()
    try {
      await api.post(`/requirements/${shortCloseModal.req.id}/short-close`, {
        line_id: shortCloseModal.line?.id,
        quantity: shortCloseForm.quantity === '' ? null : shortCloseForm.quantity,
        reason: shortCloseForm.reason,
        expected_revision: shortCloseModal.req.revision,
      })
      addToast('Remaining unissued demand short-closed', 'success')
      setShortCloseModal(null)
      setShortCloseForm({ quantity: '', reason: '' })
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const openStockCheck = async (req, line = null) => {
    const token = ++stockPreviewToken.current
    setStockModal({ ...req, selectedLine: line })
    setStockPreview(null)
    setStockLoading(true)
    try {
      const suffix = line?.id ? `?line_id=${encodeURIComponent(line.id)}` : ''
      const res = await api.get(`/requirements/${req.id}/stock-availability${suffix}`)
      if (token !== stockPreviewToken.current) return
      setStockPreview(res.data)
      const firstStore = res.data.store_breakdown?.[0]?.store_id || stores[0]?.id || 'STR-CENTRAL'
      setStockForm({
        store_id: firstStore,
        action: 'issue',
        issue_qty: '',
        substitute_item_id: '',
        handover_condition: 'Good',
        expected_return_date: '',
        remarks: '',
      })
    } catch (err) {
      if (token === stockPreviewToken.current) addToast(extractError(err), 'error')
    } finally {
      if (token === stockPreviewToken.current) setStockLoading(false)
    }
  }

  const refreshStorePreview = async (storeId) => {
    if (!stockModal) return
    const token = ++stockPreviewToken.current
    setStockPreview(null)
    setStockLoading(true)
    const params = new URLSearchParams({ store_id: storeId })
    if (stockModal.selectedLine?.id) params.set('line_id', stockModal.selectedLine.id)
    try {
      const response = await api.get(`/requirements/${stockModal.id}/stock-availability?${params}`)
      if (token === stockPreviewToken.current) setStockPreview(response.data)
    } catch (err) {
      if (token === stockPreviewToken.current) addToast(extractError(err), 'error')
    } finally {
      if (token === stockPreviewToken.current) setStockLoading(false)
    }
  }

  const executeStockCheck = async (e) => {
    e.preventDefault()
    if (!stockPreview || stockLoading) return
    try {
      const payload = {
        store_id: stockForm.store_id,
        line_id: stockModal.selectedLine?.id,
        action: stockForm.action,
        issue_qty: stockForm.action === 'propose_substitute' ? null : stockForm.issue_qty,
        substitute_item_id: stockForm.substitute_item_id || null,
        handover_condition: stockForm.handover_condition,
        expected_return_date: stockForm.expected_return_date || null,
        remarks: stockForm.remarks,
      }
      const res = await api.post(`/requirements/${stockModal.id}/stock-check`, payload)
      addToast(`Stock action updated: ${res.data.status}`, 'success')
      setStockModal(null)
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const submitHandover = async (e) => {
    e.preventDefault()
    try {
      await api.post(`/requirements/${handoverModal.req.id}/issue-reserved`, {
        line_id: handoverModal.line?.id,
        issue_qty: handoverForm.issue_qty || null,
        handover_condition: handoverForm.handover_condition,
        expected_return_date: handoverForm.expected_return_date || null,
        remarks: handoverForm.remarks,
      })
      addToast('Reserved stock handed over — awaiting recipient confirmation', 'success')
      setHandoverModal(null)
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const submitReleaseReservation = async (e) => {
    e.preventDefault()
    try {
      await api.post(`/requirements/${releaseModal.req.id}/release-reservation`, {
        line_id: releaseModal.line?.id,
        quantity: releaseForm.quantity || null,
        reason: releaseForm.reason,
      })
      addToast('Reservation released', 'success')
      setReleaseModal(null)
      setReleaseForm({ quantity: '', reason: '' })
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const handleReviewSubmit = async (e) => {
    e.preventDefault()
    setReviewError('')
    try {
      const payload = {
        decision: reviewForm.decision,
        reason: reviewForm.reason,
        expected_revision: reviewModal.revision,
      }
      if (useLineDecisions && reviewModal?.lines?.length > 0) {
        payload.line_decisions = reviewModal.lines.map((line) => {
          const entry = lineDecisions[line.id] || { decision: 'Approve', approved_qty: line.quantity, reason: '' }
          return {
            line_id: line.id,
            decision: entry.decision,
            approved_qty: entry.decision === 'Approve' ? (entry.approved_qty === '' ? null : entry.approved_qty) : null,
            reason: entry.reason || '',
          }
        })
      }
      const res = await api.put(`/requirements/${reviewModal.id}/review`, payload)
      addToast(`Requirement ${res.data.id} → ${res.data.status}`, 'success')
      setReviewModal(null)
      setUseLineDecisions(false)
      setLineDecisions({})
      loadData()
    } catch (err) {
      const msg = extractError(err)
      setReviewError(msg)
      addToast(msg, 'error')
    }
  }

  const handleSubstituteDecision = async (reqId, accepted) => {
    try {
      await api.put(`/requirements/${reqId}/substitute-decision`, {
        accepted,
        remarks: accepted ? 'Requester accepted substitute item' : 'Requester declined substitute',
      })
      addToast(accepted ? 'Substitute accepted' : 'Substitute declined', 'info')
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const submitReceipt = async (e) => {
    e.preventDefault()
    try {
      await api.post(`/requirements/issues/${receiptIssue.id}/receipt`, {
        received_qty: receiptForm.received_qty,
        accepted_qty: receiptForm.accepted_qty === '' ? null : receiptForm.accepted_qty,
        condition: receiptForm.condition,
        discrepancy_type: receiptForm.discrepancy_type || null,
        remarks: receiptForm.remarks,
      })
      addToast('Receipt report recorded', 'success')
      setReceiptIssue(null)
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const submitDiscrepancyAction = async (e) => {
    e.preventDefault()
    try {
      await api.put(`/requirements/issues/${discrepancyIssue.id}/discrepancy`, {
        action: discrepancyForm.action,
        quantity: discrepancyForm.action === 'resolve_corrective_reversal' && discrepancyForm.quantity !== '' ? discrepancyForm.quantity : null,
        remarks: discrepancyForm.remarks,
        evidence_ref: discrepancyForm.evidence_ref,
      })
      addToast('Discrepancy review recorded', 'success')
      setDiscrepancyIssue(null)
      setDiscrepancyForm({ action: 'request_reconfirmation', quantity: '', remarks: '', evidence_ref: '' })
      loadData()
    } catch (err) {
      addToast(extractError(err), 'error')
    }
  }

  const selectedStockLine = stockModal?.selectedLine || stockModal
  const originalStockItem = items.find((item) => item.id === selectedStockLine?.item_id)
  const eligibleSubstitutes = items.filter(
    (item) => item.available_qty > 0 && (originalStockItem?.approved_substitute_item_ids || []).includes(item.id)
  )

  const filtered = reqs.filter((r) => {
    if (statusFilter && r.status !== statusFilter) return false
    if (urlParams.get('review') === 'pending' && !['Submitted', 'Under Review'].includes(r.status)) return false
    if (urlParams.get('collection') === 'ready' && r.status !== 'Stock Reserved' && !(r.lines || []).some((line) => Number(line.reserved_qty || 0) > 0)) return false
    const receiptFilter = urlParams.get('receipt')
    if (receiptFilter === 'pending' && !issues.some((issue) => issue.reference_id === r.id && issue.receipt_status === 'Awaiting Acknowledgement')) return false
    if (receiptFilter === 'disputed' && !issues.some((issue) => issue.reference_id === r.id && issue.receipt_status === 'Discrepancy - Under Review')) return false
    if (search.trim()) {
      const s = search.trim().toLowerCase()
      return (
        r.id.toLowerCase().includes(s)
        || r.item_name.toLowerCase().includes(s)
        || (r.lines || []).some((line) => String(line.item_name || '').toLowerCase().includes(s))
        || r.department_name.toLowerCase().includes(s)
        || r.requester_name.toLowerCase().includes(s)
      )
    }
    return true
  })

  const activeFormIsCount = COUNT_UOMS.has(form.unit_of_measurement)

  return (
    <div className="space-y-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">
            {isPureRequester ? 'My Requirements' : 'Requirement Management & Stock-First Check'}
          </h2>
          <p className="text-xs text-slate-500">
            {isPureRequester
              ? 'Raise single or multi-item requests, track approval and collection, and confirm physical receipt.'
              : 'Approved requirements route cleanly by item type. Issued stock requires independent recipient confirmation.'}
          </p>
        </div>
        {canRaiseRequirement && (
          <button
            type="button"
            onClick={() => { resetRequirementEditor(); setCreateOpen(true) }}
            className="inline-flex items-center gap-2 rounded-xl bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold px-4 py-2.5 shadow-sm transition"
          >
            <Plus className="h-4 w-4" /> Raise Requirement
          </button>
        )}
      </div>

      {/* Filters */}
      <div className="flex flex-wrap gap-3 bg-white p-3.5 rounded-2xl border border-slate-200">
        <div className="relative flex-1 min-w-[220px]">
          <label htmlFor="req-search" className="sr-only">Search requirements</label>
          <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
          <input
            id="req-search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search REQ ID, item, department, requester..."
            className="w-full rounded-xl border border-slate-200 pl-9 pr-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-brand-500"
          />
        </div>
        <div>
          <label htmlFor="req-status-filter" className="sr-only">Filter by status</label>
          <select
            id="req-status-filter"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-xl border border-slate-200 px-3 py-2 text-xs bg-white"
          >
            <option value="">All Statuses</option>
            {STATUS_OPTIONS.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </div>
      </div>

      {/* Table */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden shadow-xs">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 font-semibold">
              <tr>
                <th className="px-4 py-3">Req ID</th>
                <th className="px-4 py-3">Items & Type</th>
                <th className="px-4 py-3">Department / Requester</th>
                <th className="px-4 py-3 text-right">Req (R)</th>
                <th className="px-4 py-3 text-right">Reserved (Q)</th>
                <th className="px-4 py-3 text-right">Issued (I)</th>
                <th className="px-4 py-3 text-right">Ack (K)</th>
                <th className="px-4 py-3 text-right">Unissued (O)</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr><td colSpan={10} className="p-8 text-center text-slate-400">Loading requirements...</td></tr>
              ) : loadError ? (
                <tr><td colSpan={10} className="p-8 text-center text-rose-700">{loadError} <button type="button" onClick={loadData} className="ml-2 underline">Try again</button></td></tr>
              ) : filtered.length === 0 ? (
                <tr><td colSpan={10} className="p-8 text-center text-slate-400">No requirements match your filters.</td></tr>
              ) : (
                filtered.map((r) => {
                  const canCancelReq = (r.requester_id === user?.id || canReview)
                    && !['Cancelled', 'Rejected', 'Closed'].includes(r.status)
                    && Number(r.issued_qty || 0) === 0
                  const pendingIssuesForReq = issues.filter(
                    (issue) => issue.reference_id === r.id
                      && issue.receipt_status === 'Awaiting Acknowledgement'
                      && (issue.alternate_recipient_id || issue.issued_to_id || r.requester_id) === user?.id
                  )
                  const disputedIssuesForReq = issues.filter(
                    (issue) => issue.reference_id === r.id && issue.receipt_status === 'Discrepancy - Under Review'
                  )
                  return (
                    <tr key={r.id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-3 font-semibold text-brand-700 whitespace-nowrap">
                        {r.id}
                        <div className="text-[10px] text-slate-400 font-normal">Due: {r.required_by_date || '—'} · Rev {r.revision || 1}</div>
                      </td>
                      <td className="px-4 py-3">
                        {(r.lines?.length ? r.lines : [{ item_name: r.item_name, quantity: r.quantity, unit_of_measurement: r.unit_of_measurement, category: r.category, item_type: r.item_type, status: r.status }]).map((line, index) => (
                          <div key={line.id || index} className="mb-1">
                            <p className="font-semibold text-slate-900">{line.item_name} · {line.quantity} {line.unit_of_measurement}</p>
                            <p className="text-[11px] text-slate-500">{line.category} · {line.item_type} · {line.status}</p>
                          </div>
                        ))}
                        {r.substitute_proposal?.status === 'Pending Requester Acceptance' && (
                          <div className="mt-1 rounded-lg bg-amber-50 border border-amber-200 p-1.5 text-[11px] text-amber-900">
                            Substitute proposed: <strong>{r.substitute_proposal.substitute_item_name}</strong>
                            <div className="flex gap-2 mt-1">
                              <button type="button" onClick={() => handleSubstituteDecision(r.id, true)} className="text-emerald-700 font-bold hover:underline">Accept</button>
                              <button type="button" onClick={() => handleSubstituteDecision(r.id, false)} className="text-rose-700 font-bold hover:underline">Decline</button>
                            </div>
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <p className="font-medium text-slate-800">{r.department_name}</p>
                        <p className="text-[11px] text-slate-500">{r.requester_name}</p>
                      </td>
                      <td className="px-4 py-3 text-right font-medium">
                        {r.has_mixed_uoms ? (
                          <span className="text-[11px] text-slate-600">{r.line_count || r.lines?.length || 1} lines</span>
                        ) : (
                          `${r.quantity}${r.unit_of_measurement ? ` ${r.unit_of_measurement}` : ''}`
                        )}
                      </td>
                      <td className="px-4 py-3 text-right text-indigo-700">
                        {r.has_mixed_uoms ? '—' : (r.reserved_qty || 0)}
                      </td>
                      <td className="px-4 py-3 text-right text-emerald-700 font-medium">
                        {r.has_mixed_uoms ? '—' : (r.issued_qty || 0)}
                      </td>
                      <td className="px-4 py-3 text-right text-teal-700">
                        {r.has_mixed_uoms ? '—' : (r.acknowledged_qty || 0)}
                      </td>
                      <td className="px-4 py-3 text-right font-semibold text-violet-700">
                        {r.has_mixed_uoms ? '—' : (r.outstanding_qty ?? 0)}
                      </td>
                      <td className="px-4 py-3"><StatusBadge status={r.status} /></td>
                      <td className="px-4 py-3 text-right">
                        <div className="flex flex-wrap items-center justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => setDetailReq(r)}
                            className="rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-100"
                            aria-label={`View details for ${r.id}`}
                          >
                            <Eye className="h-3.5 w-3.5" />
                          </button>
                          {['Draft', 'Returned for Modification'].includes(r.status) && r.requester_id === user?.id && (
                            <button type="button" onClick={() => openEditRequirement(r)} className="rounded-lg border border-slate-200 px-2.5 py-1 text-[11px] font-semibold text-slate-700">
                              Edit
                            </button>
                          )}
                          {['Draft', 'Returned for Modification'].includes(r.status) && r.requester_id === user?.id && (
                            <button type="button" onClick={() => submitExistingRequirement(r)} className="rounded-lg bg-sky-600 px-2.5 py-1 text-[11px] font-semibold text-white">
                              Submit
                            </button>
                          )}
                          {canCancelReq && (
                            <button type="button" onClick={() => { setCancelModal(r); setCancelReason('') }} className="rounded-lg border border-rose-200 px-2 py-1 text-[11px] font-semibold text-rose-700 hover:bg-rose-50">
                              Cancel
                            </button>
                          )}
                          {canReview && (r.status === 'Submitted' || r.status === 'Under Review') && (
                            <button
                              type="button"
                              onClick={() => {
                                setReviewModal(r)
                                setReviewForm({ decision: 'Approve', reason: '' })
                                setReviewError('')
                                setUseLineDecisions(false)
                                const initialMap = {}
                                ;(r.lines || []).forEach((l) => {
                                  initialMap[l.id] = { decision: 'Approve', approved_qty: String(l.quantity), reason: '' }
                                })
                                setLineDecisions(initialMap)
                              }}
                              className="rounded-lg bg-emerald-600 text-white px-2.5 py-1 text-[11px] font-semibold hover:bg-emerald-700"
                            >
                              Review
                            </button>
                          )}
                          {canReview && (Number(r.outstanding_qty || 0) - Number(r.reserved_qty || 0)) > 0 && ['Partially Fulfilled', 'Pending Stock', 'Stock Check'].includes(r.status) && (
                            <button
                              type="button"
                              onClick={() => {
                                const targetLine = (r.lines || []).find((l) => (Number(l.outstanding_qty || 0) - Number(l.reserved_qty || 0)) > 0) || null
                                setShortCloseModal({ req: r, line: targetLine })
                                setShortCloseForm({ quantity: '', reason: '' })
                              }}
                              className="rounded-lg border border-slate-300 px-2 py-1 text-[10px] font-semibold text-slate-700 hover:bg-slate-50"
                            >
                              Short-Close
                            </button>
                          )}
                          {canStockCheck && (r.lines?.length ? r.lines.map((line) => (
                            <React.Fragment key={line.id}>
                              {['Stock Check', 'Pending Stock', 'Partially Fulfilled'].includes(line.status) && line.item_type !== 'Service' && (Number(line.outstanding_qty || 0) - Number(line.reserved_qty || 0)) > 0 && (
                                <button type="button" onClick={() => openStockCheck(r, line)} className="rounded-lg bg-amber-600 px-2 py-1 text-[10px] font-semibold text-white">
                                  Check {line.item_name.slice(0, 14)}
                                </button>
                              )}
                              {Number(line.reserved_qty || 0) > 0 && (
                                <>
                                  <button type="button" onClick={() => { setHandoverModal({ req: r, line }); setHandoverForm({ issue_qty: String(line.reserved_qty), handover_condition: 'Good', expected_return_date: '', remarks: '' }) }} className="rounded-lg bg-indigo-600 px-2 py-1 text-[10px] font-semibold text-white">
                                    Handover
                                  </button>
                                  <button type="button" onClick={() => { setReleaseModal({ req: r, line }); setReleaseForm({ quantity: String(line.reserved_qty), reason: '' }) }} className="rounded-lg border border-indigo-200 px-2 py-1 text-[10px] font-semibold text-indigo-700">
                                    Release
                                  </button>
                                </>
                              )}
                            </React.Fragment>
                          )) : (
                            <>
                              {(r.status === 'Stock Check' || r.status === 'Approved' || r.status === 'Partially Fulfilled' || r.status === 'Pending Stock') && r.item_type !== 'Service' && (
                                <button type="button" onClick={() => openStockCheck(r)} className="inline-flex items-center gap-1 rounded-lg bg-amber-600 text-white px-2.5 py-1 text-[11px] font-semibold">
                                  <PackageCheck className="h-3.5 w-3.5" /> Stock Check
                                </button>
                              )}
                              {Number(r.reserved_qty || 0) > 0 && (
                                <>
                                  <button type="button" onClick={() => { setHandoverModal({ req: r, line: null }); setHandoverForm({ issue_qty: String(r.reserved_qty), handover_condition: 'Good', expected_return_date: '', remarks: '' }) }} className="rounded-lg bg-indigo-600 text-white px-2.5 py-1 text-[11px] font-semibold">
                                    Handover Reserved
                                  </button>
                                  <button type="button" onClick={() => { setReleaseModal({ req: r, line: null }); setReleaseForm({ quantity: String(r.reserved_qty), reason: '' }) }} className="rounded-lg border border-indigo-200 px-2 py-1 text-[11px] font-semibold text-indigo-700">
                                    Release
                                  </button>
                                </>
                              )}
                            </>
                          ))}
                          {pendingIssuesForReq.map((issue) => {
                            const pendingQty = issue.pending_ack_qty || issue.quantity
                            const label = `Confirm Receipt · ${issue.id} · ${issue.item_name} (${pendingQty} ${issue.unit_of_measurement})`
                            return (
                              <button
                                type="button"
                                key={issue.id}
                                aria-label={label}
                                onClick={() => {
                                  setReceiptIssue(issue)
                                  setReceiptForm({
                                    received_qty: String(pendingQty),
                                    accepted_qty: String(pendingQty),
                                    condition: 'Good',
                                    discrepancy_type: '',
                                    remarks: '',
                                  })
                                }}
                                className="rounded-lg bg-teal-600 text-white px-2.5 py-1 text-[11px] font-semibold"
                              >
                                Confirm Receipt ({issue.id} · {issue.item_name} · {pendingQty} {issue.unit_of_measurement})
                              </button>
                            )
                          })}
                          {(canStockCheck || canResolveDiscrepancy) && disputedIssuesForReq.map((issue) => (
                            <button
                              type="button"
                              key={issue.id}
                              onClick={() => {
                                setDiscrepancyIssue(issue)
                                setDiscrepancyForm({
                                  action: 'request_reconfirmation',
                                  quantity: String(issue.disputed_qty || ''),
                                  remarks: '',
                                  evidence_ref: '',
                                })
                              }}
                              className="rounded-lg bg-rose-700 px-2.5 py-1 text-[11px] font-semibold text-white"
                            >
                              Review Discrepancy
                            </button>
                          ))}
                        </div>
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Create / Edit Multi-line Requirement Modal */}
      <Modal
        open={createOpen}
        onClose={closeRequirementEditor}
        title={editingReq ? `Edit Requirement ${editingReq.id}` : 'Raise a Requirement'}
        subtitle="Check one or more catalogue items or add custom items under a single requirement number."
        maxWidth="max-w-4xl"
      >
        <div className="space-y-4 text-xs">
          {createError && (
            <div
              ref={createErrorRef}
              tabIndex={-1}
              role="alert"
              className="rounded-xl border border-rose-300 bg-rose-50 px-3 py-2 text-rose-800 outline-none focus:ring-2 focus:ring-rose-400"
            >
              {createError}
            </div>
          )}
          {/* Multi-select Catalogue Picker */}
          <div className="rounded-xl border border-slate-200 bg-white p-3 space-y-2.5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <label htmlFor="req-catalog-multiselect-search" className="font-semibold text-slate-800">
                1. Select Catalogue Items (check multiple)
              </label>
              <input
                id="req-catalog-multiselect-search"
                value={catalogSearch}
                onChange={(e) => setCatalogSearch(e.target.value)}
                placeholder="Search by name, code, or category..."
                className="w-full sm:w-64 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              />
            </div>
            <div className="max-h-44 overflow-y-auto divide-y divide-slate-100 rounded-lg border border-slate-200">
              {items.filter((it) => {
                const term = catalogSearch.trim().toLowerCase()
                if (!term) return true
                return (
                  String(it.name || '').toLowerCase().includes(term)
                  || String(it.item_code || '').toLowerCase().includes(term)
                  || String(it.category || '').toLowerCase().includes(term)
                )
              }).map((it) => {
                const checked = lineDrafts.some((line) => line.item_id === it.id)
                return (
                  <label
                    key={it.id}
                    className={`flex items-center justify-between gap-3 px-3 py-2 cursor-pointer transition ${
                      checked ? 'bg-brand-50/70' : 'hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleCatalogItemInDrafts(it)}
                        className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500"
                      />
                      <div className="min-w-0">
                        <p className="font-semibold text-slate-900 truncate">
                          {it.name} <span className="font-normal text-slate-400">({it.item_code})</span>
                        </p>
                        <p className="text-[11px] text-slate-500">
                          {it.category} · {it.unit_of_measurement}
                          {it.availability ? ` · ${it.availability}` : ''}
                        </p>
                      </div>
                    </div>
                    <span className={`shrink-0 text-[11px] font-semibold ${checked ? 'text-brand-700' : 'text-slate-400'}`}>
                      {checked ? 'Selected' : 'Select'}
                    </span>
                  </label>
                )
              })}
              {items.length === 0 && (
                <p className="p-3 text-center text-slate-400">No catalogue items loaded.</p>
              )}
            </div>
          </div>

          {/* Selected Lines Table (inline qty + notes edit) */}
          {lineDrafts.length > 0 && (
            <div className="space-y-2 rounded-xl bg-slate-50 border border-slate-200 p-3">
              <p className="font-semibold text-slate-800">Selected Items ({lineDrafts.length})</p>
              <div className="space-y-2">
                {lineDrafts.map((line, index) => {
                  const isCount = COUNT_UOMS.has(line.unit_of_measurement)
                  const step = isCount ? '1' : '0.001'
                  return (
                    <div
                      key={line.id || `${line.item_id || 'custom'}-${index}`}
                      className="grid grid-cols-1 sm:grid-cols-12 items-center gap-2 rounded-lg bg-white border border-slate-200 px-3 py-2"
                    >
                      <div className="sm:col-span-5 min-w-0">
                        <p className="font-semibold text-slate-900 truncate">{line.item_name}</p>
                        <p className="text-[11px] text-slate-500">
                          {line.item_id ? 'Catalogue' : 'Custom'} · {line.unit_of_measurement}
                        </p>
                      </div>
                      <div className="sm:col-span-2 flex items-center gap-1">
                        <input
                          type="number"
                          aria-label={`Quantity for ${line.item_name}`}
                          min={step}
                          step={step}
                          value={line.quantity}
                          onChange={(e) => updateDraftLine(index, { quantity: e.target.value })}
                          className="w-full rounded-lg border border-slate-300 px-2 py-1 text-right"
                        />
                      </div>
                      <div className="sm:col-span-4">
                        <input
                          type="text"
                          aria-label={`Notes for ${line.item_name}`}
                          value={line.description || ''}
                          onChange={(e) => updateDraftLine(index, { description: e.target.value })}
                          placeholder="Specification / notes (optional)"
                          className="w-full rounded-lg border border-slate-300 px-2 py-1"
                        />
                      </div>
                      <div className="sm:col-span-1 text-right">
                        <button
                          type="button"
                          aria-label={`Remove ${line.item_name}`}
                          onClick={() => setLineDrafts((old) => old.filter((_, i) => i !== index))}
                          className="text-rose-600 font-semibold hover:underline"
                        >
                          Remove
                        </button>
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          {/* Custom / Unlisted Item Adder */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 rounded-xl border border-dashed border-slate-300 p-3">
            <p className="sm:col-span-2 font-semibold text-slate-700">2. Add a Custom / Unlisted Item or Service (optional)</p>
            <div>
              <label htmlFor="req-catalog-input" className="block font-semibold text-slate-700 mb-1">Or Find by Code/Name</label>
              <input
                id="req-catalog-input"
                list="requirement-catalog-items"
                value={catalogItemInput}
                onChange={(e) => {
                  const value = e.target.value
                  setCatalogItemInput(value)
                  const found = items.find((it) => `${it.name} (${it.item_code})` === value)
                  if (found) handleItemSelect(found.id)
                  else {
                    setForm((f) => (f.item_id
                      ? { ...f, item_id: '', item_name: '', category: 'Stationery & Classroom', item_type: 'Consumable', unit_of_measurement: 'Nos' }
                      : f))
                  }
                }}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
                placeholder="Leave blank to enter a custom item"
              />
              <datalist id="requirement-catalog-items">
                {items.map((it) => (
                  <option key={it.id} value={`${it.name} (${it.item_code})`} />
                ))}
              </datalist>
            </div>
            <div>
              <label htmlFor="req-item-name" className="block font-semibold text-slate-700 mb-1">Custom Item / Service Name</label>
              <input
                id="req-item-name"
                readOnly={Boolean(form.item_id)}
                value={form.item_name}
                onChange={(e) => setForm({ ...form, item_name: e.target.value })}
                className={`w-full rounded-xl border border-slate-300 px-3 py-2 ${form.item_id ? 'bg-slate-50 text-slate-600' : ''}`}
                placeholder="e.g., Drawing Sheets A3"
              />
            </div>
            <div>
              <label htmlFor="req-qty" className="block font-semibold text-slate-700 mb-1">Quantity *</label>
              <input
                id="req-qty"
                type="number"
                min={activeFormIsCount ? '1' : '0.001'}
                step={activeFormIsCount ? '1' : '0.001'}
                value={form.quantity}
                onChange={(e) => setForm({ ...form, quantity: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
              />
            </div>
            <div>
              <label htmlFor="req-uom" className="block font-semibold text-slate-700 mb-1">Unit *</label>
              {form.item_id ? (
                <input id="req-uom" readOnly value={form.unit_of_measurement} className="w-full rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 text-slate-600" />
              ) : (
                <select
                  id="req-uom"
                  value={form.unit_of_measurement}
                  onChange={(e) => setForm({ ...form, unit_of_measurement: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2"
                >
                  {ALL_UOMS.map((u) => <option key={u} value={u}>{u}</option>)}
                </select>
              )}
            </div>
            {!isPureRequester && !form.item_id && (
              <>
                <div>
                  <label htmlFor="req-category" className="block font-semibold text-slate-700 mb-1">Category</label>
                  <select id="req-category" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
                    {['Stationery & Classroom', 'Lab Equipment', 'IT Hardware', 'AV Equipment', 'Sports & Co-Curricular', 'Furniture', 'AMC & Facility Services', 'Software & Subscriptions', 'Unclassified'].map((c) => <option key={c} value={c}>{c}</option>)}
                  </select>
                </div>
                <div>
                  <label htmlFor="req-type" className="block font-semibold text-slate-700 mb-1">Item Type</label>
                  <select id="req-type" value={form.item_type} onChange={(e) => setForm({ ...form, item_type: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
                    <option value="Consumable">Consumable</option>
                    <option value="Returnable">Returnable</option>
                    <option value="Capital Asset">Capital Asset</option>
                    <option value="Service">Service</option>
                    <option value="Unclassified">Unclassified</option>
                  </select>
                </div>
              </>
            )}
            <div className="sm:col-span-2">
              <label htmlFor="req-line-desc" className="block font-semibold text-slate-700 mb-1">Line Specification / Notes (Optional)</label>
              <input
                id="req-line-desc"
                value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
              />
            </div>
            <div className="sm:col-span-2 flex justify-end">
              <button type="button" onClick={addCurrentLineToDrafts} className="rounded-xl border border-brand-200 bg-brand-50 px-3.5 py-1.5 font-semibold text-brand-700">
                + Add Line to Request
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label htmlFor="req-due-date" className="block font-semibold text-slate-700 mb-1">Required By Date *</label>
              <input
                id="req-due-date"
                type="date"
                required
                value={form.required_by_date}
                onChange={(e) => setForm({ ...form, required_by_date: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
              />
            </div>
            <div>
              <label htmlFor="req-priority" className="block font-semibold text-slate-700 mb-1">Priority</label>
              <select
                id="req-priority"
                value={form.priority}
                onChange={(e) => setForm({ ...form, priority: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
              >
                <option value="Low">Low</option>
                <option value="Normal">Normal</option>
                <option value="High">High</option>
                <option value="Urgent">Urgent</option>
                <option value="Emergency">Emergency</option>
              </select>
            </div>
          </div>
          <div>
            <label htmlFor="req-purpose" className="block font-semibold text-slate-700 mb-1">Purpose / Activity (Optional)</label>
            <input
              id="req-purpose"
              value={form.purpose}
              onChange={(e) => setForm({ ...form, purpose: e.target.value })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2"
              placeholder="e.g., Grade 11 Chemistry Practical Term 2"
            />
          </div>
          <div className="flex items-center justify-between rounded-xl border border-dashed border-slate-300 p-3 bg-slate-50">
            <label htmlFor="req-attachment" className="inline-flex items-center gap-2 cursor-pointer text-brand-700 font-semibold">
              <Upload className="h-4 w-4" /> Attach Supporting Document
              <input id="req-attachment" type="file" onChange={handleFileUpload} className="hidden" />
            </label>
            <span className="text-[11px] text-slate-500">{form.attachments.length} attachment(s)</span>
          </div>

          <div className="flex flex-wrap justify-end gap-2 pt-2">
            <button type="button" onClick={closeRequirementEditor} className="rounded-xl border border-slate-200 px-4 py-2 font-semibold">Cancel</button>
            <button type="button" disabled={submitting} onClick={() => saveRequirement(false)} className="rounded-xl border border-brand-300 bg-white px-4 py-2 font-semibold text-brand-700 hover:bg-brand-50 disabled:opacity-50">
              Save Draft
            </button>
            <button type="button" disabled={submitting} onClick={() => saveRequirement(true)} className="rounded-xl bg-brand-600 px-5 py-2 font-semibold text-white hover:bg-brand-700 disabled:opacity-50">
              Submit for Review
            </button>
          </div>
        </div>
      </Modal>

      {/* HOD Review Modal */}
      <Modal open={!!reviewModal} onClose={() => setReviewModal(null)} title={`Review Requirement ${reviewModal?.id}`} subtitle={`Revision ${reviewModal?.revision || 1}`}>
        <form onSubmit={handleReviewSubmit} className="space-y-4 text-xs">
          {reviewError && (
            <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-rose-800">
              {reviewError}
            </div>
          )}
          {reviewModal?.lines?.length > 0 && (
            <section className="rounded-xl border bg-slate-50 p-3">
              <div className="mb-2 flex items-center justify-between gap-2">
                <h4 className="font-semibold">Requested lines ({reviewModal.lines.length})</h4>
                <label className="flex items-center gap-1.5 text-[11px] font-medium text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={useLineDecisions}
                    onChange={(e) => setUseLineDecisions(e.target.checked)}
                  />
                  Review per line
                </label>
              </div>
              <div className="space-y-2">
                {reviewModal.lines.map((line) => {
                  const ld = lineDecisions[line.id] || { decision: 'Approve', approved_qty: String(line.quantity), reason: '' }
                  const updateLd = (patch) => setLineDecisions((prev) => ({
                    ...prev,
                    [line.id]: { ...ld, ...patch },
                  }))
                  return (
                    <div key={line.id} className="rounded-lg border border-slate-200 bg-white p-2">
                      <p className="font-medium text-slate-900">
                        {line.item_name} — {line.quantity} {line.unit_of_measurement} ({line.item_type})
                        {line.description ? ` · ${line.description}` : ''}
                      </p>
                      {useLineDecisions && (
                        <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-3">
                          <select
                            aria-label={`Decision for ${line.item_name}`}
                            value={ld.decision}
                            onChange={(e) => updateLd({ decision: e.target.value })}
                            className="rounded-lg border border-slate-300 px-2 py-1"
                          >
                            <option value="Approve">Approve</option>
                            <option value="Return">Return</option>
                            <option value="Reject">Reject</option>
                          </select>
                          {ld.decision === 'Approve' && (
                            <input
                              type="number"
                              step="any"
                              min="0"
                              max={line.quantity}
                              aria-label={`Approved quantity for ${line.item_name}`}
                              value={ld.approved_qty}
                              onChange={(e) => updateLd({ approved_qty: e.target.value })}
                              placeholder={`Max ${line.quantity}`}
                              className="rounded-lg border border-slate-300 px-2 py-1"
                            />
                          )}
                          <input
                            type="text"
                            aria-label={`Reason for ${line.item_name}`}
                            value={ld.reason}
                            onChange={(e) => updateLd({ reason: e.target.value })}
                            placeholder={ld.decision === 'Approve' && Number(ld.approved_qty) < Number(line.quantity) ? 'Reduction reason *' : (ld.decision !== 'Approve' ? 'Reason *' : 'Note (optional)')}
                            className="rounded-lg border border-slate-300 px-2 py-1"
                          />
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            </section>
          )}
          <section className="rounded-xl border border-slate-200 p-3">
            <h4 className="mb-1 font-semibold">Request context</h4>
            <p>Requester: {reviewModal?.requester_name} ({reviewModal?.department_name})</p>
            <p>Purpose: {reviewModal?.purpose || 'Not provided'}</p>
            <p>Required by: {reviewModal?.required_by_date || 'Not provided'} · Priority: {reviewModal?.priority || 'Normal'}</p>
            {reviewModal?.attachments?.length > 0 && (
              <div className="mt-2">
                <p className="font-semibold">Supporting documents</p>
                {reviewModal.attachments.map((file) => (
                  <button type="button" key={file.file_id || file.url} onClick={() => downloadAttachment(file)} className="mr-3 inline-block text-brand-700 underline">
                    {file.filename || 'Attachment'}
                  </button>
                ))}
              </div>
            )}
          </section>
          {!useLineDecisions && (
            <div>
              <label htmlFor="review-decision" className="block font-semibold text-slate-700 mb-1">Decision</label>
              <select
                id="review-decision"
                value={reviewForm.decision}
                onChange={(e) => setReviewForm({ ...reviewForm, decision: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3 py-2"
              >
                <option value="Approve">Approve (Route by line type)</option>
                <option value="Return">Return for Modification</option>
                <option value="Reject">Reject</option>
                <option value="Cancel">Cancel</option>
              </select>
            </div>
          )}
          <div>
            <label htmlFor="review-reason" className="block font-semibold text-slate-700 mb-1">
              {useLineDecisions ? 'Overall Comments (Optional)' : `Reason / Comments ${reviewForm.decision !== 'Approve' ? '*' : '(Optional)'}`}
            </label>
            <textarea
              id="review-reason"
              required={!useLineDecisions && reviewForm.decision !== 'Approve'}
              rows={3}
              value={reviewForm.reason}
              onChange={(e) => setReviewForm({ ...reviewForm, reason: e.target.value })}
              className="w-full rounded-xl border border-slate-300 px-3 py-2"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setReviewModal(null)} className="rounded-xl border border-slate-200 px-4 py-2 font-semibold">Close</button>
            <button type="submit" className="rounded-xl bg-emerald-600 text-white px-5 py-2 font-semibold hover:bg-emerald-700">Confirm Decision</button>
          </div>
        </form>
      </Modal>

      {/* Cancel Modal */}
      <Modal open={!!cancelModal} onClose={() => setCancelModal(null)} title={`Cancel Requirement ${cancelModal?.id}`}>
        <form onSubmit={submitCancel} className="space-y-3 text-xs">
          <p className="text-slate-600">Any active reservations will be released automatically. Already-issued stock cannot be cancelled.</p>
          <label htmlFor="cancel-reason" className="block font-semibold">Cancellation Reason *</label>
          <textarea id="cancel-reason" required rows={3} value={cancelReason} onChange={(e) => setCancelReason(e.target.value)} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setCancelModal(null)} className="rounded-xl border px-4 py-2">Keep</button>
            <button type="submit" className="rounded-xl bg-rose-600 px-4 py-2 font-semibold text-white">Confirm Cancellation</button>
          </div>
        </form>
      </Modal>

      {/* Short-Close Modal */}
      <Modal open={!!shortCloseModal} onClose={() => setShortCloseModal(null)} title={`Short-Close Remainder — ${shortCloseModal?.req?.id}`}>
        <form onSubmit={submitShortClose} className="space-y-3 text-xs">
          <p className="text-slate-600">Short-closes unissued unreserved approved demand (O). Does not affect already-issued items awaiting acknowledgement.</p>
          <div>
            <label htmlFor="sc-qty" className="block font-semibold mb-1">Quantity to Short-Close (blank = all unreserved remainder)</label>
            <input id="sc-qty" type="number" min="0" step="any" value={shortCloseForm.quantity} onChange={(e) => setShortCloseForm({ ...shortCloseForm, quantity: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
          </div>
          <div>
            <label htmlFor="sc-reason" className="block font-semibold mb-1">Reason *</label>
            <textarea id="sc-reason" required rows={3} value={shortCloseForm.reason} onChange={(e) => setShortCloseForm({ ...shortCloseForm, reason: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShortCloseModal(null)} className="rounded-xl border px-4 py-2">Cancel</button>
            <button type="submit" className="rounded-xl bg-slate-800 px-4 py-2 font-semibold text-white">Short-Close Remainder</button>
          </div>
        </form>
      </Modal>

      {/* Receipt Acknowledgement Modal */}
      <Modal open={!!receiptIssue} onClose={() => setReceiptIssue(null)} title={`Confirm Receipt — ${receiptIssue?.id}`}>
        <form onSubmit={submitReceipt} className="space-y-3 text-xs">
          <p>
            Item: <strong>{receiptIssue?.item_name}</strong> · Pending qty: <strong>{receiptIssue?.pending_ack_qty ?? receiptIssue?.quantity} {receiptIssue?.unit_of_measurement}</strong>
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label htmlFor="rcp-received" className="block font-semibold mb-1">Quantity Physically Received *</label>
              <input id="rcp-received" type="number" min="0" step="any" required value={receiptForm.received_qty} onChange={(e) => setReceiptForm({ ...receiptForm, received_qty: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
            </div>
            <div>
              <label htmlFor="rcp-accepted" className="block font-semibold mb-1">Quantity Accepted *</label>
              <input id="rcp-accepted" type="number" min="0" step="any" required value={receiptForm.accepted_qty} onChange={(e) => setReceiptForm({ ...receiptForm, accepted_qty: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
            </div>
          </div>
          <div>
            <label htmlFor="rcp-condition" className="block font-semibold mb-1">Condition</label>
            <select id="rcp-condition" value={receiptForm.condition} onChange={(e) => setReceiptForm({ ...receiptForm, condition: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
              <option value="Good">Good</option>
              <option value="Damaged">Damaged</option>
              <option value="Wrong Item">Wrong Item</option>
            </select>
          </div>
          <div>
            <label htmlFor="rcp-discrepancy" className="block font-semibold mb-1">Discrepancy Type (required if qty/condition differs)</label>
            <select id="rcp-discrepancy" value={receiptForm.discrepancy_type} onChange={(e) => setReceiptForm({ ...receiptForm, discrepancy_type: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
              <option value="">No discrepancy</option>
              <option value="Shortage">Shortage</option>
              <option value="Damaged">Damaged</option>
              <option value="Wrong item">Wrong item</option>
              <option value="Not received">Not received</option>
              <option value="Other">Other</option>
            </select>
          </div>
          <div>
            <label htmlFor="rcp-remarks" className="block font-semibold mb-1">Remarks / Explanation</label>
            <textarea id="rcp-remarks" rows={3} value={receiptForm.remarks} onChange={(e) => setReceiptForm({ ...receiptForm, remarks: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setReceiptIssue(null)} className="rounded-xl border px-4 py-2">Cancel</button>
            <button type="submit" className="rounded-xl bg-teal-600 px-4 py-2 font-semibold text-white">Submit Receipt</button>
          </div>
        </form>
      </Modal>

      {/* Discrepancy Resolution Modal */}
      <Modal open={!!discrepancyIssue} onClose={() => setDiscrepancyIssue(null)} title={`Review Discrepancy — ${discrepancyIssue?.id}`}>
        <form onSubmit={submitDiscrepancyAction} className="space-y-3 text-xs">
          <p>Disputed qty: <strong>{discrepancyIssue?.disputed_qty} {discrepancyIssue?.unit_of_measurement}</strong></p>
          <div>
            <label htmlFor="dsc-action" className="block font-semibold mb-1">Action</label>
            <select id="dsc-action" value={discrepancyForm.action} onChange={(e) => setDiscrepancyForm({ ...discrepancyForm, action: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
              <option value="request_reconfirmation">Request Recipient Reconfirmation (No stock move)</option>
              <option value="keep_open">Keep Discrepancy Open</option>
              {canResolveDiscrepancy && <option value="resolve_found_delivered">Found / Delivered Later — Reconfirm (No stock move)</option>}
              {canResolveDiscrepancy && <option value="resolve_corrective_reversal">Authorized Corrective Issue Reversal (Posts ledger reversal)</option>}
            </select>
          </div>
          {discrepancyForm.action === 'resolve_corrective_reversal' && (
            <div>
              <label htmlFor="dsc-qty" className="block font-semibold mb-1">Reversal Quantity</label>
              <input id="dsc-qty" type="number" min="0" step="any" value={discrepancyForm.quantity} onChange={(e) => setDiscrepancyForm({ ...discrepancyForm, quantity: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
            </div>
          )}
          <div>
            <label htmlFor="dsc-evidence" className="block font-semibold mb-1">Evidence Reference (Optional)</label>
            <input id="dsc-evidence" value={discrepancyForm.evidence_ref} onChange={(e) => setDiscrepancyForm({ ...discrepancyForm, evidence_ref: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
          </div>
          <div>
            <label htmlFor="dsc-remarks" className="block font-semibold mb-1">Review Notes *</label>
            <textarea id="dsc-remarks" required rows={3} value={discrepancyForm.remarks} onChange={(e) => setDiscrepancyForm({ ...discrepancyForm, remarks: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setDiscrepancyIssue(null)} className="rounded-xl border px-4 py-2">Cancel</button>
            <button type="submit" className="rounded-xl bg-brand-600 px-4 py-2 font-semibold text-white">Submit Review</button>
          </div>
        </form>
      </Modal>

      {/* Handover Reserved Modal */}
      <Modal open={!!handoverModal} onClose={() => setHandoverModal(null)} title={`Handover Reserved Stock — ${handoverModal?.req?.id}`}>
        <form onSubmit={submitHandover} className="space-y-3 text-xs">
          <div>
            <label htmlFor="ho-qty" className="block font-semibold mb-1">Confirmed Handover Quantity *</label>
            <input id="ho-qty" type="number" min="0" step="any" required value={handoverForm.issue_qty} onChange={(e) => setHandoverForm({ ...handoverForm, issue_qty: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
          </div>
          <div>
            <label htmlFor="ho-condition" className="block font-semibold mb-1">Handover Condition</label>
            <select id="ho-condition" value={handoverForm.handover_condition} onChange={(e) => setHandoverForm({ ...handoverForm, handover_condition: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
              <option value="Good">Good</option>
              <option value="Fair">Fair</option>
            </select>
          </div>
          {(handoverModal?.line?.item_type || handoverModal?.req?.item_type) === 'Returnable' && (
            <div>
              <label htmlFor="ho-due" className="block font-semibold mb-1">Expected Return Date</label>
              <input id="ho-due" type="date" value={handoverForm.expected_return_date} onChange={(e) => setHandoverForm({ ...handoverForm, expected_return_date: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
            </div>
          )}
          <div>
            <label htmlFor="ho-remarks" className="block font-semibold mb-1">Handover Remarks</label>
            <input id="ho-remarks" value={handoverForm.remarks} onChange={(e) => setHandoverForm({ ...handoverForm, remarks: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setHandoverModal(null)} className="rounded-xl border px-4 py-2">Cancel</button>
            <button type="submit" className="rounded-xl bg-indigo-600 px-4 py-2 font-semibold text-white">Confirm Handover</button>
          </div>
        </form>
      </Modal>

      {/* Release Reservation Modal */}
      <Modal open={!!releaseModal} onClose={() => setReleaseModal(null)} title={`Release Reservation — ${releaseModal?.req?.id}`}>
        <form onSubmit={submitReleaseReservation} className="space-y-3 text-xs">
          <div>
            <label htmlFor="rel-qty" className="block font-semibold mb-1">Quantity to Release *</label>
            <input id="rel-qty" type="number" min="0" step="any" required value={releaseForm.quantity} onChange={(e) => setReleaseForm({ ...releaseForm, quantity: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
          </div>
          <div>
            <label htmlFor="rel-reason" className="block font-semibold mb-1">Reason *</label>
            <textarea id="rel-reason" required rows={2} value={releaseForm.reason} onChange={(e) => setReleaseForm({ ...releaseForm, reason: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setReleaseModal(null)} className="rounded-xl border px-4 py-2">Cancel</button>
            <button type="submit" className="rounded-xl bg-amber-600 px-4 py-2 font-semibold text-white">Release Reservation</button>
          </div>
        </form>
      </Modal>

      {/* Store Stock Check Modal */}
      <Modal
        open={!!stockModal}
        onClose={() => { stockPreviewToken.current++; setStockModal(null); setStockPreview(null) }}
        title={`Store Stock Check — ${stockModal?.id}`}
        subtitle={stockLoading ? 'Loading current store availability...' : (stockPreview?.recommended_scenario || 'Select a store')}
      >
        {stockLoading ? (
          <p className="py-6 text-center text-xs text-slate-500">Refreshing live availability for selected store...</p>
        ) : stockPreview && (
          <form onSubmit={executeStockCheck} className="space-y-4 text-xs">
            <div className="rounded-xl bg-amber-50 border border-amber-200 p-3">
              <p className="font-bold text-amber-900">{stockPreview.recommended_scenario}</p>
              <p className="text-amber-800 mt-1">
                Unissued (O): <strong>{stockPreview.outstanding_qty}</strong> · Reserved (Q): <strong>{stockPreview.reserved_qty}</strong> · Available in store: <strong>{stockPreview.total_available} {stockPreview.unit_of_measurement}</strong>
              </p>
              {stockPreview.store_breakdown?.length > 0 && (
                <div className="mt-2 grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {stockPreview.store_breakdown.map((sb) => (
                    <div key={sb.store_id} className="rounded-lg bg-white border border-amber-200 px-2.5 py-1.5 flex justify-between">
                      <span>{sb.store_name}</span>
                      <strong>{sb.available} avail</strong>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label htmlFor="stk-store" className="block font-semibold text-slate-700 mb-1">Store Location</label>
                <select
                  id="stk-store"
                  value={stockForm.store_id}
                  onChange={(e) => {
                    const storeId = e.target.value
                    setStockForm({ ...stockForm, store_id: storeId })
                    refreshStorePreview(storeId)
                  }}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2"
                >
                  {stores.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="stk-action" className="block font-semibold text-slate-700 mb-1">Fulfilment Action</label>
                <select
                  id="stk-action"
                  value={stockForm.action}
                  onChange={(e) => setStockForm({ ...stockForm, action: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2"
                >
                  <option value="issue">Issue Available Stock</option>
                  <option value="reserve">Reserve Stock for Later Pickup</option>
                  <option value="propose_substitute">Propose Approved Substitute</option>
                </select>
              </div>
            </div>

            {stockForm.action === 'propose_substitute' ? (
              <div>
                <label htmlFor="stk-sub" className="block font-semibold text-slate-700 mb-1">Select Approved Substitute</label>
                <select
                  id="stk-sub"
                  required
                  value={stockForm.substitute_item_id}
                  onChange={(e) => setStockForm({ ...stockForm, substitute_item_id: e.target.value })}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2"
                >
                  <option value="">-- Choose Approved Substitute --</option>
                  {eligibleSubstitutes.map((i) => (
                    <option key={i.id} value={i.id}>{i.name} ({i.available_qty} {i.unit_of_measurement} avail)</option>
                  ))}
                </select>
              </div>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="stk-qty" className="block font-semibold text-slate-700 mb-1">Confirmed Quantity *</label>
                  <input
                    id="stk-qty"
                    type="number"
                    required
                    min={COUNT_UOMS.has(stockPreview.unit_of_measurement) ? '1' : '0.001'}
                    step={COUNT_UOMS.has(stockPreview.unit_of_measurement) ? '1' : '0.001'}
                    value={stockForm.issue_qty}
                    onChange={(e) => setStockForm({ ...stockForm, issue_qty: e.target.value })}
                    className="w-full rounded-xl border border-slate-300 px-3 py-2"
                    placeholder={`Max ${Math.min(stockPreview.unreserved_outstanding_qty || 0, stockPreview.total_available || 0)}`}
                  />
                </div>
                <div>
                  <label htmlFor="stk-cond" className="block font-semibold text-slate-700 mb-1">Handover Condition</label>
                  <select id="stk-cond" value={stockForm.handover_condition} onChange={(e) => setStockForm({ ...stockForm, handover_condition: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2">
                    <option value="Good">Good</option>
                    <option value="Fair">Fair</option>
                  </select>
                </div>
              </div>
            )}

            <div>
              <label htmlFor="stk-remarks" className="block font-semibold text-slate-700 mb-1">Store Remarks</label>
              <input id="stk-remarks" value={stockForm.remarks} onChange={(e) => setStockForm({ ...stockForm, remarks: e.target.value })} className="w-full rounded-xl border border-slate-300 px-3 py-2" />
            </div>

            {Number(stockPreview.total_available || 0) <= 0 && stockForm.action !== 'propose_substitute' && (
              <div role="status" className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-rose-800">
                No available stock in the selected store ({stockPreview.total_available || 0} {stockPreview.unit_of_measurement}).
                Choose another store, propose an approved substitute, or leave the line in <strong>Pending Stock</strong>.
              </div>
            )}

            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setStockModal(null)} className="rounded-xl border border-slate-200 px-4 py-2 font-semibold">Cancel</button>
              <button
                type="submit"
                disabled={stockLoading || !stockPreview || (Number(stockPreview.total_available || 0) <= 0 && stockForm.action !== 'propose_substitute')}
                className="rounded-xl bg-amber-600 text-white px-5 py-2 font-semibold hover:bg-amber-700 disabled:opacity-50"
              >
                {stockForm.action === 'propose_substitute' ? 'Propose Substitute' : (stockForm.action === 'reserve' ? 'Reserve Stock' : 'Issue Available Stock')}
              </button>
            </div>
          </form>
        )}
      </Modal>

      {/* Requirement Detail Modal with Full R/A/Q/I/P/D/K/O Display */}
      <Modal open={!!detailReq} onClose={() => setDetailReq(null)} title={`Requirement ${detailReq?.id}`} subtitle={`${detailReq?.item_name} — ${detailReq?.department_name}`} maxWidth="max-w-3xl">
        {detailReq && (
          <div className="space-y-4 text-xs">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 rounded-xl bg-slate-50 border border-slate-200 p-3">
              <div><span className="text-slate-400">Status</span><div className="mt-1"><StatusBadge status={detailReq.status} /></div></div>
              <div><span className="text-slate-400">Requested (R)</span><p className="font-bold mt-1">{detailReq.quantity}</p></div>
              <div><span className="text-slate-400">Approved (A)</span><p className="font-bold mt-1">{detailReq.approved_qty ?? 0}</p></div>
              <div><span className="text-slate-400">Reserved (Q)</span><p className="font-bold mt-1 text-indigo-700">{detailReq.reserved_qty || 0}</p></div>
              <div><span className="text-slate-400">Issued (I)</span><p className="font-bold mt-1 text-emerald-700">{detailReq.issued_qty || 0}</p></div>
              <div><span className="text-slate-400">Awaiting Ack (P)</span><p className="font-bold mt-1 text-amber-700">{detailReq.pending_ack_qty || 0}</p></div>
              <div><span className="text-slate-400">Disputed (D)</span><p className="font-bold mt-1 text-rose-700">{detailReq.disputed_qty || 0}</p></div>
              <div><span className="text-slate-400">Acknowledged (K)</span><p className="font-bold mt-1 text-teal-700">{detailReq.acknowledged_qty || 0}</p></div>
              <div><span className="text-slate-400">Unissued (O)</span><p className="font-bold mt-1 text-violet-700">{detailReq.outstanding_qty ?? 0}</p></div>
              <div><span className="text-slate-400">Issue Refs</span><p className="font-medium mt-1">{(detailReq.issue_ids || []).join(', ') || 'None'}</p></div>
              {!isPureRequester && <div><span className="text-slate-400">Est. Cost</span><p className="font-bold mt-1">{formatCurrency(detailReq.estimated_total_cost)}</p></div>}
              {!isPureRequester && <div><span className="text-slate-400">Linked PRs</span><p className="font-medium mt-1">{(detailReq.pr_ids || []).join(', ') || 'None'}</p></div>}
            </div>

            {detailReq.lines?.length > 0 && (
              <section className="rounded-xl border border-slate-200 bg-white overflow-x-auto">
                <table className="w-full text-left text-[11px]">
                  <thead className="bg-slate-50 border-b text-slate-600 font-semibold">
                    <tr>
                      <th className="px-3 py-2">Line / Item</th>
                      <th className="px-2 py-2 text-right">R</th>
                      <th className="px-2 py-2 text-right">A</th>
                      <th className="px-2 py-2 text-right">Q</th>
                      <th className="px-2 py-2 text-right">I</th>
                      <th className="px-2 py-2 text-right">P</th>
                      <th className="px-2 py-2 text-right">D</th>
                      <th className="px-2 py-2 text-right">K</th>
                      <th className="px-2 py-2 text-right">O</th>
                      <th className="px-3 py-2">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {detailReq.lines.map((line) => (
                      <tr key={line.id}>
                        <td className="px-3 py-2 font-medium">{line.item_name} <span className="text-slate-400">({line.unit_of_measurement})</span></td>
                        <td className="px-2 py-2 text-right">{line.quantity}</td>
                        <td className="px-2 py-2 text-right">{line.approved_qty ?? 0}</td>
                        <td className="px-2 py-2 text-right">{line.reserved_qty || 0}</td>
                        <td className="px-2 py-2 text-right">{line.issued_qty || 0}</td>
                        <td className="px-2 py-2 text-right">{line.pending_ack_qty || 0}</td>
                        <td className="px-2 py-2 text-right">{line.disputed_qty || 0}</td>
                        <td className="px-2 py-2 text-right">{line.acknowledged_qty || 0}</td>
                        <td className="px-2 py-2 text-right font-semibold">{line.outstanding_qty ?? 0}</td>
                        <td className="px-3 py-2">{line.status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            )}

            <div>
              <h4 className="font-bold text-slate-800 mb-2">Approval & Fulfilment Timeline</h4>
              <WorkflowTimeline timeline={detailReq.timeline} />
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}
