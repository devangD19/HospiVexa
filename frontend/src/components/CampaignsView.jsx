import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { canDeleteRecords, canManageCampaigns } from '../utils/roles';
import { IconAlert, IconCheckCircle } from './Icons';

function statusBadge(status) {
  if (status === 'completed' || status === 'delivered' || status === 'read' || status === 'approved') return 'badge badge-sage';
  if (status === 'failed' || status === 'cancelled' || status === 'skipped_opt_out') return 'badge badge-terracotta';
  if (status === 'scheduled' || status === 'running' || status === 'sent' || status === 'queued') return 'badge badge-slate';
  if (status === 'pending_approval' || status === 'simulated') return 'badge badge-ochre';
  return 'badge badge-neutral';
}

export default function CampaignsView({ admin }) {
  const [campaigns, setCampaigns] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [segments, setSegments] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [selectedCampaign, setSelectedCampaign] = useState(null);
  const [previewData, setPreviewData] = useState(null);

  const [editingId, setEditingId] = useState(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [templateId, setTemplateId] = useState('');
  const [segmentId, setSegmentId] = useState('');
  const [targetDepartment, setTargetDepartment] = useState('');
  const [targetTag, setTargetTag] = useState('');
  const [scheduledAt, setScheduledAt] = useState('');
  const [varMap, setVarMap] = useState({ 1: '{{patient.full_name}}', 2: '{{patient.department}}' });

  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(false);

  const canManage = canManageCampaigns(admin?.role);
  const canApproveAndDelete = canDeleteRecords(admin?.role);

  async function loadAll() {
    setError('');
    try {
      const [cData, tData, sData, pData] = await Promise.all([
        api.getCampaigns({ limit: 30 }),
        api.getTemplates(),
        api.getSegments(),
        api.getPatients({ limit: 1 }),
      ]);
      setCampaigns(cData.campaigns || []);
      const tpls = tData.templates || [];
      setTemplates(tpls);
      setSegments(sData.segments || []);
      if (!templateId && tpls.length > 0) {
        const preferred = tpls.find((t) => t.approval_status === 'APPROVED') || tpls[0];
        setTemplateId(String(preferred.id));
      }
      setDepartments(pData.departments || []);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  const chosenTemplate = templates.find((t) => String(t.id) === String(templateId));

  function resetForm() {
    setEditingId(null);
    setName('');
    setDescription('');
    setSegmentId('');
    setTargetDepartment('');
    setTargetTag('');
    setScheduledAt('');
    setVarMap({ 1: '{{patient.full_name}}', 2: '{{patient.department}}' });
  }

  function startEdit(c) {
    setEditingId(c.id);
    setName(c.name || '');
    setDescription(c.description || '');
    setTemplateId(String(c.template_id || ''));
    setSegmentId(c.segment_id ? String(c.segment_id) : '');
    setTargetDepartment(c.target_department || '');
    setTargetTag(c.target_tag || '');
    setScheduledAt('');
    try {
      const vars = typeof c.template_variables_json === 'string' ? JSON.parse(c.template_variables_json) : c.template_variables_json;
      setVarMap(vars || {});
    } catch {
      setVarMap({});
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
        description,
        template_id: Number(templateId),
        segment_id: segmentId ? Number(segmentId) : null,
        target_department: segmentId ? '' : targetDepartment || 'ALL',
        target_tag: segmentId ? '' : targetTag,
        scheduled_at: scheduledAt ? new Date(scheduledAt).toISOString() : null,
        template_variables: varMap,
      };
      const res = editingId
        ? await api.updateCampaign(editingId, payload)
        : await api.createCampaign(payload);
      setNotice(editingId ? 'Draft campaign updated.' : 'Draft campaign created. Approve before sending.');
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
      setNotice('Campaign duplicated as draft.');
      setSelectedCampaign(res.campaign);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleSend(id) {
    if (!window.confirm('Enqueue and dispatch this approved campaign to eligible recipients now?')) return;
    setError('');
    setNotice('');
    try {
      const res = await api.sendCampaign(id);
      setNotice(`Campaign queued/dispatched: status = ${res.campaign.status}.`);
      setSelectedCampaign(res.campaign);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCancel(id) {
    setError('');
    try {
      const res = await api.cancelCampaign(id);
      setNotice('Campaign cancelled.');
      setSelectedCampaign(res.campaign);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDelete(id) {
    if (!window.confirm('Delete this campaign?')) return;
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

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Campaigns</h2>
          <p>Draft, preview, explicitly approve, and queue WhatsApp outreach via the MySQL dispatch queue.</p>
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
              <h3 className="card-title">{editingId ? 'Edit Draft Campaign' : 'Create Draft Campaign'}</h3>
              <p className="card-desc">Every campaign requires explicit Hospital Admin approval before sending.</p>
            </div>
            {editingId && <button type="button" className="btn btn-ghost btn-sm" onClick={resetForm}>Cancel Edit</button>}
          </div>

          {templates.length === 0 ? (
            <div className="alert alert-info">Create and approve at least one template first.</div>
          ) : (
            <form onSubmit={handleSubmit}>
              <div className="form-grid">
                <div className="field">
                  <label>Campaign Name *</label>
                  <input className="input" required placeholder="Cardiology Annual Checkup Reminder" value={name} onChange={(e) => setName(e.target.value)} />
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
                  <label>Saved Audience Segment (Optional)</label>
                  <select className="select" value={segmentId} onChange={(e) => setSegmentId(e.target.value)}>
                    <option value="">(Use department/tag filters)</option>
                    {segments.map((s) => (
                      <option key={s.id} value={s.id}>{s.name} ({s.cached_count} eligible)</option>
                    ))}
                  </select>
                </div>
                {!segmentId && (
                  <>
                    <div className="field">
                      <label>Target Department</label>
                      <select className="select" value={targetDepartment} onChange={(e) => setTargetDepartment(e.target.value)}>
                        <option value="">All Departments</option>
                        {departments.map((d) => <option key={d} value={d}>{d}</option>)}
                      </select>
                    </div>
                    <div className="field">
                      <label>Target Tag</label>
                      <input className="input" placeholder="outpatient" value={targetTag} onChange={(e) => setTargetTag(e.target.value)} />
                    </div>
                  </>
                )}
                <div className="field">
                  <label>Schedule Date &amp; Time (Optional)</label>
                  <input className="input" type="datetime-local" value={scheduledAt} onChange={(e) => setScheduledAt(e.target.value)} />
                </div>
                <div className="field">
                  <label>Description</label>
                  <input className="input" placeholder="Internal summary" value={description} onChange={(e) => setDescription(e.target.value)} />
                </div>
              </div>

              {chosenTemplate && chosenTemplate.approval_status !== 'APPROVED' && (
                <div className="alert alert-warning" style={{ marginBottom: 14 }}>
                  <IconAlert size={16} />
                  <span>Only <strong>APPROVED</strong> templates can be used in campaigns.</span>
                </div>
              )}

              {chosenTemplate && chosenTemplate.variable_count > 0 && (
                <div className="card-subtle" style={{ marginBottom: 14 }}>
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

              <button type="submit" className="btn btn-primary" disabled={loading}>
                {loading ? 'Saving…' : editingId ? 'Update Draft Campaign' : 'Save Draft Campaign'}
              </button>
            </form>
          )}
        </section>
      )}

      <section className="card card-flush">
        <div className="card-header">
          <h3 className="card-title">Campaign History ({campaigns.length})</h3>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Campaign</th>
                <th>Template</th>
                <th>Status</th>
                <th className="num">Queued</th>
                <th className="num">Sent</th>
                <th className="num">Deliv.</th>
                <th className="num">Read</th>
                <th className="num">Fail</th>
                <th className="num">Skip</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {campaigns.length === 0 ? (
                <tr><td colSpan={10} className="table-empty">No campaigns created yet.</td></tr>
              ) : (
                campaigns.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <div className="cell-primary">{c.name}</div>
                      <div className="cell-secondary">{c.segment_name ? `Segment: ${c.segment_name}` : c.target_department ? `Dept: ${c.target_department}` : 'All opted-in'}</div>
                    </td>
                    <td><code>{c.template_name}</code></td>
                    <td><span className={statusBadge(c.status)}>{c.status.replaceAll('_', ' ')}</span></td>
                    <td className="num">{c.queued_count ?? 0}</td>
                    <td className="num">{c.sent_count}</td>
                    <td className="num">{c.delivered_count}</td>
                    <td className="num">{c.read_count}</td>
                    <td className="num">{c.failed_count}</td>
                    <td className="num">{c.skipped_count ?? 0}</td>
                    <td>
                      <div className="row-actions">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleInspect(c.id)}>Preview</button>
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
                        {canManage && ['draft', 'pending_approval', 'approved', 'scheduled'].includes(c.status) && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleCancel(c.id)}>Cancel</button>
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
              <h3 className="card-title">Preview &amp; Recipients: {selectedCampaign.name}</h3>
              <p className="card-desc">
                Status: {selectedCampaign.status} · Eligible (Subscribed): {selectedCampaign.total_recipients} · Excluded (Unsubscribed): {selectedCampaign.skipped_opt_out_count ?? 0}
              </p>
            </div>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setSelectedCampaign(null); setPreviewData(null); }}>Close</button>
          </div>

          {previewData && (
            <div className="whatsapp-preview" style={{ marginBottom: 16 }}>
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

          <div className="table-wrap">
            <table>
              <thead><tr><th>Patient</th><th>Phone</th><th>Delivery Status</th><th>Message ID</th><th>Note / Error</th></tr></thead>
              <tbody>
                {(selectedCampaign.recipients || []).map((rec) => (
                  <tr key={rec.id}>
                    <td className="cell-primary">{rec.patient_name}</td>
                    <td className="tabular">{rec.phone_number}</td>
                    <td><span className={statusBadge(rec.delivery_status)}>{rec.delivery_status}</span></td>
                    <td><code style={{ fontSize: 11 }}>{rec.whatsapp_message_id || '—'}</code></td>
                    <td className="muted">{rec.error_message || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
