import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { canDeleteRecords, canManageCampaigns } from '../utils/roles';
import { IconAlert, IconCheckCircle } from './Icons';

function statusBadge(status) {
  if (status === 'completed' || status === 'delivered' || status === 'read') return 'badge badge-sage';
  if (status === 'failed' || status === 'cancelled' || status === 'skipped_opt_out') return 'badge badge-terracotta';
  if (status === 'scheduled' || status === 'running' || status === 'sent') return 'badge badge-slate';
  return 'badge badge-neutral';
}

export default function CampaignsView({ admin }) {
  const [campaigns, setCampaigns] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [selectedCampaign, setSelectedCampaign] = useState(null);

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [templateId, setTemplateId] = useState('');
  const [targetDepartment, setTargetDepartment] = useState('');
  const [targetTag, setTargetTag] = useState('');
  const [scheduledAt, setScheduledAt] = useState('');
  const [varMap, setVarMap] = useState({ 1: '{{patient.full_name}}', 2: '{{patient.department}}' });

  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(false);

  const canDispatch = canManageCampaigns(admin?.role);
  const canDelete = canDeleteRecords(admin?.role);

  async function loadAll() {
    setError('');
    try {
      const [cData, tData, pData] = await Promise.all([
        api.getCampaigns({ limit: 30 }),
        api.getTemplates(),
        api.getPatients({ limit: 1 }),
      ]);
      setCampaigns(cData.campaigns || []);
      const tpls = tData.templates || [];
      setTemplates(tpls);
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

  async function handleCreate(e) {
    e.preventDefault();
    setError('');
    setNotice('');
    setLoading(true);
    try {
      const isoSchedule = scheduledAt ? new Date(scheduledAt).toISOString() : null;
      const res = await api.createCampaign({
        name,
        description,
        template_id: Number(templateId),
        target_department: targetDepartment || 'ALL',
        target_tag: targetTag,
        scheduled_at: isoSchedule,
        template_variables: varMap,
      });
      setNotice(`Campaign "${res.campaign.name}" created (${res.campaign.status}).`);
      setName('');
      setDescription('');
      setScheduledAt('');
      setSelectedCampaign(res.campaign);
      loadAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleInspect(id) {
    setError('');
    try {
      const res = await api.getCampaign(id);
      setSelectedCampaign(res.campaign);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleSend(id) {
    if (!window.confirm('Dispatch this campaign to all opted-in pending recipients now?')) return;
    setError('');
    setNotice('');
    try {
      const res = await api.sendCampaign(id);
      setNotice(`Campaign dispatched: status = ${res.campaign.status}.`);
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
          <p>Target opted-in patient audiences using approved WhatsApp message templates.</p>
        </div>
        {canDispatch && (
          <button type="button" className="btn btn-secondary" onClick={handleRunScheduled}>
            Process Due Scheduled
          </button>
        )}
      </div>

      {error && (
        <div className="alert alert-error">
          <IconAlert size={16} />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="alert alert-success">
          <IconCheckCircle size={16} />
          <span>{notice}</span>
        </div>
      )}

      {canDispatch && (
        <section className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">Create New Campaign</h3>
              <p className="card-desc">Scheduled times are converted to UTC automatically before storage.</p>
            </div>
          </div>

          {templates.length === 0 ? (
            <div className="alert alert-info">
              Create and approve at least one template in Message Templates before creating a campaign.
            </div>
          ) : (
            <form onSubmit={handleCreate}>
            <div className="form-grid">
              <div className="field">
                <label>Campaign Name *</label>
                <input
                  className="input"
                  required
                  placeholder="Cardiology Annual Checkup Reminder"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </div>
              <div className="field">
                <label>WhatsApp Template *</label>
                <select
                  className="select"
                  value={templateId}
                  onChange={(e) => setTemplateId(e.target.value)}
                >
                  {templates.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name} ({t.language_code} · {t.approval_status})
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label>Target Department (Opted-In Only)</label>
                <select
                  className="select"
                  value={targetDepartment}
                  onChange={(e) => setTargetDepartment(e.target.value)}
                >
                  <option value="">All Departments</option>
                  {departments.map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label>Target Tag Filter (Optional)</label>
                <input
                  className="input"
                  placeholder="outpatient"
                  value={targetTag}
                  onChange={(e) => setTargetTag(e.target.value)}
                />
              </div>
              <div className="field">
                <label>Schedule Date &amp; Time (Optional)</label>
                <input
                  className="input"
                  type="datetime-local"
                  value={scheduledAt}
                  onChange={(e) => setScheduledAt(e.target.value)}
                />
              </div>
              <div className="field">
                <label>Description</label>
                <input
                  className="input"
                  placeholder="Short internal summary"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                />
              </div>
            </div>

            {chosenTemplate && chosenTemplate.approval_status !== 'APPROVED' && (
              <div className="alert alert-warning" style={{ marginBottom: 14 }}>
                <IconAlert size={16} />
                <span>
                  Selected template is currently <strong>{chosenTemplate.approval_status}</strong>. Only{' '}
                  <strong>APPROVED</strong> templates can be used in campaigns.
                </span>
              </div>
            )}

            {chosenTemplate && chosenTemplate.variable_count > 0 && (
              <div className="card-subtle" style={{ marginBottom: 14 }}>
                <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 4 }}>
                  Template Variable Mapping ({chosenTemplate.variable_count} placeholder(s))
                </div>
                <div className="muted" style={{ marginBottom: 12 }}>
                  Available tokens: <code>{'{{patient.full_name}}'}</code>,{' '}
                  <code>{'{{patient.department}}'}</code>, <code>{'{{patient.patient_code}}'}</code>, or static text.
                </div>
                <div className="form-grid">
                  {Array.from({ length: chosenTemplate.variable_count }, (_, idx) => {
                    const key = String(idx + 1);
                    return (
                      <div className="field" key={key} style={{ marginBottom: 0 }}>
                        <label>Variable {`{{${key}}}`}</label>
                        <input
                          className="input"
                          value={varMap[key] || ''}
                          onChange={(e) => setVarMap({ ...varMap, [key]: e.target.value })}
                          placeholder="{{patient.full_name}}"
                        />
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            <button type="submit" className="btn btn-primary" disabled={loading}>
              {loading ? 'Creating…' : scheduledAt ? 'Schedule Campaign' : 'Save Draft Campaign'}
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
                <th>Scheduled (UTC)</th>
                <th className="num">Total</th>
                <th className="num">Sent</th>
                <th className="num">Deliv.</th>
                <th className="num">Read</th>
                <th className="num">Fail</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {campaigns.length === 0 ? (
                <tr>
                  <td colSpan={10} className="table-empty">No campaigns created yet.</td>
                </tr>
              ) : (
                campaigns.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <div className="cell-primary">{c.name}</div>
                      {c.target_department && <div className="cell-secondary">Dept: {c.target_department}</div>}
                    </td>
                    <td><code>{c.template_name}</code></td>
                    <td><span className={statusBadge(c.status)}>{c.status}</span></td>
                    <td className="muted tabular">{c.scheduled_at ? String(c.scheduled_at) : 'Immediate'}</td>
                    <td className="num">{c.total_recipients}</td>
                    <td className="num">{c.sent_count}</td>
                    <td className="num">{c.delivered_count}</td>
                    <td className="num">{c.read_count}</td>
                    <td className="num">{c.failed_count}</td>
                    <td>
                      <div className="row-actions">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleInspect(c.id)}>
                          Details
                        </button>
                        {canDispatch && (c.status === 'draft' || c.status === 'scheduled') && (
                          <button type="button" className="btn btn-primary btn-sm" onClick={() => handleSend(c.id)}>
                            Send
                          </button>
                        )}
                        {canDispatch && (c.status === 'draft' || c.status === 'scheduled') && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleCancel(c.id)}>
                            Cancel
                          </button>
                        )}
                        {canDelete && (c.status === 'draft' || c.status === 'cancelled') && (
                          <button type="button" className="btn btn-danger btn-sm" onClick={() => handleDelete(c.id)}>
                            Delete
                          </button>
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
        <section className="card card-flush">
          <div className="card-header">
            <div>
              <h3 className="card-title">Recipients: {selectedCampaign.name}</h3>
              <p className="card-desc">Status: {selectedCampaign.status}</p>
            </div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setSelectedCampaign(null)}>
              Close
            </button>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Patient</th>
                  <th>Phone</th>
                  <th>Delivery Status</th>
                  <th>Message ID</th>
                  <th>Note / Error</th>
                </tr>
              </thead>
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
