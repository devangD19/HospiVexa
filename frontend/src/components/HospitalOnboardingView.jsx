import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { IconAlert, IconCheckCircle, IconFileText, IconShield } from './Icons';

const STATUS_META = {
  pending: { label: 'Pending Review', badge: 'badge badge-ochre' },
  under_review: { label: 'Under Review', badge: 'badge badge-slate' },
  additional_info_required: { label: 'Additional Information Required', badge: 'badge badge-ochre' },
  verified: { label: 'Verified & Active', badge: 'badge badge-sage' },
  rejected: { label: 'Rejected', badge: 'badge badge-terracotta' },
  suspended: { label: 'Suspended', badge: 'badge badge-terracotta' },
};

const DOC_TYPES = [
  { value: 'registration_certificate', label: 'Hospital Registration Certificate' },
  { value: 'operating_licence', label: 'Applicable Operating Licence' },
  { value: 'legal_entity_certificate', label: 'Legal Entity Registration Certificate' },
  { value: 'authorisation_letter', label: 'Authorisation Letter' },
  { value: 'supporting_document', label: 'Other Supporting Document' },
];

export default function HospitalOnboardingView({
  admin,
  initialSection = 'status',
  emailNotice = '',
  localEmailPreviewEnabled = false,
  onOpenEmailPreview,
  onRefreshUser,
}) {
  const [section, setSection] = useState(initialSection);
  const [hospital, setHospital] = useState(null);
  const [form, setForm] = useState({});
  const [docType, setDocType] = useState('registration_certificate');
  const [docFile, setDocFile] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState(emailNotice);

  const isHospitalAdmin = admin?.role === 'admin';

  async function loadHospital() {
    setError('');
    try {
      const res = await api.getMyHospital();
      const h = res.hospital;
      setHospital(h);
      const p = h.profile || {};
      setForm({
        official_name: h.official_name || '',
        official_email: h.official_email || '',
        contact_number: h.contact_number || '',
        hospital_type: p.hospital_type || '',
        year_established: p.year_established || '',
        website: p.website || '',
        legal_entity_name: p.legal_entity_name || '',
        entity_type: p.entity_type || '',
        registration_number: p.registration_number || '',
        registration_authority: p.registration_authority || '',
        registration_state: p.registration_state || '',
        issue_date: p.issue_date ? String(p.issue_date).slice(0, 10) : '',
        expiry_date: p.expiry_date ? String(p.expiry_date).slice(0, 10) : '',
        gstin: p.gstin || '',
        registered_address: p.registered_address || '',
        operating_address: p.operating_address || '',
        city: p.city || '',
        state: p.state || '',
        pin_code: p.pin_code || '',
        country: p.country || 'India',
        representative_name: p.representative_name || '',
        representative_designation: p.representative_designation || '',
        representative_email: p.representative_email || '',
        representative_phone: p.representative_phone || '',
        representative_authorized: Boolean(p.representative_authorized),
      });
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    setSection(initialSection);
  }, [initialSection]);

  useEffect(() => {
    loadHospital();
  }, []);

  async function handleSaveProfile(submitForReview) {
    setError('');
    setNotice('');
    setLoading(true);
    try {
      const res = await api.saveHospitalProfile({ ...form, submit_for_review: submitForReview });
      setHospital(res.hospital);
      setNotice(
        submitForReview
          ? 'Hospital profile submitted for Platform Admin review.'
          : 'Hospital profile draft saved.'
      );
      if (submitForReview) setSection('status');
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleUploadDoc(e) {
    e.preventDefault();
    if (!docFile) {
      setError('Please select a PDF, JPG, or PNG file.');
      return;
    }
    setError('');
    setNotice('');
    setLoading(true);
    try {
      await api.uploadHospitalDocument(docType, docFile);
      setDocFile(null);
      setNotice('Document uploaded securely to private storage.');
      loadHospital();
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleDownload(doc) {
    setError('');
    try {
      const resp = await api.downloadOwnDocument(doc.id);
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

  async function handleResendVerification() {
    setError('');
    setNotice('');
    try {
      const res = await api.resendVerification();
      setNotice(res.message);
      if (onRefreshUser) {
        await onRefreshUser();
      }
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleRefreshStatus() {
    setError('');
    setNotice('');
    await loadHospital();
    if (onRefreshUser) {
      await onRefreshUser();
    }
  }

  if (!hospital) {
    return (
      <div className="card">
        {error ? (
          <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>
        ) : (
          <div className="muted">Loading hospital onboarding workspace…</div>
        )}
      </div>
    );
  }

  const stMeta = STATUS_META[hospital.verification_status] || STATUS_META.pending;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>{hospital.official_name}</h2>
          <p>Hospital onboarding, profile details, verification documents, and approval status.</p>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={handleRefreshStatus}>
            Refresh Status
          </button>
          <span className={stMeta.badge}>{stMeta.label}</span>
        </div>
      </div>

      {!admin?.email_verified && (
        <div className="alert alert-warning">
          <IconShield size={16} />
          <div style={{ flex: 1 }}>
            <strong>Email verification pending.</strong> Your account email must be verified before
            workspace activation.{' '}
            <button
              type="button"
              onClick={handleResendVerification}
              style={{ background: 'none', border: 'none', padding: 0, color: 'inherit', fontWeight: 600, textDecoration: 'underline', cursor: 'pointer' }}
            >
              Resend verification email
            </button>
            {localEmailPreviewEnabled && onOpenEmailPreview && (
              <>
                {' · '}
                <button
                  type="button"
                  onClick={onOpenEmailPreview}
                  style={{ background: 'none', border: 'none', padding: 0, color: 'inherit', fontWeight: 600, textDecoration: 'underline', cursor: 'pointer' }}
                >
                  Open Local Email Preview
                </button>
              </>
            )}
          </div>
        </div>
      )}

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}
      {notice && <div className="alert alert-success"><IconCheckCircle size={16} /><span>{notice}</span></div>}

      <div className="toolbar">
        <button
          type="button"
          className={`btn btn-sm ${section === 'status' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setSection('status')}
        >
          Application Status
        </button>
        <button
          type="button"
          className={`btn btn-sm ${section === 'profile' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setSection('profile')}
        >
          Hospital Profile
        </button>
        <button
          type="button"
          className={`btn btn-sm ${section === 'documents' ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setSection('documents')}
        >
          Documents ({(hospital.documents || []).length})
        </button>
      </div>

      {section === 'status' && (
        <div className="grid-sidebar-split">
          <section className="card">
            <div className="card-header" style={{ marginBottom: 12 }}>
              <h3 className="card-title">Verification Status</h3>
              <span className={stMeta.badge}>{stMeta.label}</span>
            </div>
            <p className="muted" style={{ marginTop: 0, lineHeight: 1.6 }}>
              Uploading a registration certificate does <strong>not</strong> automatically verify
              your hospital. Approval requires deliberate review by a Hospivexa Platform Admin. No
              government registry check is claimed unless externally verified.
            </p>
            {hospital.rejection_reason && (
              <div className="alert alert-error" style={{ marginTop: 12 }}>
                <IconAlert size={16} />
                <div><strong>Reviewer note:</strong> {hospital.rejection_reason}</div>
              </div>
            )}
            <div style={{ marginTop: 16, display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 12 }}>
              <div className="card-subtle">
                <div className="muted">Email Verified</div>
                <div style={{ fontWeight: 600, marginTop: 4 }}>{admin?.email_verified ? 'Yes' : 'Pending'}</div>
              </div>
              <div className="card-subtle">
                <div className="muted">Profile Submitted</div>
                <div style={{ fontWeight: 600, marginTop: 4 }}>{hospital.profile?.submitted_at ? 'Yes' : 'Incomplete'}</div>
              </div>
              <div className="card-subtle">
                <div className="muted">Documents Uploaded</div>
                <div style={{ fontWeight: 600, marginTop: 4 }}>{(hospital.documents || []).length}</div>
              </div>
            </div>
          </section>

          <aside className="card">
            <h3 className="card-title" style={{ marginBottom: 12 }}>Status History</h3>
            {(hospital.verification_history || []).length === 0 ? (
              <div className="muted">No status changes yet.</div>
            ) : (
              hospital.verification_history.map((item) => (
                <div key={item.id} className="dept-row" style={{ flexDirection: 'column', alignItems: 'flex-start', gap: 2 }}>
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                    <span className={(STATUS_META[item.new_status] || STATUS_META.pending).badge}>
                      {item.new_status.replaceAll('_', ' ')}
                    </span>
                    <span className="muted tabular">{String(item.created_at)}</span>
                  </div>
                  <div className="muted">{item.reason || '—'}</div>
                </div>
              ))
            )}
          </aside>
        </div>
      )}

      {section === 'profile' && (
        <section className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">Hospital Profile Setup</h3>
              <p className="card-desc">Complete Sections A through D before submitting for review.</p>
            </div>
          </div>

          <h4 style={{ margin: '8px 0 10px', fontSize: 13.5, color: 'var(--sage)' }}>Section A — Hospital Details</h4>
          <div className="form-grid">
            <div className="field"><label>Official Hospital Name *</label><input className="input" disabled={!isHospitalAdmin} value={form.official_name || ''} onChange={(e) => setForm({ ...form, official_name: e.target.value })} /></div>
            <div className="field"><label>Hospital Type *</label><input className="input" disabled={!isHospitalAdmin} placeholder="Multispeciality / Clinic / Nursing Home" value={form.hospital_type || ''} onChange={(e) => setForm({ ...form, hospital_type: e.target.value })} /></div>
            <div className="field"><label>Year Established</label><input className="input" type="number" disabled={!isHospitalAdmin} value={form.year_established || ''} onChange={(e) => setForm({ ...form, year_established: e.target.value })} /></div>
            <div className="field"><label>Official Email *</label><input className="input" type="email" disabled={!isHospitalAdmin} value={form.official_email || ''} onChange={(e) => setForm({ ...form, official_email: e.target.value })} /></div>
            <div className="field"><label>Contact Number *</label><input className="input" disabled={!isHospitalAdmin} value={form.contact_number || ''} onChange={(e) => setForm({ ...form, contact_number: e.target.value })} /></div>
            <div className="field"><label>Website (Optional)</label><input className="input" disabled={!isHospitalAdmin} placeholder="https://" value={form.website || ''} onChange={(e) => setForm({ ...form, website: e.target.value })} /></div>
          </div>

          <hr className="divider" />
          <h4 style={{ margin: '0 0 10px', fontSize: 13.5, color: 'var(--sage)' }}>Section B — Legal Information</h4>
          <div className="form-grid">
            <div className="field"><label>Legal Entity Name *</label><input className="input" disabled={!isHospitalAdmin} value={form.legal_entity_name || ''} onChange={(e) => setForm({ ...form, legal_entity_name: e.target.value })} /></div>
            <div className="field"><label>Entity Type</label><input className="input" disabled={!isHospitalAdmin} placeholder="Trust / Pvt Ltd / LLP / Society" value={form.entity_type || ''} onChange={(e) => setForm({ ...form, entity_type: e.target.value })} /></div>
            <div className="field"><label>Registration / Licence Number *</label><input className="input" disabled={!isHospitalAdmin} value={form.registration_number || ''} onChange={(e) => setForm({ ...form, registration_number: e.target.value })} /></div>
            <div className="field"><label>Registration Authority *</label><input className="input" disabled={!isHospitalAdmin} value={form.registration_authority || ''} onChange={(e) => setForm({ ...form, registration_authority: e.target.value })} /></div>
            <div className="field"><label>Registration State</label><input className="input" disabled={!isHospitalAdmin} value={form.registration_state || ''} onChange={(e) => setForm({ ...form, registration_state: e.target.value })} /></div>
            <div className="field"><label>Issue Date</label><input className="input" type="date" disabled={!isHospitalAdmin} value={form.issue_date || ''} onChange={(e) => setForm({ ...form, issue_date: e.target.value })} /></div>
            <div className="field"><label>Expiry Date (If applicable)</label><input className="input" type="date" disabled={!isHospitalAdmin} value={form.expiry_date || ''} onChange={(e) => setForm({ ...form, expiry_date: e.target.value })} /></div>
            <div className="field"><label>GSTIN (Optional)</label><input className="input" disabled={!isHospitalAdmin} value={form.gstin || ''} onChange={(e) => setForm({ ...form, gstin: e.target.value })} /></div>
          </div>

          <hr className="divider" />
          <h4 style={{ margin: '0 0 10px', fontSize: 13.5, color: 'var(--sage)' }}>Section C — Address</h4>
          <div className="form-grid">
            <div className="field"><label>Registered Address *</label><input className="input" disabled={!isHospitalAdmin} value={form.registered_address || ''} onChange={(e) => setForm({ ...form, registered_address: e.target.value })} /></div>
            <div className="field"><label>Operating Address</label><input className="input" disabled={!isHospitalAdmin} value={form.operating_address || ''} onChange={(e) => setForm({ ...form, operating_address: e.target.value })} /></div>
            <div className="field"><label>City *</label><input className="input" disabled={!isHospitalAdmin} value={form.city || ''} onChange={(e) => setForm({ ...form, city: e.target.value })} /></div>
            <div className="field"><label>State *</label><input className="input" disabled={!isHospitalAdmin} value={form.state || ''} onChange={(e) => setForm({ ...form, state: e.target.value })} /></div>
            <div className="field"><label>PIN Code *</label><input className="input" disabled={!isHospitalAdmin} value={form.pin_code || ''} onChange={(e) => setForm({ ...form, pin_code: e.target.value })} /></div>
            <div className="field"><label>Country</label><input className="input" disabled={!isHospitalAdmin} value={form.country || 'India'} onChange={(e) => setForm({ ...form, country: e.target.value })} /></div>
          </div>

          <hr className="divider" />
          <h4 style={{ margin: '0 0 10px', fontSize: 13.5, color: 'var(--sage)' }}>Section D — Hospital Representative</h4>
          <div className="form-grid">
            <div className="field"><label>Full Name *</label><input className="input" disabled={!isHospitalAdmin} value={form.representative_name || ''} onChange={(e) => setForm({ ...form, representative_name: e.target.value })} /></div>
            <div className="field"><label>Designation *</label><input className="input" disabled={!isHospitalAdmin} placeholder="Medical Superintendent / Director" value={form.representative_designation || ''} onChange={(e) => setForm({ ...form, representative_designation: e.target.value })} /></div>
            <div className="field"><label>Official Email</label><input className="input" type="email" disabled={!isHospitalAdmin} value={form.representative_email || ''} onChange={(e) => setForm({ ...form, representative_email: e.target.value })} /></div>
            <div className="field"><label>Contact Number</label><input className="input" disabled={!isHospitalAdmin} value={form.representative_phone || ''} onChange={(e) => setForm({ ...form, representative_phone: e.target.value })} /></div>
          </div>
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, marginBottom: 16 }}>
            <input
              type="checkbox"
              disabled={!isHospitalAdmin}
              checked={Boolean(form.representative_authorized)}
              onChange={(e) => setForm({ ...form, representative_authorized: e.target.checked })}
            />
            I confirm I am authorised to represent this hospital on Hospivexa.
          </label>

          {isHospitalAdmin && (
            <div className="row-actions">
              <button type="button" className="btn btn-secondary" disabled={loading} onClick={() => handleSaveProfile(false)}>
                Save Draft
              </button>
              <button type="button" className="btn btn-primary" disabled={loading} onClick={() => handleSaveProfile(true)}>
                {loading ? 'Saving…' : 'Submit Profile for Review'}
              </button>
            </div>
          )}
        </section>
      )}

      {section === 'documents' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {isHospitalAdmin && (
            <section className="card">
              <div className="card-header" style={{ marginBottom: 12 }}>
                <div>
                  <h3 className="card-title">Section E — Upload Verification Document</h3>
                  <p className="card-desc">
                    Accepted formats: PDF, JPG, PNG (max 5 MB). Files are stored privately and never exposed publicly.
                  </p>
                </div>
              </div>
              <form onSubmit={handleUploadDoc} className="toolbar">
                <select className="select" style={{ maxWidth: 270 }} value={docType} onChange={(e) => setDocType(e.target.value)}>
                  {DOC_TYPES.map((d) => (
                    <option key={d.value} value={d.value}>{d.label}</option>
                  ))}
                </select>
                <input
                  type="file"
                  accept=".pdf,.jpg,.jpeg,.png"
                  className="file-input"
                  onChange={(e) => setDocFile(e.target.files?.[0] || null)}
                />
                <button type="submit" className="btn btn-primary" disabled={loading}>
                  Upload Document
                </button>
              </form>
            </section>
          )}

          <section className="card card-flush">
            <div className="card-header">
              <h3 className="card-title" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <IconFileText size={16} />
                Submitted Documents ({(hospital.documents || []).length})
              </h3>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Document Type</th>
                    <th>Filename</th>
                    <th className="num">Size</th>
                    <th>Uploaded</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {(hospital.documents || []).length === 0 ? (
                    <tr><td colSpan={5} className="table-empty">No documents uploaded yet.</td></tr>
                  ) : (
                    hospital.documents.map((doc) => (
                      <tr key={doc.id}>
                        <td>{doc.document_type.replaceAll('_', ' ')}</td>
                        <td>{doc.original_filename}</td>
                        <td className="num">{Math.max(1, Math.round(doc.file_size_bytes / 1024))} KB</td>
                        <td className="muted tabular">{String(doc.created_at)}</td>
                        <td>
                          {isHospitalAdmin ? (
                            <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleDownload(doc)}>
                              Download
                            </button>
                          ) : (
                            <span className="muted">Restricted</span>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
