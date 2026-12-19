import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { canDeleteRecords, canEditPatients, canManageOptIn as roleCanManageOptIn } from '../utils/roles';
import { IconAlert, IconCheckCircle } from './Icons';

const EMPTY_FORM = {
  full_name: '',
  phone_number: '',
  patient_code: '',
  preferred_language: 'en',
  department: '',
  tags: '',
  consent_status: 'pending',
  notes: '',
};

function consentBadgeClass(status) {
  if (status === 'opted_in') return 'badge badge-sage';
  if (status === 'opted_out') return 'badge badge-terracotta';
  return 'badge badge-ochre';
}

export default function PatientsView({ admin }) {
  const [patients, setPatients] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [pagination, setPagination] = useState({ page: 1, total_pages: 1, total: 0 });
  const [search, setSearch] = useState('');
  const [department, setDepartment] = useState('');
  const [consentFilter, setConsentFilter] = useState('');
  const [page, setPage] = useState(1);

  const [form, setForm] = useState(EMPTY_FORM);
  const [editingId, setEditingId] = useState(null);
  const [showForm, setShowForm] = useState(false);

  const [csvFile, setCsvFile] = useState(null);
  const [duplicateMode, setDuplicateMode] = useState('skip');
  const [csvSummary, setCsvSummary] = useState(null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const canEdit = canEditPatients(admin?.role);
  const canManageOptIn = roleCanManageOptIn(admin?.role);
  const canArchive = canDeleteRecords(admin?.role);

  async function loadPatients(targetPage = page) {
    setLoading(true);
    setError('');
    try {
      const data = await api.getPatients({
        search,
        department,
        consent_status: consentFilter,
        page: targetPage,
        limit: 15,
      });
      setPatients(data.patients || []);
      setDepartments(data.departments || []);
      setPagination(data.pagination || { page: 1, total_pages: 1, total: 0 });
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadPatients(page);
  }, [page, department, consentFilter]);

  function handleSearchSubmit(e) {
    e.preventDefault();
    setPage(1);
    loadPatients(1);
  }

  function startCreate() {
    setEditingId(null);
    setForm(EMPTY_FORM);
    setShowForm(true);
  }

  function startEdit(patient) {
    setEditingId(patient.id);
    setForm({
      full_name: patient.full_name || '',
      phone_number: patient.phone_number || '',
      patient_code: patient.patient_code || '',
      preferred_language: patient.preferred_language || 'en',
      department: patient.department || '',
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
      setForm(EMPTY_FORM);
      setEditingId(null);
      loadPatients(page);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleConsentToggle(patient) {
    const nextStatus = patient.consent_status === 'opted_in' ? 'opted_out' : 'opted_in';
    const label = nextStatus === 'opted_in' ? 'opt IN' : 'opt OUT';
    if (!window.confirm(`Confirm consent change: mark "${patient.full_name}" as ${label}?`)) {
      return;
    }
    const reason = nextStatus === 'opted_out' ? 'Admin marked opted out' : 'Admin recorded explicit opt-in';
    setError('');
    setNotice('');
    try {
      await api.updatePatientConsent(patient.id, { consent_status: nextStatus, reason });
      setNotice(`Consent updated to ${nextStatus} for ${patient.full_name}.`);
      loadPatients(page);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDelete(patient) {
    if (!window.confirm(`Archive (soft-delete) patient contact "${patient.full_name}"? Consent audit history will be preserved.`)) {
      return;
    }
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
      const res = await api.importPatientsCsv(csvFile, duplicateMode);
      setCsvSummary(res.summary);
      setNotice('CSV import finished.');
      setCsvFile(null);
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
            Manage communication preferences and consent records ({pagination.total} total). Medical
            diagnoses are intentionally excluded.
          </p>
        </div>
        <div className="row-actions">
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

      {showForm && (
        <form onSubmit={handleSave} className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">{editingId ? 'Edit Patient Contact' : 'New Patient Contact'}</h3>
              <p className="card-desc">Contacts default to pending until explicit WhatsApp consent is recorded.</p>
            </div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setShowForm(false)}>
              Cancel
            </button>
          </div>
          <div className="form-grid">
            <div className="field">
              <label>Full Name *</label>
              <input
                className="input"
                required
                value={form.full_name}
                onChange={(e) => setForm({ ...form, full_name: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Phone Number *</label>
              <input
                className="input"
                required
                placeholder="+919876543210"
                value={form.phone_number}
                onChange={(e) => setForm({ ...form, phone_number: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Patient Code (Optional)</label>
              <input
                className="input"
                placeholder="PAT-1001"
                value={form.patient_code}
                onChange={(e) => setForm({ ...form, patient_code: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Department</label>
              <input
                className="input"
                placeholder="Cardiology"
                value={form.department}
                onChange={(e) => setForm({ ...form, department: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Preferred Language</label>
              <input
                className="input"
                value={form.preferred_language}
                onChange={(e) => setForm({ ...form, preferred_language: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Tags</label>
              <input
                className="input"
                placeholder="outpatient;annual-checkup"
                value={form.tags}
                onChange={(e) => setForm({ ...form, tags: e.target.value })}
              />
            </div>
            <div className="field">
              <label>Consent Status</label>
              <select
                className="select"
                value={form.consent_status}
                onChange={(e) => setForm({ ...form, consent_status: e.target.value })}
              >
                <option value="pending">Pending</option>
                {canManageOptIn && <option value="opted_in">Opted In</option>}
                <option value="opted_out">Opted Out</option>
              </select>
            </div>
            <div className="field">
              <label>Notes (Non-medical)</label>
              <input
                className="input"
                placeholder="e.g., Prefers morning reminders"
                value={form.notes}
                onChange={(e) => setForm({ ...form, notes: e.target.value })}
              />
            </div>
          </div>
          <div className="row-actions" style={{ marginTop: 4 }}>
            <button type="submit" className="btn btn-primary">
              {editingId ? 'Save Changes' : 'Create Contact'}
            </button>
          </div>
        </form>
      )}

      <section className="card card-flush">
        <div className="card-header">
          <form onSubmit={handleSearchSubmit} className="toolbar" style={{ width: '100%' }}>
            <input
              className="input"
              style={{ maxWidth: 280 }}
              placeholder="Search name, phone, code, or tags…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <select
              className="select"
              style={{ maxWidth: 185 }}
              value={department}
              onChange={(e) => {
                setDepartment(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All Departments</option>
              {departments.map((d) => (
                <option key={d} value={d}>{d}</option>
              ))}
            </select>
            <select
              className="select"
              style={{ maxWidth: 175 }}
              value={consentFilter}
              onChange={(e) => {
                setConsentFilter(e.target.value);
                setPage(1);
              }}
            >
              <option value="">All Consent States</option>
              <option value="opted_in">Opted In</option>
              <option value="pending">Pending</option>
              <option value="opted_out">Opted Out</option>
            </select>
            <button type="submit" className="btn btn-secondary">
              Filter
            </button>
          </form>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Patient</th>
                <th>Phone</th>
                <th>Department</th>
                <th>Tags</th>
                <th>Consent</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={6} className="table-empty">Loading patient directory…</td>
                </tr>
              ) : patients.length === 0 ? (
                <tr>
                  <td colSpan={6} className="table-empty">
                    No patient contacts found. Add a contact or import a CSV below.
                  </td>
                </tr>
              ) : (
                patients.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <div className="cell-primary">{p.full_name}</div>
                      {p.patient_code && <div className="cell-secondary tabular">{p.patient_code}</div>}
                    </td>
                    <td className="tabular">{p.phone_number}</td>
                    <td>{p.department || '—'}</td>
                    <td>{p.tags || '—'}</td>
                    <td>
                      <span className={consentBadgeClass(p.consent_status)}>
                        {p.consent_status.replace('_', ' ')}
                      </span>
                    </td>
                    <td>
                      <div className="row-actions">
                        {canEdit && (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => startEdit(p)}>
                            Edit
                          </button>
                        )}
                        {(p.consent_status === 'opted_in' || canManageOptIn) && (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={() => handleConsentToggle(p)}
                          >
                            {p.consent_status === 'opted_in' ? 'Opt Out' : 'Opt In'}
                          </button>
                        )}
                        {canArchive && (
                          <button type="button" className="btn btn-danger btn-sm" onClick={() => handleDelete(p)}>
                            Archive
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

        <div className="card-footer toolbar" style={{ justifyContent: 'space-between' }}>
          <span className="muted tabular">
            Page {pagination.page} of {pagination.total_pages} · {pagination.total} records
          </span>
          <div className="row-actions">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              Previous
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={page >= pagination.total_pages}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </button>
          </div>
        </div>
      </section>

      {canEdit && (
        <section className="card">
          <div className="card-header" style={{ marginBottom: 12 }}>
            <div>
              <h3 className="card-title">Bulk CSV Import</h3>
              <p className="card-desc">
                UTF-8 CSV files up to 5,000 rows. Rows without a <code>consent_status</code> default to{' '}
                <code>pending</code>.
              </p>
            </div>
          </div>
          <form onSubmit={handleCsvUpload} className="toolbar">
            <input
              type="file"
              accept=".csv"
              className="file-input"
              onChange={(e) => setCsvFile(e.target.files?.[0] || null)}
            />
            <select
              className="select"
              style={{ maxWidth: 215 }}
              value={duplicateMode}
              onChange={(e) => setDuplicateMode(e.target.value)}
            >
              <option value="skip">Duplicate Phones: Skip</option>
              <option value="update">Duplicate Phones: Update</option>
            </select>
            <button type="submit" className="btn btn-primary">
              Upload &amp; Import
            </button>
          </form>

          {csvSummary && (
            <div style={{ marginTop: 14 }}>
              <div className="alert alert-info">
                <div className="tabular">
                  Inserted: <strong>{csvSummary.inserted}</strong> · Updated:{' '}
                  <strong>{csvSummary.updated}</strong> · Skipped:{' '}
                  <strong>{csvSummary.skipped}</strong> · Failed:{' '}
                  <strong>{csvSummary.failed_count}</strong>
                </div>
              </div>
              {csvSummary.errors?.length > 0 && (
                <div className="table-wrap" style={{ marginTop: 12, border: '1px solid var(--border)', borderRadius: 'var(--radius)' }}>
                  <table>
                    <thead>
                      <tr>
                        <th>CSV Row</th>
                        <th>Phone</th>
                        <th>Reason</th>
                      </tr>
                    </thead>
                    <tbody>
                      {csvSummary.errors.map((err, idx) => (
                        <tr key={idx}>
                          <td className="tabular">{err.row}</td>
                          <td className="tabular">{err.phone_number || '—'}</td>
                          <td>{err.reason}</td>
                        </tr>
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
