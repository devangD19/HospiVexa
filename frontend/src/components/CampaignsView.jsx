import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { canDeleteRecords, canManageCampaigns } from '../utils/roles';
import { IconAlert, IconCheckCircle } from './Icons';

const CAMPAIGN_CATEGORIES = [
  'General Hospital Updates',
  'Appointment Reminders',
  'Health Awareness',
  'Follow-up Messages',
  'Preventive Healthcare',
  'Seasonal Campaigns',
  'Hospital Announcements',
  'Offers and Events',
];

function statusBadge(status) {
  if (status === 'completed' || status === 'delivered' || status === 'read' || status === 'approved') return 'badge badge-sage';
  if (status === 'failed' || status === 'cancelled' || status === 'skipped_opt_out' || status === 'skipped_invalid') return 'badge badge-terracotta';
  if (status === 'scheduled' || status === 'running' || status === 'sent' || status === 'queued') return 'badge badge-slate';
  if (status === 'pending_approval' || status === 'simulated' || status === 'paused' || status === 'uncertain') return 'badge badge-ochre';
  return 'badge badge-neutral';
}

function formatUtcLocal(value) {
  if (!value) return '—';
  const raw = String(value);
  const iso = raw.includes('T') || raw.endsWith('Z') ? raw : `${raw.replace(' ', 'T')}Z`;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return raw;
  return d.toLocaleString();
}

