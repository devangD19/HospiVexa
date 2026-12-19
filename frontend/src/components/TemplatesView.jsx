import { useEffect, useState } from 'react';
import { api } from '../api/client';

const EMPTY_TEMPLATE = {
  name: '',
  category: 'UTILITY',
  language_code: 'en',
  header_text: '',
  body_text: 'Hello {{1}}, this is a reminder from City Hospital for your {{2}} visit.',
  footer_text: 'Reply STOP to opt out.',
  approval_status: 'APPROVED',
};

export default function TemplatesView() {
  const [templates, setTemplates] = useState([]);
  const [form, setForm] = useState(EMPTY_TEMPLATE);
  const [editingId, setEditingId] = useState(null);
  const [sampleVars, setSampleVars] = useState({ 1: 'Aarav Sharma', 2: 'Cardiology' });
  const [previewResult, setPreviewResult] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function loadTemplates() {
    setError('');
    try {
      const data = await api.getTemplates();
      setTemplates(data.templates || []);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadTemplates();
  }, []);

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
    setNotice('');
    try {
      if (editingId) {
        await api.updateTemplate(editingId, form);
        setNotice('Template updated.');
      } else {
        await api.createTemplate(form);
        setNotice('Template created.');
      }
      setForm(EMPTY_TEMPLATE);
      setEditingId(null);
      loadTemplates();
    } catch (err) {
      setError(err.message);
    }
  }

  function handleEdit(tpl) {
    setEditingId(tpl.id);
    setForm({
      name: tpl.name,
      category: tpl.category,
      language_code: tpl.language_code,
      header_text: tpl.header_text || '',
      body_text: tpl.body_text,
      footer_text: tpl.footer_text || '',
      approval_status: tpl.approval_status,
    });
  }

  async function handleDelete(tpl) {
    if (!window.confirm(`Delete template "${tpl.name}"?`)) return;
    setError('');
    try {
      await api.deleteTemplate(tpl.id);
      setNotice('Template deleted.');
      loadTemplates();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handlePreview(tpl) {
    setError('');
    try {
      const res = await api.previewTemplate(tpl.id, sampleVars);
      setPreviewResult(res);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleSyncFromMeta() {
    setError('');
    setNotice('');
    try {
      const res = await api.syncWhatsappTemplates();
      setNotice(res.message);
      loadTemplates();
    } catch (err) {
      setError(err.message);
    }
  }

  function statusBadge(status) {
    if (status === 'APPROVED') return 'badge badge-success';
    if (status === 'REJECTED') return 'badge badge-danger';
    if (status === 'PENDING') return 'badge badge-warning';
    return 'badge badge-neutral';
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      <div className="card">
        <div className="card-header">
          <h3 className="card-title">{editingId ? 'Edit WhatsApp Template' : 'Create WhatsApp Template'}</h3>
          <button type="button" className="btn btn-secondary" onClick={handleSyncFromMeta}>
            Sync Templates from Meta
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          <div className="form-grid">
            <div className="field">
              <label>Template Name (lowercase &amp; underscores) *</label>
              <input
                className="input"
                required
                placeholder="appointment_reminder"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Category</label>
              <select
                className="select"
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })}
              >
                <option value="UTILITY">UTILITY</option>
                <option value="MARKETING">MARKETING</option>
                <option value="AUTHENTICATION">AUTHENTICATION</option>
              </select>
            </div>
            <div className="field">
              <label>Language Code</label>
              <input
                className="input"
                value={form.language_code}
                onChange={(e) => setForm({ ...form, language_code: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Approval Status</label>
              <select
                className="select"
                value={form.approval_status}
                onChange={(e) => setForm({ ...form, approval_status: e.target.value })}
              >
                <option value="APPROVED">APPROVED</option>
                <option value="PENDING">PENDING</option>
                <option value="DRAFT">DRAFT</option>
                <option value="REJECTED">REJECTED</option>
              </select>
            </div>
          </div>

          <div className="field">
            <label>Header Text (Optional)</label>
            <input
              className="input"
              value={form.header_text}
              onChange={(e) => setForm({ ...form, header_text: e.target.value })}
              placeholder="City Hospital Reminder"
            />
          </div>

          <div className="field">
            <label>Body Text (use sequential placeholders like {'{{1}}'}, {'{{2}}'}) *</label>
            <textarea
              className="textarea"
              rows={3}
              required
              value={form.body_text}
              onChange={(e) => setForm({ ...form, body_text: e.target.value })}
            />
          </div>

          <div className="field">
            <label>Footer Text (Optional)</label>
            <input
              className="input"
              value={form.footer_text}
              onChange={(e) => setForm({ ...form, footer_text: e.target.value })}
            />
          </div>

          <div className="row-actions">
            <button type="submit" className="btn btn-primary">
              {editingId ? 'Save Template' : 'Create Template'}
            </button>
            {editingId && (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => {
                  setEditingId(null);
                  setForm(EMPTY_TEMPLATE);
                }}
              >
                Cancel Edit
              </button>
            )}
          </div>
        </form>
      </div>

      <div className="card">
        <div className="card-header">
          <h3 className="card-title">Saved Templates ({templates.length})</h3>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Category</th>
                <th>Language</th>
                <th>Vars</th>
                <th>Status</th>
                <th>Body</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {templates.length === 0 ? (
                <tr>
                  <td colSpan={7} className="muted">No templates created yet.</td>
                </tr>
              ) : (
                templates.map((t) => (
                  <tr key={t.id}>
                    <td><strong>{t.name}</strong></td>
                    <td>{t.category}</td>
                    <td>{t.language_code}</td>
                    <td>{t.variable_count}</td>
                    <td><span className={statusBadge(t.approval_status)}>{t.approval_status}</span></td>
                    <td style={{ maxWidth: 320 }}>{t.body_text}</td>
                    <td>
                      <div className="row-actions">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => handlePreview(t)}>
                          Preview
                        </button>
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleEdit(t)}>
                          Edit
                        </button>
                        <button type="button" className="btn btn-danger btn-sm" onClick={() => handleDelete(t)}>
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {previewResult && (
        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Message Preview: {previewResult.name}</h3>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setPreviewResult(null)}>
              Close Preview
            </button>
          </div>
          <div className="form-grid" style={{ marginBottom: 14 }}>
            <div className="field">
              <label>Sample {'{{1}}'}</label>
              <input
                className="input"
                value={sampleVars[1] || ''}
                onChange={(e) => setSampleVars({ ...sampleVars, 1: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Sample {'{{2}}'}</label>
              <input
                className="input"
                value={sampleVars[2] || ''}
                onChange={(e) => setSampleVars({ ...sampleVars, 2: e.target.value })}
              />
            </div>
          </div>
          <div className="whatsapp-preview">
            <div className="whatsapp-bubble">
              {previewResult.rendered.header && <div className="wa-header">{previewResult.rendered.header}</div>}
              <div>{previewResult.rendered.body}</div>
              {previewResult.rendered.footer && <div className="wa-footer">{previewResult.rendered.footer}</div>}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
