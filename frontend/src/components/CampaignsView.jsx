import { useEffect, useState } from 'react';
import { api } from '../api/client';

export default function CampaignsView() {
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
        setTemplateId(String(tpls[0].id));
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
      const res = await api.createCampaign({
        name,
        description,
        template_id: Number(templateId),
        target_department: targetDepartment || 'ALL',
        target_tag: targetTag,
        scheduled_at: scheduledAt || null,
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

  function statusBadge(status) {
    if (status === 'completed' || status === 'delivered' || status === 'read') return 'badge badge-success';
    if (status === 'failed' || status === 'cancelled' || status === 'skipped_opt_out') return 'badge badge-danger';
    if (status === 'scheduled' || status === 'running' || status === 'sent') return 'badge badge-info';
    return 'badge badge-neutral';
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      <div className="card">
        <div className="card-header">
          <h3 className="card-title">Create New WhatsApp Campaign</h3>
          <button type="button" className="btn btn-secondary" onClick={handleRunScheduled}>
            Run Due Scheduled Campaigns
          </button>
        </div>

        {templates.length === 0 ? (
          <div className="alert alert-info">
            Create at least one WhatsApp template in the Templates tab before creating a campaign.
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
                    <option key={d} value={d}>
                      {d}
                    </option>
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
                <label>Schedule Date/Time (Optional)</label>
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
                  placeholder="Short campaign summary"
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                />
              </div>
            </div>

            {chosenTemplate && chosenTemplate.variable_count > 0 && (
              <div className="card" style={{ background: '#f8fafc', marginBottom: 14 }}>
                <div style={{ fontWeight: 600, marginBottom: 8 }}>
                  Template Variable Mapping ({chosenTemplate.variable_count} placeholder(s))
                </div>
                <div className="muted" style={{ marginBottom: 10 }}>
                  Use dynamic tokens like <code>{'{{patient.full_name}}'}</code>,{' '}
                  <code>{'{{patient.department}}'}</code>, or enter fixed text.
                </div>
                <div className="form-grid">
                  {Array.from({ length: chosenTemplate.variable_count }, (_, idx) => {
                    const key = String(idx + 1);
                    return (
                      <div className="field" key={key}>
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
              {loading ? 'Creating...' : scheduledAt ? 'Schedule Campaign' : 'Save as Draft'}
            </button>
          </form>
        )}
      </div>

      <div className="card">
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
                <th>Scheduled At</th>
                <th>Counts (Total / Sent / Deliv / Read / Fail)</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {campaigns.length === 0 ? (
                <tr>
                  <td colSpan={6} className="muted">No campaigns yet.</td>
                </tr>
              ) : (
                campaigns.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <strong>{c.name}</strong>
                      {c.target_department && <div className="muted">Dept: {c.target_department}</div>}
                    </td>
                    <td>{c.template_name}</td>
                    <td><span className={statusBadge(c.status)}>{c.status}</span></td>
                    <td>{c.scheduled_at ? String(c.scheduled_at) : 'Immediate'}</td>
                    <td>
                      {c.total_recipients} / {c.sent_count} / {c.delivered_count} / {c.read_count} /{' '}
                      {c.failed_count}
                    </td>
                    <td>
                      <div className="row-actions">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleInspect(c.id)}>
                          Details
                        </button>
                        {(c.status === 'draft' || c.status === 'scheduled') && (
                          <button type="button" className="btn btn-primary btn-sm" onClick={() => handleSend(c.id)}>
                            Send Now
                          </button>
                        )}
                        {(c.status === 'draft' || c.status === 'scheduled') && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleCancel(c.id)}>
                            Cancel
                          </button>
                        )}
                        {(c.status === 'draft' || c.status === 'cancelled') && (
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
      </div>

      {selectedCampaign && (
        <div className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">Campaign Recipients: {selectedCampaign.name}</h3>
              <div className="muted">Status: {selectedCampaign.status}</div>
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
                  <th>WhatsApp Message ID</th>
                  <th>Error / Note</th>
                </tr>
              </thead>
              <tbody>
                {(selectedCampaign.recipients || []).map((rec) => (
                  <tr key={rec.id}>
                    <td>{rec.patient_name}</td>
                    <td>{rec.phone_number}</td>
                    <td><span className={statusBadge(rec.delivery_status)}>{rec.delivery_status}</span></td>
                    <td style={{ fontSize: 12 }}>{rec.whatsapp_message_id || '—'}</td>
                    <td style={{ fontSize: 12 }}>{rec.error_message || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
