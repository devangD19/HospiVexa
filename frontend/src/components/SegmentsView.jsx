import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { canDeleteRecords, canEditPatients } from '../utils/roles';
import { IconAlert, IconCheckCircle } from './Icons';

const EMPTY_RULES = {
  tags: '',
  gender: '',
  consent_status: '',
  min_age: '',
  max_age: '',
  created_after: '',
  created_before: '',
};

export default function SegmentsView({ admin }) {
  const [segments, setSegments] = useState([]);
  const [tags, setTags] = useState([]);
  const [editingId, setEditingId] = useState(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [rules, setRules] = useState(EMPTY_RULES);
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const canEdit = canEditPatients(admin?.role);
  const canDelete = canDeleteRecords(admin?.role);

  async function loadAll() {
    setError('');
    try {
      const [sRes, tRes] = await Promise.all([api.getSegments(), api.getPatientTags()]);
      setSegments(sRes.segments || []);
      setTags(tRes.tags || []);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  function buildPayloadRules() {
    const out = {};
    if (rules.tags.trim()) out.tags = rules.tags;
    if (rules.gender) out.gender = rules.gender;
    if (rules.consent_status) out.consent_status = rules.consent_status;
    if (rules.min_age !== '') out.min_age = Number(rules.min_age);
    if (rules.max_age !== '') out.max_age = Number(rules.max_age);
    if (rules.created_after) out.created_after = rules.created_after;
    if (rules.created_before) out.created_before = rules.created_before;
    return out;
  }

  async function handlePreview() {
    setError('');
    try {
      const res = await api.previewSegment(buildPayloadRules());
      setPreview(res);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleSave(e) {
    e.preventDefault();
    setError('');
    setNotice('');
    try {
      const payload = { name, description, filter_rules: buildPayloadRules() };
      if (editingId) {
        await api.updateSegment(editingId, payload);
        setNotice('Segment updated.');
      } else {
        await api.createSegment(payload);
        setNotice('Segment saved.');
      }
      setEditingId(null);
      setName('');
      setDescription('');
      setRules(EMPTY_RULES);
      setPreview(null);
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  function startEdit(seg) {
    const r = seg.filter_rules || {};
    setEditingId(seg.id);
    setName(seg.name);
    setDescription(seg.description || '');
    setRules({
      tags: (r.tags || []).join(';'),
      gender: r.gender || '',
      consent_status: r.consent_status || '',
      min_age: r.min_age ?? '',
      max_age: r.max_age ?? '',
      created_after: r.created_after || '',
      created_before: r.created_before || '',
    });
    setPreview(null);
  }

  async function handleDelete(seg) {
    if (!window.confirm(`Delete segment "${seg.name}"?`)) return;
    setError('');
    try {
      await api.deleteSegment(seg.id);
      setNotice('Segment deleted.');
      loadAll();
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Tags &amp; Segments</h2>
          <p>Build reusable, hospital-scoped patient audiences using consent, age, gender, tags, and dates.</p>
        </div>
      </div>

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}
      {notice && <div className="alert alert-success"><IconCheckCircle size={16} /><span>{notice}</span></div>}

      <div className="grid-sidebar-split">
        {canEdit ? (
          <section className="card">
            <div className="card-header">
              <h3 className="card-title">{editingId ? 'Edit Segment' : 'Create Reusable Segment'}</h3>
            </div>
            <form onSubmit={handleSave}>
              <div className="form-grid">
                <div className="field">
                  <label>Segment Name *</label>
                  <input className="input" required value={name} onChange={(e) => setName(e.target.value)} placeholder="Senior Opted-In Checkup" />
                </div>
                <div className="field">
                  <label>Description</label>
                  <input className="input" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Adults 50+ opted in for reminders" />
                </div>
                <div className="field">
                  <label>Tags (semicolon or comma separated)</label>
                  <input className="input" value={rules.tags} onChange={(e) => setRules({ ...rules, tags: e.target.value })} placeholder="annual-checkup;outpatient" />
                </div>
                <div className="field">
                  <label>Consent Status</label>
                  <select className="select" value={rules.consent_status} onChange={(e) => setRules({ ...rules, consent_status: e.target.value })}>
                    <option value="">Any (Campaigns still skip non opted-in)</option>
                    <option value="opted_in">Opted In</option>
                    <option value="pending">Pending</option>
                    <option value="opted_out">Opted Out</option>
                  </select>
                </div>
                <div className="field">
                  <label>Gender</label>
                  <select className="select" value={rules.gender} onChange={(e) => setRules({ ...rules, gender: e.target.value })}>
                    <option value="">Any Gender</option>
                    <option value="female">Female</option>
                    <option value="male">Male</option>
                    <option value="other">Other</option>
                    <option value="prefer_not_to_say">Prefer not to say</option>
                  </select>
                </div>
                <div className="field">
                  <label>Age Range (Min / Max)</label>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <input className="input" type="number" min={0} max={130} placeholder="Min" value={rules.min_age} onChange={(e) => setRules({ ...rules, min_age: e.target.value })} />
                    <input className="input" type="number" min={0} max={130} placeholder="Max" value={rules.max_age} onChange={(e) => setRules({ ...rules, max_age: e.target.value })} />
                  </div>
                </div>
                <div className="field">
                  <label>Created After</label>
                  <input className="input" type="date" value={rules.created_after} onChange={(e) => setRules({ ...rules, created_after: e.target.value })} />
                </div>
                <div className="field">
                  <label>Created Before</label>
                  <input className="input" type="date" value={rules.created_before} onChange={(e) => setRules({ ...rules, created_before: e.target.value })} />
                </div>
              </div>
              <div className="row-actions">
                <button type="button" className="btn btn-secondary" onClick={handlePreview}>
                  Preview Audience Count
                </button>
                <button type="submit" className="btn btn-primary">
                  {editingId ? 'Update Segment' : 'Save Segment'}
                </button>
                {editingId && (
                  <button type="button" className="btn btn-ghost" onClick={() => { setEditingId(null); setName(''); setDescription(''); setRules(EMPTY_RULES); }}>
                    Cancel
                  </button>
                )}
              </div>
            </form>

            {preview && (
              <div className="card-subtle" style={{ marginTop: 14 }}>
                <div className="tabular" style={{ fontSize: 13 }}>
                  Matched: <strong>{preview.total_matched}</strong> · Eligible (opted-in):{' '}
                  <strong>{preview.eligible_opted_in}</strong> · Excluded (consent):{' '}
                  <strong>{preview.excluded_consent}</strong>
                </div>
              </div>
            )}
          </section>
        ) : (
          <section className="card">
            <div className="alert alert-info">Your Viewer / Staff role has read-only access to saved segments.</div>
          </section>
        )}

        <aside className="card">
          <h3 className="card-title" style={{ marginBottom: 10 }}>Hospital Tags ({tags.length})</h3>
          {tags.length === 0 ? (
            <div className="muted">No patient tags added yet.</div>
          ) : (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
              {tags.map((t) => (
                <span key={t.tag} className="badge badge-slate tabular">
                  {t.tag} ({t.patient_count})
                </span>
              ))}
            </div>
          )}
        </aside>
      </div>

      <section className="card card-flush">
        <div className="card-header">
          <h3 className="card-title">Saved Segments ({segments.length})</h3>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Segment</th>
                <th>Rules Summary</th>
                <th className="num">Eligible Count</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {segments.length === 0 ? (
                <tr><td colSpan={4} className="table-empty">No saved segments yet.</td></tr>
              ) : (
                segments.map((seg) => (
                  <tr key={seg.id}>
                    <td>
                      <div className="cell-primary">{seg.name}</div>
                      {seg.description && <div className="cell-secondary">{seg.description}</div>}
                    </td>
                    <td className="muted"><code>{JSON.stringify(seg.filter_rules || {})}</code></td>
                    <td className="num">{seg.cached_count}</td>
                    <td>
                      <div className="row-actions">
                        {canEdit && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => startEdit(seg)}>
                            Edit
                          </button>
                        )}
                        {canDelete && (
                          <button type="button" className="btn btn-danger btn-sm" onClick={() => handleDelete(seg)}>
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
