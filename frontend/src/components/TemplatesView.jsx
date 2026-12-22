import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { canApproveTemplates, canEditTemplates } from '../utils/roles';
import { IconAlert, IconCheckCircle } from './Icons';

const DEFAULT_CATEGORIES = [
  'General Hospital Updates',
  'Appointment Reminders',
  'Health Awareness',
  'Follow-up Messages',
  'Preventive Healthcare',
  'Seasonal Campaigns',
  'Hospital Announcements',
  'Offers and Events',
];

const EMPTY_TEMPLATE = {
  name: '',
  category: 'UTILITY',
  use_case_category: 'General Hospital Updates',
  language_code: 'en',
  header_text: '',
  body_text: 'Hello {{1}}, this is a reminder from our hospital for your {{2}} visit.',
  footer_text: 'Reply STOP to opt out.',
  buttons: [],
  approval_status: 'DRAFT',
};

const ORIGIN_LABELS = {
  local: 'Local',
  platform_copy: 'Library Copy',
  meta_synced: 'Meta Synced',
};

function statusBadge(status) {
  if (status === 'APPROVED') return 'badge badge-sage';
  if (status === 'REJECTED' || status === 'DISABLED') return 'badge badge-terracotta';
  if (status === 'PENDING' || status === 'SUBMITTED' || status === 'PAUSED') return 'badge badge-ochre';
  return 'badge badge-neutral';
}

function renderHighlighted(text, sampleVars) {
  const parts = String(text || '').split(/(\{\{\d+\}\})/g);
  return parts.map((part, idx) => {
    const match = part.match(/^\{\{(\d+)\}\}$/);
    if (!match) return <span key={idx}>{part}</span>;
    const val = sampleVars[match[1]];
    return (
      <span
        key={idx}
        style={{
          background: '#E7EFE9',
          color: '#28463A',
          padding: '0 4px',
          borderRadius: 3,
          fontWeight: 600,
        }}
      >
        {val || part}
      </span>
    );
  });
}

