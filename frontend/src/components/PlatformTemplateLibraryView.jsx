import { useEffect, useState } from 'react';
import { api } from '../api/client';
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

const EMPTY_FORM = {
  name: '',
  use_case_category: 'General Hospital Updates',
  meta_category: 'UTILITY',
  language_code: 'en',
  header_text: '',
  body_text: 'Hello {{1}}, this is an update from our hospital regarding {{2}}.',
  footer_text: 'Reply STOP to opt out.',
  buttons: [],
  is_published: true,
};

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

export default function PlatformTemplateLibraryView() {
  const [templates, setTemplates] = useState([]);
  const [categories, setCategories] = useState(DEFAULT_CATEGORIES);
  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [showArchived, setShowArchived] = useState(false);
  const [form, setForm] = useState(EMPTY_FORM);
  const [editingId, setEditingId] = useState(null);
  const [sampleVars, setSampleVars] = useState({ 1: 'Aarav Sharma', 2: 'Cardiology' });
  const [previewTpl, setPreviewTpl] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function loadLibrary() {
    setError('');
    try {
      const res = await api.getPlatformTemplateLibrary({
        search,
        use_case_category: categoryFilter,
        include_archived: showArchived ? 'true' : '',
      });
      setTemplates(res.templates || []);
      if (res.categories?.length) setCategories(res.categories);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadLibrary();
  }, [categoryFilter, showArchived]);

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
    setNotice('');
    try {
      if (editingId) {
        await api.updatePlatformTemplate(editingId, form);
        setNotice('Platform template updated.');
      } else {
        await api.createPlatformTemplate(form);
        setNotice('Platform template created.');
      }
      setEditingId(null);
      setForm(EMPTY_FORM);
      loadLibrary();
    } catch (err) {
      setError(err.message);
    }
  }

  function startEdit(tpl) {
    setEditingId(tpl.id);
    setForm({
      name: tpl.name,
      use_case_category: tpl.use_case_category || 'General Hospital Updates',
      meta_category: tpl.meta_category || 'UTILITY',
      language_code: tpl.language_code || 'en',
      header_text: tpl.header_text || '',
      body_text: tpl.body_text || '',
      footer_text: tpl.footer_text || '',
      buttons: tpl.buttons || [],
      is_published: Boolean(tpl.is_published),
    });
  }

  async function togglePublish(tpl) {
    setError('');
    setNotice('');
    try {
      const res = await api.publishPlatformTemplate(tpl.id, !tpl.is_published);
      setNotice(res.message);
      loadLibrary();
    } catch (err) {
      setError(err.message);
    }
  }

  async function toggleArchive(tpl) {
    setError('');
    setNotice('');
    try {
      const res = tpl.is_archived
        ? await api.restorePlatformTemplate(tpl.id)
        : await api.archivePlatformTemplate(tpl.id);
      setNotice(res.message);
      loadLibrary();
    } catch (err) {
      setError(err.message);
    }
  }

  const activePreview = previewTpl || form;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Platform Template Library</h2>
          <p>
            Publish reusable starter templates that hospitals can copy independently into their own
            workspaces. Hospitals cannot edit original platform templates.
          </p>
        </div>
      </div>

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}
      {notice && <div className="alert alert-success"><IconCheckCircle size={16} /><span>{notice}</span></div>}

      <div className="grid-sidebar-split">
        <section className="card">
          <div className="card-header">
            <h3 className="card-title">{editingId ? 'Edit Shared Template' : 'Create Shared Template'}</h3>
          </div>
          <form onSubmit={handleSubmit}>
            <div className="form-grid">
              <div className="field">
                <label>Template Name *</label>
                <input
                  className="input"
                  required
                  placeholder="annual_checkup_reminder"
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                />
                <span className="field-hint">Lowercase letters, numbers, underscores.</span>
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
                  value={form.meta_category}
                  onChange={(e) => setForm({ ...form, meta_category: e.target.value })}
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
            </div>

            <div className="field">
              <label>Header Text (Optional)</label>
              <input
                className="input"
                value={form.header_text}
                onChange={(e) => setForm({ ...form, header_text: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Message Body *</label>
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

            <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8, marginBottom: 14, fontSize: 13 }}>
              <input
                type="checkbox"
                checked={form.is_published}
                onChange={(e) => setForm({ ...form, is_published: e.target.checked })}
              />
              <span>Publish immediately so hospitals can browse and copy</span>
            </label>

            <div className="row-actions">
              <button type="submit" className="btn btn-primary">
                {editingId ? 'Save Shared Template' : 'Create Shared Template'}
              </button>
              {editingId && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => { setEditingId(null); setForm(EMPTY_FORM); }}
                >
                  Cancel
                </button>
              )}
            </div>
          </form>
        </section>

        <aside className="card">
          <div className="card-header" style={{ marginBottom: 10 }}>
            <div>
              <h3 className="card-title">{previewTpl ? `Preview: ${previewTpl.name}` : 'Live Preview'}</h3>
              <p className="card-desc">Variables highlighted for clarity.</p>
            </div>
            {previewTpl && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setPreviewTpl(null)}>Reset</button>
            )}
          </div>
          <div className="form-grid" style={{ marginBottom: 10 }}>
            <div className="field"><label>Sample {'{{1}}'}</label><input className="input" value={sampleVars[1]} onChange={(e) => setSampleVars({ ...sampleVars, 1: e.target.value })} /></div>
            <div className="field"><label>Sample {'{{2}}'}</label><input className="input" value={sampleVars[2]} onChange={(e) => setSampleVars({ ...sampleVars, 2: e.target.value })} /></div>
          </div>
          <div className="whatsapp-preview">
            <div className="whatsapp-bubble">
              {activePreview.header_text && <div className="wa-header">{renderHighlighted(activePreview.header_text, sampleVars)}</div>}
              <div>{renderHighlighted(activePreview.body_text, sampleVars)}</div>
              {activePreview.footer_text && <div className="wa-footer">{activePreview.footer_text}</div>}
              {(activePreview.buttons || []).length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 4, marginTop: 8, paddingTop: 6, borderTop: '1px solid #DCE5DD' }}>
                  {activePreview.buttons.map((b, i) => (
                    <div key={i} style={{ textAlign: 'center', fontSize: 12, fontWeight: 600, color: '#3F6A58', padding: '3px 0' }}>
                      {b.text}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </aside>
      </div>

      <section className="card card-flush">
        <div className="card-header">
          <form
            onSubmit={(e) => { e.preventDefault(); loadLibrary(); }}
            className="toolbar"
            style={{ width: '100%' }}
          >
            <input
              className="input"
              style={{ maxWidth: 220 }}
              placeholder="Search templates…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <select
              className="select"
              style={{ maxWidth: 210 }}
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
            >
              <option value="">All Categories</option>
              {categories.map((c) => <option key={c} value={c}>{c}</option>)}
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
                <th>Name</th>
                <th>Category</th>
                <th>Meta Type</th>
                <th>Status</th>
                <th>Body</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {templates.length === 0 ? (
                <tr><td colSpan={6} className="table-empty">No platform templates found.</td></tr>
              ) : (
                templates.map((t) => (
                  <tr key={t.id}>
                    <td><code>{t.name}</code><div className="cell-secondary">{t.language_code}</div></td>
                    <td>{t.use_case_category}</td>
                    <td><span className="badge badge-neutral">{t.meta_category}</span></td>
                    <td>
                      {t.is_archived ? (
                        <span className="badge badge-terracotta">Archived</span>
                      ) : t.is_published ? (
                        <span className="badge badge-sage">Published</span>
                      ) : (
                        <span className="badge badge-ochre">Unpublished</span>
                      )}
                    </td>
                    <td style={{ maxWidth: 300, color: 'var(--text-secondary)' }}>{t.body_text}</td>
                    <td>
                      <div className="row-actions">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => setPreviewTpl(t)}>Preview</button>
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => startEdit(t)}>Edit</button>
                        {!t.is_archived && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => togglePublish(t)}>
                            {t.is_published ? 'Unpublish' : 'Publish'}
                          </button>
                        )}
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => toggleArchive(t)}>
                          {t.is_archived ? 'Restore' : 'Archive'}
                        </button>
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
