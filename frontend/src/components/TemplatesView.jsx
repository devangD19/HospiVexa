import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { canApproveTemplates, canEditTemplates } from '../utils/roles';
import { IconAlert, IconCheckCircle } from './Icons';

const EMPTY_TEMPLATE = {
  name: '',
  category: 'UTILITY',
  language_code: 'en',
  header_text: '',
  body_text: 'Hello {{1}}, this is a reminder from City Hospital for your {{2}} visit.',
  footer_text: 'Reply STOP to opt out.',
  approval_status: 'DRAFT',
};

function statusBadge(status) {
  if (status === 'APPROVED') return 'badge badge-sage';
  if (status === 'REJECTED') return 'badge badge-terracotta';
  if (status === 'PENDING') return 'badge badge-ochre';
  return 'badge badge-neutral';
}

export default function TemplatesView({ admin }) {
  const [templates, setTemplates] = useState([]);
  const [form, setForm] = useState(EMPTY_TEMPLATE);
  const [editingId, setEditingId] = useState(null);
  const [sampleVars, setSampleVars] = useState({ 1: 'Aarav Sharma', 2: 'Cardiology' });
  const [previewResult, setPreviewResult] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const canEdit = canEditTemplates(admin?.role);
  const canApprove = canApproveTemplates(admin?.role);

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
        setNotice('Template saved.');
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
      setPreviewResult({ ...res, _tpl: tpl });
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

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Message Templates</h2>
          <p>Author and preview structured WhatsApp templates before submitting for Meta approval.</p>
        </div>
        {canApprove && (
          <button type="button" className="btn btn-secondary" onClick={handleSyncFromMeta}>
            Sync from Meta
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

      <div className="grid-sidebar-split">
        <section className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">{canEdit ? (editingId ? 'Edit Template' : 'Create Template') : 'Template Authoring'}</h3>
              <p className="card-desc">
                {canEdit
                  ? <>Header and body placeholders are numbered sequentially starting at <code>{'{{1}}'}</code>.</>
                  : 'Your Viewer / Staff role has read-only access to message templates.'}
              </p>
            </div>
          </div>

          {canEdit ? (
            <form onSubmit={handleSubmit}>
            <div className="form-grid">
              <div className="field">
                <label>Template Name *</label>
                <input
                  className="input"
                  required
                  placeholder="appointment_reminder"
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                />
                <span className="field-hint">Lowercase letters, numbers, and underscores only.</span>
              </div>
              <div className="field">
                <label>Category</label>
                <select
                  className="select"
                  value={form.category}
                  onChange={(e) => setForm({ ...form, category: e.target.value })}
                >
                  <option value="UTILITY">Utility</option>
                  <option value="MARKETING">Marketing</option>
                  <option value="AUTHENTICATION">Authentication</option>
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
                  <option value="DRAFT">Draft</option>
                  <option value="PENDING">Pending</option>
                  {canApprove && <option value="APPROVED">Approved</option>}
                  {canApprove && <option value="REJECTED">Rejected</option>}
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
              <label>Body Text *</label>
              <textarea
                className="textarea"
                rows={4}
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
          ) : (
            <div className="alert alert-info">
              Contact a Campaign Manager or Hospital Admin to create or edit WhatsApp templates.
            </div>
          )}
        </section>

        <aside className="card">
          <div className="card-header" style={{ marginBottom: 12 }}>
            <div>
              <h3 className="card-title">
                {previewResult ? `Preview: ${previewResult.name}` : 'WhatsApp Bubble Preview'}
              </h3>
              <p className="card-desc">
                {previewResult
                  ? 'Rendered using the sample values below.'
                  : 'Select Preview on any saved template, or inspect your current draft.'}
              </p>
            </div>
            {previewResult && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setPreviewResult(null)}>
                Reset
              </button>
            )}
          </div>

          <div className="form-grid" style={{ marginBottom: 10 }}>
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
              {(previewResult?._tpl?.header_text ?? form.header_text) && (
                <div className="wa-header">
                  {String(previewResult?._tpl?.header_text ?? form.header_text)
                    .replaceAll('{{1}}', sampleVars[1] || '{{1}}')
                    .replaceAll('{{2}}', sampleVars[2] || '{{2}}')}
                </div>
              )}
              <div>
                {String(previewResult?._tpl?.body_text ?? form.body_text)
                  .replaceAll('{{1}}', sampleVars[1] || '{{1}}')
                  .replaceAll('{{2}}', sampleVars[2] || '{{2}}')}
              </div>
              {(previewResult?._tpl?.footer_text ?? form.footer_text) && (
                <div className="wa-footer">
                  {previewResult?._tpl?.footer_text ?? form.footer_text}
                </div>
              )}
            </div>
          </div>
        </aside>
      </div>

      <section className="card card-flush">
        <div className="card-header">
          <h3 className="card-title">Saved Templates ({templates.length})</h3>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Category</th>
                <th>Lang</th>
                <th className="num">Vars</th>
                <th>Status</th>
                <th>Body</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {templates.length === 0 ? (
                <tr>
                  <td colSpan={7} className="table-empty">No templates saved yet.</td>
                </tr>
              ) : (
                templates.map((t) => (
                  <tr key={t.id}>
                    <td><code>{t.name}</code></td>
                    <td>{t.category}</td>
                    <td>{t.language_code}</td>
                    <td className="num">{t.variable_count}</td>
                    <td><span className={statusBadge(t.approval_status)}>{t.approval_status}</span></td>
                    <td style={{ maxWidth: 340, color: 'var(--text-secondary)' }}>{t.body_text}</td>
                    <td>
                      <div className="row-actions">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => handlePreview(t)}>
                          Preview
                        </button>
                        {canEdit && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleEdit(t)}>
                            Edit
                          </button>
                        )}
                        {canApprove && (
                          <button type="button" className="btn btn-danger btn-sm" onClick={() => handleDelete(t)}>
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
    </div>
  );
}