export default function TemplatesView({ admin }) {
  const [activeTab, setActiveTab] = useState('mine'); // 'mine' | 'library'
  const [templates, setTemplates] = useState([]);
  const [libraryTemplates, setLibraryTemplates] = useState([]);
  const [categories, setCategories] = useState(DEFAULT_CATEGORIES);

  const [search, setSearch] = useState('');
  const [useCaseFilter, setUseCaseFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [showArchived, setShowArchived] = useState(false);

  const [form, setForm] = useState(EMPTY_TEMPLATE);
  const [editingId, setEditingId] = useState(null);
  const [sampleVars, setSampleVars] = useState({ 1: 'Aarav Sharma', 2: 'Cardiology' });
  const [previewResult, setPreviewResult] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const canEdit = canEditTemplates(admin?.role);
  const canApprove = canApproveTemplates(admin?.role);

  async function loadMyTemplates() {
    setError('');
    try {
      const data = await api.getTemplates({
        search,
        use_case_category: useCaseFilter,
        approval_status: statusFilter,
        include_archived: showArchived ? 'true' : '',
      });
      setTemplates(data.templates || []);
      if (data.categories?.length) setCategories(data.categories);
    } catch (err) {
      setError(err.message);
    }
  }

  async function loadLibrary() {
    setError('');
    try {
      const data = await api.getSharedTemplateLibrary({
        search,
        use_case_category: useCaseFilter,
      });
      setLibraryTemplates(data.templates || []);
      if (data.categories?.length) setCategories(data.categories);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    if (activeTab === 'mine') {
      loadMyTemplates();
    } else {
      loadLibrary();
    }
  }, [activeTab, useCaseFilter, statusFilter, showArchived]);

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
        setNotice('Template saved as Local Draft.');
      }
      setForm(EMPTY_TEMPLATE);
      setEditingId(null);
      loadMyTemplates();
    } catch (err) {
      setError(err.message);
    }
  }

  function handleEdit(tpl) {
    setActiveTab('mine');
    setEditingId(tpl.id);
    setForm({
      name: tpl.name,
      category: tpl.category,
      use_case_category: tpl.use_case_category || 'General Hospital Updates',
      language_code: tpl.language_code,
      header_text: tpl.header_text || '',
      body_text: tpl.body_text,
      footer_text: tpl.footer_text || '',
      buttons: tpl.buttons || [],
      approval_status: tpl.approval_status,
    });
  }

  function addButton() {
    if ((form.buttons || []).length >= 3) return;
    setForm({
      ...form,
      buttons: [...(form.buttons || []), { type: 'QUICK_REPLY', text: '' }],
    });
  }

  function updateButton(idx, patch) {
    const next = [...(form.buttons || [])];
    next[idx] = { ...next[idx], ...patch };
    setForm({ ...form, buttons: next });
  }

  function removeButton(idx) {
    setForm({ ...form, buttons: (form.buttons || []).filter((_, i) => i !== idx) });
  }

  async function handleDuplicate(tpl) {
    setError('');
    setNotice('');
    try {
      const res = await api.duplicateTemplate(tpl.id);
      setNotice(res.message);
      loadMyTemplates();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleArchiveToggle(tpl) {
    setError('');
    setNotice('');
    try {
      const res = tpl.is_archived ? await api.restoreTemplate(tpl.id) : await api.archiveTemplate(tpl.id);
      setNotice(res.message);
      loadMyTemplates();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDelete(tpl) {
    if (!window.confirm(`Delete template "${tpl.name}"?`)) return;
    setError('');
    try {
      await api.deleteTemplate(tpl.id);
      setNotice('Template deleted.');
      loadMyTemplates();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleSubmitToMeta(tpl) {
    setError('');
    setNotice('');
    try {
      const res = await api.submitTemplateToMeta(tpl.id);
      setNotice(res.message);
      loadMyTemplates();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCopyFromLibrary(tpl) {
    setError('');
    setNotice('');
    try {
      const res = await api.copySharedTemplate(tpl.id);
      setNotice(`Copied "${tpl.name}" into My Templates as "${res.template.name}" (Local Draft).`);
      setActiveTab('mine');
      loadMyTemplates();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handlePreview(tpl) {
    setError('');
    if (activeTab === 'library') {
      setPreviewResult({ name: tpl.name, _tpl: tpl });
      return;
    }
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
      loadMyTemplates();
    } catch (err) {
      setError(err.message);
    }
  }

  const previewTarget = previewResult?._tpl || form;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Message Templates</h2>
          <p>
            Manage your hospital’s private templates or copy starter templates from the Platform Library.
            Only Meta-approved templates can be dispatched in campaigns.
          </p>
        </div>
        {canApprove && (
          <button type="button" className="btn btn-secondary" onClick={handleSyncFromMeta}>
            Sync from Meta
          </button>
        )}
      </div>

      <div className="toolbar">
        <button
          type="button"
          className={`btn btn-sm ${activeTab === 'mine' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setActiveTab('mine')}
        >
          My Templates ({templates.length})
        </button>
        {canEdit && (
          <button
            type="button"
            className={`btn btn-sm ${activeTab === 'library' ? 'btn-primary' : 'btn-secondary'}`}
            onClick={() => setActiveTab('library')}
          >
            Platform Library
          </button>
        )}
      </div>

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}
      {notice && <div className="alert alert-success"><IconCheckCircle size={16} /><span>{notice}</span></div>}

      <div className="grid-sidebar-split">
        {activeTab === 'mine' ? (
          <section className="card">
            <div className="card-header">
              <div>
                <h3 className="card-title">{editingId ? 'Edit Template' : 'Create Local Template'}</h3>
                <p className="card-desc">
                  Placeholders are numbered sequentially starting at <code>{'{{1}}'}</code>. Local drafts are never marked Meta-approved automatically.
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
                    <label>Use-Case Category</label>
                    <select
                      className="select"
                      value={form.use_case_category}
                      onChange={(e) => setForm({ ...form, use_case_category: e.target.value })}
                    >
                      {categories.map((c) => <option key={c} value={c}>{c}</option>)}
                    </select>
                  </div>
                  <div className="field">
                    <label>Meta Template Type</label>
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
                    <label>Status</label>
                    <select
                      className="select"
                      value={form.approval_status}
                      onChange={(e) => setForm({ ...form, approval_status: e.target.value })}
                    >
                      <option value="DRAFT">Local Draft</option>
                      <option value="PENDING">Pending</option>
                      <option value="SUBMITTED">Submitted</option>
                      {canApprove && <option value="APPROVED">Approved (Meta)</option>}
                      {canApprove && <option value="REJECTED">Rejected</option>}
                      {canApprove && <option value="PAUSED">Paused</option>}
                      {canApprove && <option value="DISABLED">Disabled</option>}
                    </select>
                  </div>
                </div>

                <div className="field">
                  <label>Header Text (Optional)</label>
                  <input
                    className="input"
                    value={form.header_text}
                    onChange={(e) => setForm({ ...form, header_text: e.target.value })}
                    placeholder="Hospital Reminder"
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
                    placeholder="Reply STOP to opt out."
                  />
                </div>

                <div className="field">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                    <label style={{ margin: 0 }}>Buttons (Optional, max 3)</label>
                    <button type="button" className="btn btn-secondary btn-sm" onClick={addButton} disabled={(form.buttons || []).length >= 3}>
                      + Add Button
                    </button>
                  </div>
                  {(form.buttons || []).map((b, idx) => (
                    <div key={idx} style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 6 }}>
                      <select
                        className="select"
                        style={{ maxWidth: 145 }}
                        value={b.type}
                        onChange={(e) => updateButton(idx, { type: e.target.value })}
                      >
                        <option value="QUICK_REPLY">Quick Reply</option>
                        <option value="URL">Website URL</option>
                        <option value="PHONE_NUMBER">Call Phone</option>
                      </select>
                      <input
                        className="input"
                        style={{ flex: 1, minWidth: 130 }}
                        placeholder="Button text (max 25 chars)"
                        value={b.text || ''}
                        onChange={(e) => updateButton(idx, { text: e.target.value })}
                      />
                      {b.type === 'URL' && (
                        <input
                          className="input"
                          style={{ flex: 1, minWidth: 160 }}
                          placeholder="https://hospital.org"
                          value={b.url || ''}
                          onChange={(e) => updateButton(idx, { url: e.target.value })}
                        />
                      )}
                      {b.type === 'PHONE_NUMBER' && (
                        <input
                          className="input"
                          style={{ maxWidth: 150 }}
                          placeholder="+919876543210"
                          value={b.phone_number || ''}
                          onChange={(e) => updateButton(idx, { phone_number: e.target.value })}
                        />
                      )}
                      <button type="button" className="btn btn-ghost btn-sm" onClick={() => removeButton(idx)}>Remove</button>
                    </div>
                  ))}
                </div>

                <div className="row-actions">
                  <button type="submit" className="btn btn-primary">
                    {editingId ? 'Save Template' : 'Create Local Draft'}
                  </button>
                  {editingId && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => { setEditingId(null); setForm(EMPTY_TEMPLATE); }}
                    >
                      Cancel Edit
                    </button>
                  )}
                </div>
              </form>
            ) : (
              <div className="alert alert-info">
                Your role does not permit creating or editing templates.
              </div>
            )}
          </section>
        ) : (
          <section className="card card-flush">
            <div className="card-header">
              <form onSubmit={(e) => { e.preventDefault(); loadLibrary(); }} className="toolbar" style={{ width: '100%' }}>
                <input className="input" style={{ maxWidth: 220 }} placeholder="Search library…" value={search} onChange={(e) => setSearch(e.target.value)} />
                <select className="select" style={{ maxWidth: 210 }} value={useCaseFilter} onChange={(e) => setUseCaseFilter(e.target.value)}>
                  <option value="">All Categories</option>
                  {categories.map((c) => <option key={c} value={c}>{c}</option>)}
                </select>
                <button type="submit" className="btn btn-secondary btn-sm">Filter</button>
              </form>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Template</th>
                    <th>Category</th>
                    <th>Type</th>
                    <th>Message</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {libraryTemplates.length === 0 ? (
                    <tr><td colSpan={5} className="table-empty">No published platform templates found.</td></tr>
                  ) : (
                    libraryTemplates.map((t) => (
                      <tr key={t.id}>
                        <td><code>{t.name}</code><div className="cell-secondary">{t.language_code}</div></td>
                        <td>{t.use_case_category}</td>
                        <td><span className="badge badge-neutral">{t.meta_category}</span></td>
                        <td style={{ maxWidth: 280, color: 'var(--text-secondary)' }}>{t.body_text}</td>
                        <td>
                          <div className="row-actions">
                            <button type="button" className="btn btn-secondary btn-sm" onClick={() => handlePreview(t)}>Preview</button>
                            <button type="button" className="btn btn-primary btn-sm" onClick={() => handleCopyFromLibrary(t)}>Copy to Workspace</button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}

        <aside className="card">
          <div className="card-header" style={{ marginBottom: 12 }}>
            <div>
              <h3 className="card-title">{previewResult ? `Preview: ${previewResult.name}` : 'WhatsApp Bubble Preview'}</h3>
              <p className="card-desc">Variables are highlighted. Enter sample values below.</p>
            </div>
            {previewResult && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setPreviewResult(null)}>Reset</button>
            )}
          </div>

          <div className="form-grid" style={{ marginBottom: 10 }}>
            <div className="field">
              <label>Sample {'{{1}}'}</label>
              <input className="input" value={sampleVars[1] || ''} onChange={(e) => setSampleVars({ ...sampleVars, 1: e.target.value })} />
            </div>
            <div className="field">
              <label>Sample {'{{2}}'}</label>
              <input className="input" value={sampleVars[2] || ''} onChange={(e) => setSampleVars({ ...sampleVars, 2: e.target.value })} />
            </div>
          </div>

          <div className="whatsapp-preview">
            <div className="whatsapp-bubble">
              {previewTarget.header_text && (
                <div className="wa-header">{renderHighlighted(previewTarget.header_text, sampleVars)}</div>
              )}
              <div>{renderHighlighted(previewTarget.body_text, sampleVars)}</div>
              {previewTarget.footer_text && (
                <div className="wa-footer">{previewTarget.footer_text}</div>
              )}
              {(previewTarget.buttons || []).length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 4, marginTop: 8, paddingTop: 6, borderTop: '1px solid #DCE5DD' }}>
                  {previewTarget.buttons.map((b, i) => (
                    <div key={i} style={{ textAlign: 'center', fontSize: 12, fontWeight: 600, color: '#3F6A58', padding: '3px 0' }}>
                      {b.text || `[${b.type}]`}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </aside>
      </div>

      {activeTab === 'mine' && (
        <section className="card card-flush">
          <div className="card-header">
            <form onSubmit={(e) => { e.preventDefault(); loadMyTemplates(); }} className="toolbar" style={{ width: '100%' }}>
              <input className="input" style={{ maxWidth: 210 }} placeholder="Search my templates…" value={search} onChange={(e) => setSearch(e.target.value)} />
              <select className="select" style={{ maxWidth: 200 }} value={useCaseFilter} onChange={(e) => setUseCaseFilter(e.target.value)}>
                <option value="">All Categories</option>
                {categories.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
              <select className="select" style={{ maxWidth: 155 }} value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                <option value="">All Statuses</option>
                <option value="DRAFT">Local Draft</option>
                <option value="PENDING">Pending</option>
                <option value="SUBMITTED">Submitted</option>
                <option value="APPROVED">Approved</option>
                <option value="REJECTED">Rejected</option>
                <option value="PAUSED">Paused</option>
                <option value="DISABLED">Disabled</option>
              </select>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12.5 }}>
                <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
                Show archived
              </label>
              <button type="submit" className="btn btn-secondary btn-sm">Filter</button>
            </form>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name / Origin</th>
                  <th>Category</th>
                  <th>Type / Lang</th>
                  <th>Status</th>
                  <th>Body</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {templates.length === 0 ? (
                  <tr><td colSpan={6} className="table-empty">No templates saved yet.</td></tr>
                ) : (
                  templates.map((t) => (
                    <tr key={t.id}>
                      <td>
                        <code>{t.name}</code>
                        <div className="cell-secondary">
                          {ORIGIN_LABELS[t.template_origin] || 'Local'}
                          {t.is_archived ? ' · Archived' : ''}
                        </div>
                      </td>
                      <td>{t.use_case_category}</td>
                      <td>{t.category}<div className="cell-secondary">{t.language_code} · {t.variable_count} var(s)</div></td>
                      <td>
                        <span className={statusBadge(t.approval_status)}>
                          {t.approval_status === 'DRAFT' ? 'LOCAL DRAFT' : t.approval_status}
                        </span>
                      </td>
                      <td style={{ maxWidth: 280, color: 'var(--text-secondary)' }}>{t.body_text}</td>
                      <td>
                        <div className="row-actions">
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handlePreview(t)}>Preview</button>
                          {canEdit && (
                            <>
                              <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleEdit(t)}>Edit</button>
                              <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleDuplicate(t)}>Duplicate</button>
                              <button type="button" className="btn btn-ghost btn-sm" onClick={() => handleArchiveToggle(t)}>
                                {t.is_archived ? 'Restore' : 'Archive'}
                              </button>
                            </>
                          )}
                          {canApprove && !t.is_archived && t.approval_status === 'DRAFT' && (
                            <button type="button" className="btn btn-primary btn-sm" onClick={() => handleSubmitToMeta(t)}>
                              Submit to Meta
                            </button>
                          )}
                          {canApprove && (
                            <button type="button" className="btn btn-danger btn-sm" onClick={() => handleDelete(t)}>Delete</button>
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
      )}
    </div>
  );
}
