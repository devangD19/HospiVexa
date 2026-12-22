import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { canDeleteRecords, canEditPatients, canImportPatients, canManageOptIn as roleCanManageOptIn } from '../utils/roles';
import { IconAlert, IconCheckCircle } from './Icons';

const EMPTY_FORM = {
  full_name: '',
  phone_number: '',
  email: '',
  date_of_birth: '',
  age: '',
  gender: '',
  patient_code: '',
  preferred_language: 'en',
  department: '',
  category: '',
  tags: '',
  consent_status: 'pending',
  notes: '',
};

const MAPPABLE_FIELDS = [
  'full_name',
  'phone_number',
  'email',
  'date_of_birth',
  'age',
  'gender',
  'patient_code',
  'department',
  'category',
  'tags',
  'consent_status',
  'notes',
];

function consentBadgeClass(status) {
  if (status === 'opted_in' || status === 'subscribed') return 'badge badge-sage';
  return 'badge badge-neutral';
}

function whatsappStatusLabel(patient) {
  if (patient?.whatsapp_status) {
    return patient.whatsapp_status === 'subscribed' ? 'Subscribed' : 'Unsubscribed';
  }
  return patient?.consent_status === 'opted_in' ? 'Subscribed' : 'Unsubscribed';
}

export default function PatientsView({ admin }) {
  const [patients, setPatients] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [tagsList, setTagsList] = useState([]);
  const [pagination, setPagination] = useState({ page: 1, total_pages: 1, total: 0 });
  const [search, setSearch] = useState('');
  const [department, setDepartment] = useState('');
  const [tagFilter, setTagFilter] = useState('');
  const [consentFilter, setConsentFilter] = useState('');
  const [sortBy, setSortBy] = useState('id');
  const [sortDir, setSortDir] = useState('desc');
  const [page, setPage] = useState(1);

  const [form, setForm] = useState(EMPTY_FORM);
  const [editingId, setEditingId] = useState(null);
  const [showForm, setShowForm] = useState(false);

  const [csvFile, setCsvFile] = useState(null);
  const [csvHeaders, setCsvHeaders] = useState([]);
  const [columnMapping, setColumnMapping] = useState({});
  const [duplicateMode, setDuplicateMode] = useState('skip');
  const [csvSummary, setCsvSummary] = useState(null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const canEdit = canEditPatients(admin?.role);
  const canImport = canImportPatients(admin?.role);
  const canManageOptIn = roleCanManageOptIn(admin?.role);
  const canArchive = canDeleteRecords(admin?.role);

  async function loadPatients(targetPage = page) {
    setLoading(true);
    setError('');
    try {
      const [data, tRes] = await Promise.all([
        api.getPatients({
          search,
          department,
          tag: tagFilter,
          consent_status: consentFilter,
          sort_by: sortBy,
          sort_dir: sortDir,
          page: targetPage,
          limit: 15,
        }),
        api.getPatientTags(),
      ]);
      setPatients(data.patients || []);
      setDepartments(data.departments || []);
      setTagsList(tRes.tags || []);
      setPagination(data.pagination || { page: 1, total_pages: 1, total: 0 });
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadPatients(page);
  }, [page, department, tagFilter, consentFilter, sortBy, sortDir]);

  function handleSearchSubmit(e) {
    e.preventDefault();
    setPage(1);
    loadPatients(1);
  }

  function startCreate() {
    setEditingId(null);
    setForm({
      ...EMPTY_FORM,
      consent_status: 'pending',
    });
    setShowForm(true);
  }

  function startEdit(patient) {
    setEditingId(patient.id);
    setForm({
      full_name: patient.full_name || '',
      phone_number: patient.phone_number || '',
      email: patient.email || '',
      date_of_birth: patient.date_of_birth ? String(patient.date_of_birth).slice(0, 10) : '',
      age: patient.age ?? '',
      gender: patient.gender || '',
      patient_code: patient.patient_code || '',
      preferred_language: patient.preferred_language || 'en',
      department: patient.department || '',
      category: patient.category || '',
      tags: patient.tags || '',
      consent_status: patient.consent_status || 'pending',
      notes: patient.notes || '',
    });
    setShowForm(true);
  }

  async function handleSave(e) {
    e.preventDefault();
    setError('');
    setNotice('');
    try {
      if (editingId) {
        await api.updatePatient(editingId, form);
        setNotice('Patient contact updated.');
      } else {
        await api.createPatient(form);
        setNotice('Patient contact created.');
      }
      setShowForm(false);
      setForm({
      ...EMPTY_FORM,
      consent_status: 'pending',
    });
      setEditingId(null);
      loadPatients(page);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleConsentToggle(patient) {
    const isSubscribed = patient.consent_status === 'opted_in' || patient.whatsapp_status === 'subscribed';
    const nextStatus = isSubscribed ? 'unsubscribed' : 'subscribed';
    const label = isSubscribed ? 'UNSUBSCRIBED' : 'SUBSCRIBED';
    if (!window.confirm(`Update WhatsApp status for "${patient.full_name}" to ${label}?`)) return;
    const reason = isSubscribed ? 'Marked unsubscribed in patient directory' : 'Explicit opt-in recorded in patient directory';
    setError('');
    setNotice('');
    try {
      await api.updatePatientConsent(patient.id, { whatsapp_status: nextStatus, reason });
      setNotice(`WhatsApp status updated to ${nextStatus} for ${patient.full_name}.`);
      loadPatients(page);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDelete(patient) {
    if (!window.confirm(`Archive (soft-delete) patient contact "${patient.full_name}"? Consent audit history will be preserved.`)) return;
    setError('');
    try {
      await api.deletePatient(patient.id);
      setNotice('Patient contact archived. Audit trail preserved.');
      loadPatients(page);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDownloadTemplate() {
    try {
      const resp = await api.downloadCsvTemplate();
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'patient_contacts_template.csv';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleExportPatients() {
    try {
      const resp = await api.exportPatientsCsv({
        consent_status: consentFilter,
        department,
        tag: tagFilter,
      });
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'hospital_patients_export.csv';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCsvFileSelected(file) {
    setCsvFile(file);
    setCsvHeaders([]);
    setColumnMapping({});
    if (!file) return;
    const text = await file.slice(0, 4096).text();
    const firstLine = text.replace(/^\uFEFF/, '').split(/\r?\n/)[0] || '';
    const headers = firstLine.split(',').map((h) => h.trim().replace(/^"|"$/g, '')).filter(Boolean);
    setCsvHeaders(headers);
    const autoMap = {};
    for (const field of MAPPABLE_FIELDS) {
      const match = headers.find((h) => h.toLowerCase() === field);
      if (match) autoMap[field] = match;
    }
    setColumnMapping(autoMap);
  }

  async function handleCsvUpload(e) {
    e.preventDefault();
    if (!csvFile) {
      setError('Please select a CSV file first.');
      return;
    }
    setError('');
    setNotice('');
    setCsvSummary(null);
    try {
      const res = await api.importPatientsCsv(csvFile, duplicateMode, columnMapping);
      setCsvSummary(res.summary);
      setNotice('CSV import finished.');
      setCsvFile(null);
      setCsvHeaders([]);
      setColumnMapping({});
      loadPatients(1);
      setPage(1);
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Patient Contacts</h2>
          <p>
            Hospital-isolated directory ({pagination.total} records). Administrative contact details only — no medical diagnoses.
          </p>
        </div>
        <div className="row-actions">
          <button type="button" className="btn btn-secondary" onClick={handleExportPatients}>
            Export CSV
          </button>
          <button type="button" className="btn btn-secondary" onClick={handleDownloadTemplate}>
            CSV Template
          </button>
          {canEdit && (
            <button type="button" className="btn btn-primary" onClick={startCreate}>
              Add Contact
            </button>
          )}
        </div>
      </div>

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}
      {notice && <div className="alert alert-success"><IconCheckCircle size={16} /><span>{notice}</span></div>}

      {showForm && (
        <form onSubmit={handleSave} className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">{editingId ? 'Edit Patient Contact' : 'New Patient Contact'}</h3>
              <p className="card-desc">New contacts default to Unsubscribed until explicit WhatsApp opt-in is recorded.</p>
            </div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setShowForm(false)}>Cancel</button>
          </div>
          <div className="form-grid">
            <div className="field"><label>Full Name *</label><input className="input" required value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></div>
            <div className="field"><label>Phone Number *</label><input className="input" required placeholder="+919876543210" value={form.phone_number} onChange={(e) => setForm({ ...form, phone_number: e.target.value })} /></div>
            <div className="field"><label>Email (Optional)</label><input className="input" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></div>
            <div className="field"><label>Date of Birth (Optional)</label><input className="input" type="date" value={form.date_of_birth} onChange={(e) => setForm({ ...form, date_of_birth: e.target.value })} /></div>
            <div className="field"><label>Age (Optional)</label><input className="input" type="number" min={0} max={130} value={form.age} onChange={(e) => setForm({ ...form, age: e.target.value })} /></div>
            <div className="field">
              <label>Gender (Optional)</label>
              <select className="select" value={form.gender} onChange={(e) => setForm({ ...form, gender: e.target.value })}>
                <option value="">Not specified</option>
                <option value="female">Female</option>
                <option value="male">Male</option>
                <option value="other">Other</option>
                <option value="prefer_not_to_say">Prefer not to say</option>
              </select>
            </div>
            <div className="field"><label>Patient Code (Optional)</label><input className="input" placeholder="PAT-1001" value={form.patient_code} onChange={(e) => setForm({ ...form, patient_code: e.target.value })} /></div>
            <div className="field"><label>Department</label><input className="input" placeholder="Cardiology" value={form.department} onChange={(e) => setForm({ ...form, department: e.target.value })} /></div>
            <div className="field"><label>Category</label><input className="input" placeholder="outpatient / preventive" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} /></div>
            <div className="field"><label>Preferred Language</label><input className="input" value={form.preferred_language} onChange={(e) => setForm({ ...form, preferred_language: e.target.value })} /></div>
            <div className="field"><label>Tags</label><input className="input" placeholder="outpatient;annual-checkup" value={form.tags} onChange={(e) => setForm({ ...form, tags: e.target.value })} /></div>
            <div className="field">
              <label>WhatsApp Status</label>
              <select
                className="select"
                value={form.consent_status === 'opted_in' ? 'opted_in' : 'opted_out'}
                onChange={(e) => setForm({ ...form, consent_status: e.target.value })}
              >
                <option value="opted_out">Unsubscribed (Default)</option>
                {canManageOptIn && <option value="opted_in">Subscribed (Explicit Opt-In)</option>}
              </select>
            </div>
            <div className="field"><label>Notes (Non-medical)</label><input className="input" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></div>
          </div>
          <button type="submit" className="btn btn-primary">{editingId ? 'Save Changes' : 'Create Contact'}</button>
        </form>
      )}

      <section className="card card-flush">
        <div className="card-header">
          <form onSubmit={handleSearchSubmit} className="toolbar" style={{ width: '100%' }}>
            <input className="input" style={{ maxWidth: 230 }} placeholder="Search name, phone, email, tag…" value={search} onChange={(e) => setSearch(e.target.value)} />
            <select className="select" style={{ maxWidth: 155 }} value={department} onChange={(e) => { setDepartment(e.target.value); setPage(1); }}>
              <option value="">All Departments</option>
              {departments.map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
            <select className="select" style={{ maxWidth: 145 }} value={tagFilter} onChange={(e) => { setTagFilter(e.target.value); setPage(1); }}>
              <option value="">All Tags</option>
              {tagsList.map((t) => <option key={t.tag} value={t.tag}>{t.tag} ({t.patient_count})</option>)}
            </select>
            <select className="select" style={{ maxWidth: 165 }} value={consentFilter} onChange={(e) => { setConsentFilter(e.target.value); setPage(1); }}>
              <option value="">All WhatsApp Status</option>
              <option value="subscribed">Subscribed</option>
              <option value="unsubscribed">Unsubscribed</option>
            </select>
            <select className="select" style={{ maxWidth: 140 }} value={`${sortBy}:${sortDir}`} onChange={(e) => { const [sb, sd] = e.target.value.split(':'); setSortBy(sb); setSortDir(sd); }}>
              <option value="id:desc">Newest first</option>
              <option value="full_name:asc">Name A–Z</option>
              <option value="full_name:desc">Name Z–A</option>
              <option value="age:asc">Age low–high</option>
              <option value="age:desc">Age high–low</option>
            </select>
            <button type="submit" className="btn btn-secondary">Filter</button>
          </form>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Patient</th>
                <th>Phone</th>
                <th>Age / Gender</th>
                <th>Department / Tags</th>
                <th>WhatsApp Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={6} className="table-empty">Loading patient directory…</td></tr>
              ) : patients.length === 0 ? (
                <tr><td colSpan={6} className="table-empty">No patient contacts found.</td></tr>
              ) : (
                patients.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <div className="cell-primary">{p.full_name}</div>
                      <div className="cell-secondary">{[p.patient_code, p.email].filter(Boolean).join(' · ') || '—'}</div>
                    </td>
                    <td className="tabular">{p.phone_number}</td>
                    <td className="muted tabular">{[p.age !== null && p.age !== undefined ? `${p.age}y` : '', p.gender ? p.gender.replaceAll('_', ' ') : ''].filter(Boolean).join(' · ') || '—'}</td>
                    <td>
                      <div>{p.department || '—'}</div>
                      {p.tags && <div className="cell-secondary">{p.tags}</div>}
                    </td>
                    <td><span className={consentBadgeClass(p.consent_status)}>{whatsappStatusLabel(p)}</span></td>
                    <td>
                      <div className="row-actions">
                        {canEdit && <button type="button" className="btn btn-secondary btn-sm" onClick={() => startEdit(p)}>Edit</button>}
                        {(p.consent_status === 'opted_in' || canManageOptIn) && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleConsentToggle(p)}>
                            {p.consent_status === 'opted_in' ? 'Unsubscribe' : 'Subscribe'}
                          </button>
                        )}
                        {canArchive && <button type="button" className="btn btn-danger btn-sm" onClick={() => handleDelete(p)}>Archive</button>}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="card-footer toolbar" style={{ justifyContent: 'space-between' }}>
          <span className="muted tabular">Page {pagination.page} of {pagination.total_pages} · {pagination.total} records</span>
          <div className="row-actions">
            <button type="button" className="btn btn-secondary btn-sm" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>Previous</button>
            <button type="button" className="btn btn-secondary btn-sm" disabled={page >= pagination.total_pages} onClick={() => setPage((p) => p + 1)}>Next</button>
          </div>
        </div>
      </section>

      {canImport && (
        <section className="card">
          <div className="card-header" style={{ marginBottom: 12 }}>
            <div>
              <h3 className="card-title">Bulk CSV Import with Column Mapping</h3>
              <p className="card-desc">UTF-8 CSV files up to 5,000 rows. Rows missing <code>consent_status</code> default to <code>pending</code>.</p>
            </div>
          </div>
          <form onSubmit={handleCsvUpload} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div className="toolbar">
              <input type="file" accept=".csv" className="file-input" onChange={(e) => handleCsvFileSelected(e.target.files?.[0] || null)} />
              <select className="select" style={{ maxWidth: 215 }} value={duplicateMode} onChange={(e) => setDuplicateMode(e.target.value)}>
                <option value="skip">Duplicate Phones: Skip</option>
                <option value="update">Duplicate Phones: Update</option>
              </select>
              <button type="submit" className="btn btn-primary">Upload &amp; Import</button>
            </div>

            {csvHeaders.length > 0 && (
              <div className="card-subtle">
                <div style={{ fontWeight: 600, fontSize: 12.5, marginBottom: 8 }}>Map CSV Columns</div>
                <div className="form-grid">
                  {MAPPABLE_FIELDS.map((field) => (
                    <div className="field" key={field} style={{ marginBottom: 4 }}>
                      <label style={{ fontSize: 11.5 }}>{field}</label>
                      <select
                        className="select"
                        style={{ padding: '5px 8px', fontSize: 12.5 }}
                        value={columnMapping[field] || ''}
                        onChange={(e) => setColumnMapping({ ...columnMapping, [field]: e.target.value })}
                      >
                        <option value="">(ignore)</option>
                        {csvHeaders.map((h) => <option key={h} value={h}>{h}</option>)}
                      </select>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </form>

          {csvSummary && (
            <div style={{ marginTop: 14 }}>
              <div className="alert alert-info">
                <div className="tabular">
                  Inserted: <strong>{csvSummary.inserted}</strong> · Updated: <strong>{csvSummary.updated}</strong> · Skipped: <strong>{csvSummary.skipped}</strong> · Failed: <strong>{csvSummary.failed_count}</strong>
                </div>
              </div>
              {csvSummary.errors?.length > 0 && (
                <div className="table-wrap" style={{ marginTop: 12, border: '1px solid var(--border)', borderRadius: 'var(--radius)' }}>
                  <table>
                    <thead><tr><th>CSV Row</th><th>Phone</th><th>Reason</th></tr></thead>
                    <tbody>
                      {csvSummary.errors.map((err, idx) => (
                        <tr key={idx}><td className="tabular">{err.row}</td><td className="tabular">{err.phone_number || '—'}</td><td>{err.reason}</td></tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