function toDatetimeLocalValue(value) {
  if (!value) return '';
  const raw = String(value);
  const iso = raw.includes('T') || raw.endsWith('Z') ? raw : `${raw.replace(' ', 'T')}Z`;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export default function CampaignsView({ admin }) {
  const [campaigns, setCampaigns] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [segments, setSegments] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [selectedCampaign, setSelectedCampaign] = useState(null);
  const [previewData, setPreviewData] = useState(null);
  const [recipientFilter, setRecipientFilter] = useState('');

  // List filters
  const [filterSearch, setFilterSearch] = useState('');
  const [filterStatus, setFilterStatus] = useState('');
  const [filterCategory, setFilterCategory] = useState('');
  const [filterDateFrom, setFilterDateFrom] = useState('');
  const [filterDateTo, setFilterDateTo] = useState('');
  const [showArchived, setShowArchived] = useState(false);

  // Create / edit wizard form
  const [editingId, setEditingId] = useState(null);
  const [name, setName] = useState('');
  const [category, setCategory] = useState(CAMPAIGN_CATEGORIES[0]);
  const [description, setDescription] = useState('');
  const [templateId, setTemplateId] = useState('');
  const [segmentId, setSegmentId] = useState('');
  const [targetDepartment, setTargetDepartment] = useState('');
  const [targetTag, setTargetTag] = useState('');
  const [scheduledAt, setScheduledAt] = useState('');
  const [varMap, setVarMap] = useState({ 1: '{{patient.full_name}}', 2: '{{patient.department}}' });
  const [eligibility, setEligibility] = useState(null);
  const [checkingEligibility, setCheckingEligibility] = useState(false);

  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(false);

  const canManage = canManageCampaigns(admin?.role);
  const canApproveAndDelete = canDeleteRecords(admin?.role);
  const localTz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Kolkata';

  async function loadAll(overrides = {}) {
    setError('');
    try {
      const [cData, tData, sData, pData] = await Promise.all([
        api.getCampaigns({
          limit: 50,
          search: overrides.search ?? filterSearch,
          status: overrides.status ?? filterStatus,
          category: overrides.category ?? filterCategory,
          date_from: overrides.date_from ?? filterDateFrom,
          date_to: overrides.date_to ?? filterDateTo,
          include_archived: overrides.include_archived ?? showArchived,
        }),
        api.getTemplates(),
        api.getSegments(),
        api.getPatients({ limit: 1 }),
      ]);
      setCampaigns(cData.campaigns || []);
      const tpls = tData.templates || [];
      setTemplates(tpls);
      setSegments(sData.segments || []);
      if (!templateId && tpls.length > 0) {
        const preferred = tpls.find((t) => t.approval_status === 'APPROVED' && !t.is_archived) || tpls[0];
        setTemplateId(String(preferred.id));
      }
      setDepartments(pData.departments || []);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadAll();
  }, [filterStatus, filterCategory, showArchived]);

  const chosenTemplate = templates.find((t) => String(t.id) === String(templateId));

  function resetForm() {
    setEditingId(null);
    setName('');
    setCategory(CAMPAIGN_CATEGORIES[0]);
    setDescription('');
    setSegmentId('');
    setTargetDepartment('');
    setTargetTag('');
    setScheduledAt('');
    setEligibility(null);
    setVarMap({ 1: '{{patient.full_name}}', 2: '{{patient.department}}' });
  }

  function startEdit(c) {
    setEditingId(c.id);
    setName(c.name || '');
    setCategory(c.category || CAMPAIGN_CATEGORIES[0]);
    setDescription(c.description || '');
    setTemplateId(String(c.template_id || ''));
    setSegmentId(c.segment_id ? String(c.segment_id) : '');
    setTargetDepartment(c.target_department || '');
    setTargetTag(c.target_tag || '');
    setScheduledAt(toDatetimeLocalValue(c.scheduled_at));
    setEligibility(null);
    try {
      const vars = typeof c.template_variables_json === 'string' ? JSON.parse(c.template_variables_json) : c.template_variables_json;
      setVarMap(vars || {});
    } catch {
      setVarMap({});
    }
  }

  async function handleCheckEligibility() {
    setError('');
    setCheckingEligibility(true);
    try {
      const res = await api.previewCampaignAudience({
        segment_id: segmentId ? Number(segmentId) : null,
        target_department: segmentId ? '' : targetDepartment || 'ALL',
        target_tag: segmentId ? '' : targetTag,
      });
      setEligibility(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setCheckingEligibility(false);
    }
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
    setNotice('');
    setLoading(true);
    try {
      const payload = {
        name,
        category,
        description,
        template_id: Number(templateId),
        segment_id: segmentId ? Number(segmentId) : null,
        target_department: segmentId ? '' : targetDepartment || 'ALL',
        target_tag: segmentId ? '' : targetTag,
        scheduled_at: scheduledAt ? new Date(scheduledAt).toISOString() : null,
        scheduled_timezone: localTz,
        template_variables: varMap,
      };
      const res = editingId
        ? await api.updateCampaign(editingId, payload)
        : await api.createCampaign(payload);
      setNotice(editingId ? 'Draft campaign updated.' : 'Draft campaign created. Review and approve before sending.');
      setSelectedCampaign(res.campaign);
      resetForm();
      loadAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleInspect(id) {
    setError('');
    setPreviewData(null);
    setRecipientFilter('');
    try {
      const [cRes, pRes] = await Promise.all([api.getCampaign(id), api.previewCampaign(id)]);
      setSelectedCampaign(cRes.campaign);
      setPreviewData(pRes);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleApprove(id) {
    if (!window.confirm('Approve this campaign for dispatch?')) return;
    setError('');
    setNotice('');
    try {
      const res = await api.approveCampaign(id);
      setNotice(res.message);
      setSelectedCampaign(res.campaign);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDuplicate(id) {
    setError('');
    setNotice('');
    try {
      const res = await api.duplicateCampaign(id);
      setNotice('Campaign duplicated as a fresh draft.');
      setSelectedCampaign(res.campaign);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleSend(id) {
    if (!window.confirm('Enqueue and dispatch this approved campaign to eligible subscribed recipients now?')) return;
    setError('');
    setNotice('');
    try {
      const res = await api.sendCampaign(id);
      setNotice(`Campaign processed: status = ${res.campaign.status}.`);
      setSelectedCampaign(res.campaign);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handlePause(id) {
    setError('');
    setNotice('');
    try {
      const res = await api.pauseCampaign(id);
      setNotice('Campaign paused. No new queue items will be dispatched until resumed.');
      setSelectedCampaign(res.campaign);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleResume(id) {
    setError('');
    setNotice('');
    try {
      const res = await api.resumeCampaign(id);
      setNotice(res.message);
      setSelectedCampaign(res.campaign);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCancel(id) {
    if (!window.confirm('Cancel this campaign? Remaining unsent queued messages will stop; already accepted Meta sends are preserved.')) return;
    setError('');
    setNotice('');
    try {
      const res = await api.cancelCampaign(id);
      setNotice('Campaign cancelled.');
      setSelectedCampaign(res.campaign);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleRetryFailed(id) {
    if (!window.confirm('Retry eligible temporary failed messages? Unsubscribed patients and permanent errors will be skipped automatically.')) return;
    setError('');
    setNotice('');
    try {
      const res = await api.retryCampaignFailed(id);
      setNotice(
        `${res.message} (Unsubscribed skipped: ${res.skipped_unsubscribed_count}, Permanent skipped: ${res.skipped_permanent_count})`
      );
      setSelectedCampaign(res.campaign);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleArchiveToggle(c) {
    setError('');
    setNotice('');
    try {
      const res = c.archived_at ? await api.restoreCampaign(c.id) : await api.archiveCampaign(c.id);
      setNotice(res.message);
      if (selectedCampaign?.id === c.id) setSelectedCampaign(res.campaign);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDelete(id) {
    if (!window.confirm('Permanently delete this draft/cancelled campaign?')) return;
    setError('');
    try {
      await api.deleteCampaign(id);
      setNotice('Campaign deleted.');
      if (selectedCampaign?.id === id) setSelectedCampaign(null);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleRunScheduled() {
    setError('');
    setNotice('');
    try {
      const res = await api.runScheduledCampaigns();
      setNotice(res.message);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  const filteredRecipients = (selectedCampaign?.recipients || []).filter(
    (r) => !recipientFilter || r.delivery_status === recipientFilter
  );

  const progressTotal = selectedCampaign
    ? Math.max(1, Number(selectedCampaign.eligible_count || selectedCampaign.total_recipients || 0))
    : 1;
  const progressDone = selectedCampaign
    ? Number(selectedCampaign.sent_count || 0) +
      Number(selectedCampaign.simulated_count || 0) +
      Number(selectedCampaign.failed_count || 0) +
      Number(selectedCampaign.uncertain_count || 0) +
      Number(selectedCampaign.cancelled_count || 0)
    : 0;
  const progressPct = Math.min(100, Math.round((progressDone / progressTotal) * 100));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Campaigns</h2>
          <p>
            Create, review eligibility, approve, schedule, pause/resume, and monitor WhatsApp campaigns via the durable MySQL dispatch queue.
          </p>
        </div>
        {canManage && (
          <button type="button" className="btn btn-secondary" onClick={handleRunScheduled}>
            Process Due Scheduled
          </button>
        )}
      </div>

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}
      {notice && <div className="alert alert-success"><IconCheckCircle size={16} /><span>{notice}</span></div>}

      {canManage && (
        <section className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">{editingId ? 'Edit Draft Campaign' : 'Create Campaign'}</h3>
              <p className="card-desc">Follow the 5 steps below: details, template, recipients, eligibility review, then schedule or approve.</p>
            </div>
            {editingId && <button type="button" className="btn btn-ghost btn-sm" onClick={resetForm}>Cancel Edit</button>}
          </div>

          {templates.length === 0 ? (
            <div className="alert alert-info">Create and approve at least one template first.</div>
          ) : (
            <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              <div>
                <div style={{ fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-muted)', marginBottom: 8 }}>
                  1. Campaign Details &amp; 2. Select Template
                </div>
                <div className="form-grid">
                  <div className="field">
                    <label>Campaign Name *</label>
                    <input className="input" required placeholder="Cardiology Annual Checkup Reminder" value={name} onChange={(e) => setName(e.target.value)} />
                  </div>
                  <div className="field">
                    <label>Category</label>
                    <select className="select" value={category} onChange={(e) => setCategory(e.target.value)}>
                      {CAMPAIGN_CATEGORIES.map((cat) => <option key={cat} value={cat}>{cat}</option>)}
                    </select>
                  </div>
                  <div className="field">
                    <label>WhatsApp Template *</label>
                    <select className="select" value={templateId} onChange={(e) => setTemplateId(e.target.value)}>
                      {templates.map((t) => (
                        <option key={t.id} value={t.id} disabled={t.approval_status !== 'APPROVED' || t.is_archived}>
                          {t.name} ({t.use_case_category || t.category} · {t.language_code} · {t.approval_status === 'DRAFT' ? 'LOCAL DRAFT' : t.approval_status})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label>Description</label>
                    <input className="input" placeholder="Internal summary or goal" value={description} onChange={(e) => setDescription(e.target.value)} />
                  </div>
                </div>
              </div>

              {chosenTemplate && chosenTemplate.approval_status !== 'APPROVED' && (
                <div className="alert alert-warning">
                  <IconAlert size={16} />
                  <span>Only active <strong>APPROVED</strong> templates can be used in campaigns.</span>
                </div>
              )}

              {chosenTemplate && chosenTemplate.variable_count > 0 && (
                <div className="card-subtle">
                  <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 8 }}>
                    Template Variables ({chosenTemplate.variable_count})
                  </div>
                  <div className="form-grid">
                    {Array.from({ length: chosenTemplate.variable_count }, (_, idx) => {
                      const key = String(idx + 1);
                      return (
                        <div className="field" key={key} style={{ marginBottom: 0 }}>
                          <label>Variable {`{{${key}}}`}</label>
                          <input className="input" value={varMap[key] || ''} onChange={(e) => setVarMap({ ...varMap, [key]: e.target.value })} placeholder="{{patient.full_name}}" />
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              <div>
                <div style={{ fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-muted)', marginBottom: 8 }}>
                  3. Select Recipients &amp; 4. Review Eligibility
                </div>
                <div className="form-grid">
                  <div className="field">
                    <label>Saved Audience Segment (Optional)</label>
                    <select className="select" value={segmentId} onChange={(e) => { setSegmentId(e.target.value); setEligibility(null); }}>
                      <option value="">(Use department / tag filters)</option>
                      {segments.map((s) => (
                        <option key={s.id} value={s.id}>{s.name} ({s.cached_count} eligible)</option>
                      ))}
                    </select>
                  </div>
                  {!segmentId && (
                    <>
                      <div className="field">
                        <label>Target Department</label>
                        <select className="select" value={targetDepartment} onChange={(e) => { setTargetDepartment(e.target.value); setEligibility(null); }}>
                          <option value="">All Departments</option>
                          {departments.map((d) => <option key={d} value={d}>{d}</option>)}
                        </select>
                      </div>
                      <div className="field">
                        <label>Target Tag</label>
                        <input className="input" placeholder="outpatient" value={targetTag} onChange={(e) => { setTargetTag(e.target.value); setEligibility(null); }} />
                      </div>
                    </>
                  )}
                </div>
                <div className="row-actions" style={{ marginTop: 4, flexWrap: 'wrap' }}>
                  <button type="button" className="btn btn-secondary btn-sm" disabled={checkingEligibility} onClick={handleCheckEligibility}>
                    {checkingEligibility ? 'Checking…' : 'Check Eligibility Summary'}
                  </button>
                  {eligibility && (
                    <span style={{ fontSize: 13 }}>
                      Selected: <strong>{eligibility.total_selected}</strong> · Eligible (Subscribed): <strong style={{ color: '#2E5947' }}>{eligibility.eligible_count}</strong> · Excluded: <strong>{eligibility.excluded_count}</strong>{' '}
                      <span className="muted">
                        (Unsubscribed: {eligibility.exclusion_reasons.unsubscribed}, Pending: {eligibility.exclusion_reasons.pending_consent}, Archived: {eligibility.exclusion_reasons.archived}, Invalid phone: {eligibility.exclusion_reasons.invalid_phone})
                      </span>
                    </span>
                  )}
                </div>
              </div>

              <div>
                <div style={{ fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-muted)', marginBottom: 8 }}>
                  5. Schedule or Save for Approval
                </div>
                <div className="form-grid">
                  <div className="field">
                    <label>Schedule Date &amp; Time ({localTz}, optional — leave blank for immediate approval)</label>
                    <input className="input" type="datetime-local" value={scheduledAt} onChange={(e) => setScheduledAt(e.target.value)} />
                  </div>
                </div>
              </div>

              <div>
                <button type="submit" className="btn btn-primary" disabled={loading}>
                  {loading ? 'Saving…' : editingId ? 'Update Draft Campaign' : 'Save Draft Campaign'}
                </button>
              </div>
            </form>
          )}
        </section>
      )}

      <section className="card card-flush">
        <div className="card-header" style={{ flexDirection: 'column', alignItems: 'stretch', gap: 10 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
            <h3 className="card-title">6. Monitor Campaigns ({campaigns.length})</h3>
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12.5 }}>
              <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
              Show archived
            </label>
          </div>
          <form
            className="toolbar"
            style={{ width: '100%', flexWrap: 'wrap' }}
            onSubmit={(e) => {
              e.preventDefault();
              loadAll();
            }}
          >
            <input className="input" style={{ maxWidth: 220 }} placeholder="Search name or template…" value={filterSearch} onChange={(e) => setFilterSearch(e.target.value)} />
            <select className="select" style={{ maxWidth: 160 }} value={filterStatus} onChange={(e) => setFilterStatus(e.target.value)}>
              <option value="">All Statuses</option>
              {['draft', 'approved', 'scheduled', 'running', 'paused', 'completed', 'failed', 'cancelled'].map((s) => (
                <option key={s} value={s}>{s.replaceAll('_', ' ')}</option>
              ))}
            </select>
            <select className="select" style={{ maxWidth: 190 }} value={filterCategory} onChange={(e) => setFilterCategory(e.target.value)}>
              <option value="">All Categories</option>
              {CAMPAIGN_CATEGORIES.map((cat) => <option key={cat} value={cat}>{cat}</option>)}
            </select>
            <input className="input" style={{ maxWidth: 145 }} type="date" value={filterDateFrom} onChange={(e) => setFilterDateFrom(e.target.value)} title="Created from" />
            <input className="input" style={{ maxWidth: 145 }} type="date" value={filterDateTo} onChange={(e) => setFilterDateTo(e.target.value)} title="Created to" />
            <button type="submit" className="btn btn-secondary btn-sm">Filter</button>
          </form>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Campaign</th>
                <th>Category</th>
                <th>Template</th>
                <th>Scheduled ({localTz})</th>
                <th>Status</th>
                <th className="num">Queued</th>
                <th className="num">Sent</th>
                <th className="num">Deliv.</th>
                <th className="num">Read</th>
                <th className="num">Fail</th>
                <th className="num">Uncert.</th>
                <th className="num">Skip</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {campaigns.length === 0 ? (
                <tr><td colSpan={13} className="table-empty">No campaigns match your filters.</td></tr>
              ) : (
                campaigns.map((c) => (
                  <tr key={c.id} style={c.archived_at ? { opacity: 0.72 } : undefined}>
                    <td>
                      <div className="cell-primary">{c.name}</div>
                      <div className="cell-secondary">
                        {c.segment_name ? `Segment: ${c.segment_name}` : c.target_department ? `Dept: ${c.target_department}` : 'All opted-in'}
                        {c.archived_at ? ' · Archived' : ''}
                      </div>
                    </td>
                    <td style={{ fontSize: 12.5 }}>{c.category || 'General'}</td>
                    <td><code>{c.template_name}</code></td>
                    <td style={{ fontSize: 12 }}>{c.scheduled_at ? formatUtcLocal(c.scheduled_at) : 'Immediate'}</td>
                    <td><span className={statusBadge(c.status)}>{c.status.replaceAll('_', ' ')}</span></td>
                    <td className="num">{c.queued_count ?? 0}</td>
                    <td className="num">{c.sent_count}</td>
                    <td className="num">{c.delivered_count}</td>
                    <td className="num">{c.read_count}</td>
                    <td className="num">{c.failed_count}</td>
                    <td className="num">{c.uncertain_count ?? 0}</td>
                    <td className="num">{c.skipped_count ?? 0}</td>
                    <td>
                      <div className="row-actions" style={{ flexWrap: 'wrap' }}>
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleInspect(c.id)}>Details</button>
                        {canManage && c.status === 'draft' && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => startEdit(c)}>Edit</button>
                        )}
                        {canManage && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleDuplicate(c.id)}>Duplicate</button>
                        )}
                        {canApproveAndDelete && (c.status === 'draft' || c.status === 'pending_approval') && (
                          <button type="button" className="btn btn-primary btn-sm" onClick={() => handleApprove(c.id)}>Approve</button>
                        )}
                        {canManage && (c.status === 'approved' || c.status === 'scheduled') && (
                          <button type="button" className="btn btn-primary btn-sm" onClick={() => handleSend(c.id)}>Dispatch</button>
                        )}
                        {canManage && ['approved', 'scheduled', 'running'].includes(c.status) && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handlePause(c.id)}>Pause</button>
                        )}
                        {canManage && c.status === 'paused' && (
                          <button type="button" className="btn btn-primary btn-sm" onClick={() => handleResume(c.id)}>Resume</button>
                        )}
                        {canManage && ['draft', 'pending_approval', 'approved', 'scheduled', 'paused', 'running'].includes(c.status) && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleCancel(c.id)}>Cancel</button>
                        )}
                        {canManage && c.failed_count > 0 && c.status !== 'cancelled' && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleRetryFailed(c.id)}>Retry Failed</button>
                        )}
                        {canManage && !['running', 'scheduled'].includes(c.status) && (
                          <button type="button" className="btn btn-ghost btn-sm" onClick={() => handleArchiveToggle(c)}>
                            {c.archived_at ? 'Restore' : 'Archive'}
                          </button>
                        )}
                        {canApproveAndDelete && (c.status === 'draft' || c.status === 'cancelled') && (
                          <button type="button" className="btn btn-danger btn-sm" onClick={() => handleDelete(c.id)}>Delete</button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {selectedCampaign && (
        <section className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">{selectedCampaign.name}</h3>
              <p className="card-desc">
                Status: <strong>{selectedCampaign.status}</strong> · Category: {selectedCampaign.category || 'General'} · Scheduled: {selectedCampaign.scheduled_at ? formatUtcLocal(selectedCampaign.scheduled_at) : 'Immediate'}
              </p>
            </div>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setSelectedCampaign(null); setPreviewData(null); }}>Close</button>
          </div>

          <div style={{ marginBottom: 14 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 4 }}>
              <span>Dispatch Progress (Accepted/Simulated/Failed/Uncertain/Cancelled vs Eligible)</span>
              <strong>{progressPct}%</strong>
            </div>
            <div style={{ height: 8, background: '#E5E2D9', borderRadius: 4, overflow: 'hidden' }}>
              <div style={{ height: '100%', width: `${progressPct}%`, background: '#3F6A58' }} />
            </div>
          </div>

          <div className="kpi-grid" style={{ marginBottom: 16 }}>
            <div className="kpi-card"><div className="kpi-label">Eligible</div><div className="kpi-value">{selectedCampaign.eligible_count ?? selectedCampaign.total_recipients}</div></div>
            <div className="kpi-card"><div className="kpi-label">Excluded / Skip</div><div className="kpi-value">{selectedCampaign.excluded_count ?? selectedCampaign.skipped_opt_out_count ?? 0}</div></div>
            <div className="kpi-card"><div className="kpi-label">Queued / Pending</div><div className="kpi-value">{selectedCampaign.queued_count ?? 0}</div></div>
            <div className="kpi-card"><div className="kpi-label">Sent (Accepted)</div><div className="kpi-value">{selectedCampaign.sent_count}</div></div>
            <div className="kpi-card"><div className="kpi-label">Delivered</div><div className="kpi-value">{selectedCampaign.delivered_count}</div><div className="muted" style={{ fontSize: 11 }}>{selectedCampaign.delivery_rate ?? 0}% of sent</div></div>
            <div className="kpi-card"><div className="kpi-label">Read</div><div className="kpi-value">{selectedCampaign.read_count}</div><div className="muted" style={{ fontSize: 11 }}>{selectedCampaign.read_rate ?? 0}% rate</div></div>
            <div className="kpi-card"><div className="kpi-label">Failed</div><div className="kpi-value">{selectedCampaign.failed_count}</div><div className="muted" style={{ fontSize: 11 }}>{selectedCampaign.failure_rate ?? 0}% failure</div></div>
            <div className="kpi-card"><div className="kpi-label">Uncertain / Cancelled</div><div className="kpi-value">{(selectedCampaign.uncertain_count ?? 0)} / {(selectedCampaign.cancelled_count ?? 0)}</div></div>
          </div>

          <div className="grid-2" style={{ marginBottom: 16 }}>
            {previewData && (
              <div className="whatsapp-preview">
                <div className="whatsapp-bubble">
                  {previewData.rendered?.header && <div className="wa-header">{previewData.rendered.header}</div>}
                  <div>{previewData.rendered?.body}</div>
                  {previewData.rendered?.footer && <div className="wa-footer">{previewData.rendered.footer}</div>}
                </div>
                {previewData.sample_patient && (
                  <div className="muted" style={{ marginTop: 8 }}>Sample rendered for: {previewData.sample_patient}</div>
                )}
              </div>
            )}

            <div className="card-subtle" style={{ maxHeight: 210, overflowY: 'auto' }}>
              <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 8 }}>Activity Timeline</div>
              {(selectedCampaign.events || []).length === 0 ? (
                <div className="muted" style={{ fontSize: 12.5 }}>No events recorded yet.</div>
              ) : (
                (selectedCampaign.events || []).map((ev) => (
                  <div key={ev.id} style={{ fontSize: 12, padding: '5px 0', borderBottom: '1px solid var(--border-subtle)' }}>
                    <strong>{ev.event_type}</strong>: {ev.message}
                    <div className="muted" style={{ fontSize: 11 }}>
                      {formatUtcLocal(ev.created_at)}{ev.actor_name ? ` · ${ev.actor_name}` : ''}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 8 }}>
            <strong style={{ fontSize: 13 }}>Recipient Delivery Status ({filteredRecipients.length})</strong>
            <select className="select" style={{ maxWidth: 200 }} value={recipientFilter} onChange={(e) => setRecipientFilter(e.target.value)}>
              <option value="">All Statuses</option>
              {['pending', 'queued', 'sent', 'delivered', 'read', 'failed', 'uncertain', 'skipped_opt_out', 'skipped_invalid', 'cancelled', 'simulated'].map((s) => (
                <option key={s} value={s}>{s.replaceAll('_', ' ')}</option>
              ))}
            </select>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Patient</th>
                  <th>Phone</th>
                  <th>Status</th>
                  <th className="num">Attempts</th>
                  <th>Message ID</th>
                  <th>Reason / Error</th>
                </tr>
              </thead>
              <tbody>
                {filteredRecipients.length === 0 ? (
                  <tr><td colSpan={6} className="table-empty">No recipients match this status filter.</td></tr>
                ) : (
                  filteredRecipients.map((rec) => (
                    <tr key={rec.id}>
                      <td className="cell-primary">{rec.patient_name}</td>
                      <td className="tabular">{rec.phone_number}</td>
                      <td><span className={statusBadge(rec.delivery_status)}>{rec.delivery_status.replaceAll('_', ' ')}</span></td>
                      <td className="num">{rec.job_attempts ?? 0}</td>
                      <td><code style={{ fontSize: 11 }}>{rec.whatsapp_message_id || '—'}</code></td>
                      <td className="muted" style={{ fontSize: 12 }}>
                        {rec.exclusion_reason || rec.error_message || '—'}
                        {rec.job_is_ambiguous ? ' (Review before retry)' : rec.job_is_permanent ? ' (Permanent)' : ''}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
