import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { IconAlert, IconCheckCircle, IconShield } from './Icons';

const STATUS_BADGE = {
  active: 'badge badge-sage',
  verified: 'badge badge-sage',
  pending: 'badge badge-ochre',
  under_review: 'badge badge-slate',
  additional_info_required: 'badge badge-ochre',
  rejected: 'badge badge-terracotta',
  suspended: 'badge badge-terracotta',
};

export default function PlatformAdminView() {
  const [hospitals, setHospitals] = useState([]);
  const [statusCounts, setStatusCounts] = useState({});
  const [waHealth, setWaHealth] = useState([]);
  const [filterStatus, setFilterStatus] = useState('');
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState(null);
  const [reason, setReason] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function loadHospitals() {
    setError('');
    try {
      const [res, healthRes] = await Promise.all([
        api.getPlatformHospitals({ status: filterStatus, search }),
        api.getPlatformWhatsappHealth().catch(() => ({ hospitals: [] })),
      ]);
      setHospitals(res.hospitals || []);
      setStatusCounts(res.status_counts || {});
      setWaHealth(healthRes.hospitals || []);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadHospitals();
  }, [filterStatus]);

  async function inspectHospital(id) {
    setError('');
    setNotice('');
    try {
      const res = await api.getPlatformHospital(id);
      setSelected(res.hospital);
      setReason('');
      setNotes(res.hospital.review_notes || '');
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleStatusAction(newStatus) {
    if (!selected) return;
    if (['rejected', 'additional_info_required', 'suspended'].includes(newStatus) && !reason.trim()) {
      setError(`Please provide a reason before setting status to '${newStatus}'.`);
      return;
    }
    setError('');
    setNotice('');
    try {
      const res = await api.updateHospitalStatus(selected.id, {
        status: newStatus,
        reason: reason.trim() || undefined,
        review_notes: notes.trim() || undefined,
      });
      setSelected(res.hospital);
      setReason('');
      setNotice(res.message);
      loadHospitals();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDownloadDoc(doc) {
    if (!selected) return;
    setError('');
    try {
      const resp = await api.downloadPlatformDocument(selected.id, doc.id);
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = doc.original_filename;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message);
    }
  }

  const totalCount = Object.values(statusCounts).reduce((sum, n) => sum + n, 0);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Registered Hospitals</h2>
          <p>Monitor registered hospitals, inspect uploaded documents, and manage exceptional safety suspensions.</p>
        </div>
      </div>

      <div className="alert alert-info">
        <IconShield size={16} />
        <span>
          <strong>Self-Service Model &amp; Privacy Separation:</strong> Hospitals activate automatically
          after email verification without manual Platform Admin approval. Direct access to hospital
          patient records and WhatsApp credentials remains blocked by the backend.
        </span>
      </div>

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}
      {notice && <div className="alert alert-success"><IconCheckCircle size={16} /><span>{notice}</span></div>}

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Total Hospitals</div>
          <div className="kpi-value">{totalCount}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Pending / Review</div>
          <div className="kpi-value">{(statusCounts.pending || 0) + (statusCounts.under_review || 0)}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Active Hospitals</div>
          <div className="kpi-value">{(statusCounts.active || 0) + (statusCounts.verified || 0)}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Info Needed / Suspended</div>
          <div className="kpi-value">{(statusCounts.additional_info_required || 0) + (statusCounts.suspended || 0)}</div>
        </div>
      </div>

      <section className="card card-flush">
        <div className="card-header">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              loadHospitals();
            }}
            className="toolbar"
            style={{ width: '100%' }}
          >
            <input
              className="input"
              style={{ maxWidth: 260 }}
              placeholder="Search hospital name or email…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <select className="select" style={{ maxWidth: 220 }} value={filterStatus} onChange={(e) => setFilterStatus(e.target.value)}>
              <option value="">All Statuses</option>
              <option value="active">Active</option>
              <option value="verified">Legacy Verified</option>
              <option value="pending">Pending</option>
              <option value="suspended">Suspended</option>
              <option value="rejected">Rejected</option>
            </select>
            <button type="submit" className="btn btn-secondary">Filter</button>
          </form>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Hospital</th>
                <th>City / State</th>
                <th>Licence No.</th>
                <th>Onboarding</th>
                <th className="num">Docs</th>
                <th className="num">Staff</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {hospitals.length === 0 ? (
                <tr><td colSpan={8} className="table-empty">No registered hospitals found.</td></tr>
              ) : (
                hospitals.map((h) => {
                  const setupDone = Boolean(
                    h.onboarding_completed_at ||
                      (h.verified_admin_count > 0 && h.city && h.state && (h.document_count > 0 || h.documents_not_applicable))
                  );
                  return (
                  <tr key={h.id}>
                    <td>
                      <div className="cell-primary">{h.official_name}</div>
                      <div className="cell-secondary">{h.official_email}</div>
                    </td>
                    <td>{[h.city, h.state].filter(Boolean).join(', ') || '—'}</td>
                    <td>{h.registration_number || '—'}</td>
                    <td>
                      <span className={setupDone ? 'badge badge-sage' : 'badge badge-ochre'}>
                        {setupDone ? 'Complete' : 'In Progress'}
                      </span>
                    </td>
                    <td className="num">{h.document_count}</td>
                    <td className="num">{h.staff_count}</td>
                    <td>
                      <span className={STATUS_BADGE[h.verification_status] || 'badge badge-neutral'}>
                        {h.verification_status.replaceAll('_', ' ')}
                      </span>
                    </td>
                    <td>
                      <button type="button" className="btn btn-secondary btn-sm" onClick={() => inspectHospital(h.id)}>
                        Inspect
                      </button>
                    </td>
                  </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>

      {selected && (
        <section className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">{selected.official_name}</h3>
              <p className="card-desc">
                {selected.official_email} · {selected.contact_number || 'No phone'}
              </p>
            </div>
            <div className="row-actions">
              <span className={STATUS_BADGE[selected.verification_status] || 'badge badge-neutral'}>
                {selected.verification_status.replaceAll('_', ' ')}
              </span>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSelected(null)}>Close</button>
            </div>
          </div>

          <div className="grid-2" style={{ marginBottom: 16 }}>
            <div className="card-subtle" style={{ fontSize: 13 }}>
              <strong style={{ display: 'block', marginBottom: 6 }}>Profile &amp; Legal Info</strong>
              <div>Type: {selected.profile?.hospital_type || '—'}</div>
              <div>Entity: {selected.profile?.legal_entity_name || '—'}</div>
              <div>Licence: {selected.profile?.registration_number || '—'}</div>
              <div>Authority: {selected.profile?.registration_authority || '—'}</div>
              <div>Address: {selected.profile?.registered_address || '—'}, {selected.profile?.city || ''} {selected.profile?.state || ''}</div>
              <div>Representative: {selected.profile?.representative_name || '—'} ({selected.profile?.representative_designation || '—'})</div>
            </div>

            <div className="card-subtle" style={{ fontSize: 13 }}>
              <strong style={{ display: 'block', marginBottom: 6 }}>Submitted Documents ({(selected.documents || []).length})</strong>
              {(selected.documents || []).length === 0 ? (
                <div className="muted">No documents uploaded.</div>
              ) : (
                selected.documents.map((doc) => (
                  <div key={doc.id} className="dept-row">
                    <span>{doc.document_type.replaceAll('_', ' ')} — {doc.original_filename}</span>
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleDownloadDoc(doc)}>
                      Download
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="form-grid">
            <div className="field">
              <label>Decision Reason (Required for reject / info needed / suspend)</label>
              <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g., Operating licence scan is expired or illegible" />
            </div>
            <div className="field">
              <label>Internal Review Notes (Optional)</label>
              <input className="input" value={notes} onChange={(e) => setNotes(e.target.value)} />
            </div>
          </div>

          <div className="row-actions" style={{ marginTop: 4 }}>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => handleStatusAction('active')}>
              Activate / Restore Workspace
            </button>
            <button type="button" className="btn btn-danger-solid btn-sm" onClick={() => handleStatusAction('suspended')}>
              Suspend Account
            </button>
          </div>
        </section>
      )}

      <section className="card card-flush">
        <div className="card-header">
          <div>
            <h3 className="card-title">WhatsApp Integration Health (Metadata Only)</h3>
            <p className="card-desc">
              Limited operational health per hospital. Access tokens, App Secrets, patient contacts, and message contents are never exposed here.
            </p>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Hospital</th>
                <th>Configured</th>
                <th>Connection Status</th>
                <th>Webhook Setup</th>
                <th>Last Verification</th>
                <th>Last Webhook</th>
              </tr>
            </thead>
            <tbody>
              {waHealth.length === 0 ? (
                <tr><td colSpan={6} className="table-empty">No hospitals available.</td></tr>
              ) : (
                waHealth.map((row) => {
                  const badgeCls =
                    row.connection_status === 'connected'
                      ? 'badge badge-sage'
                      : row.connection_status === 'verification_required'
                      ? 'badge badge-ochre'
                      : row.connection_status === 'not_configured'
                      ? 'badge badge-neutral'
                      : 'badge badge-terracotta';
                  return (
                    <tr key={row.hospital_id}>
                      <td className="cell-primary">{row.official_name}</td>
                      <td>{row.configured ? 'Yes' : 'No'}</td>
                      <td>
                        <span className={badgeCls}>
                          {(row.connection_status || 'not_configured').replaceAll('_', ' ')}
                        </span>
                      </td>
                      <td>{row.webhook_configured ? 'Configured' : 'Incomplete'}</td>
                      <td>{row.last_validated_at ? new Date(row.last_validated_at).toLocaleString() : 'Never'}</td>
                      <td>{row.last_webhook_at ? new Date(row.last_webhook_at).toLocaleString() : 'Never'}</td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
