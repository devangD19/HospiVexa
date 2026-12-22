import { useMemo, useState } from 'react';
import { api } from '../api/client';
import {
  BrandIdentity,
  IconAlert,
  IconCheckCircle,
  IconEye,
  IconEyeOff,
  IconMail,
  IconShield,
} from './Icons';

const HOSPITAL_TYPES = [
  'Multispeciality Hospital',
  'General Hospital',
  'Clinic / Nursing Home',
  'Diagnostic Centre',
  'Maternity & Childcare',
  'Specialty Care Centre',
  'Trust / Charitable Hospital',
  'Other',
];

function evaluatePassword(pw) {
  const checks = {
    length: pw.length >= 8,
    upper: /[A-Z]/.test(pw),
    lower: /[a-z]/.test(pw),
    digit: /\d/.test(pw),
    special: /[^A-Za-z0-9]/.test(pw),
  };
  const score = Object.values(checks).filter(Boolean).length;
  let label = 'Weak';
  let color = '#A94F3A';
  if (score >= 5) {
    label = 'Strong';
    color = '#3F6A58';
  } else if (score === 4) {
    label = 'Good';
    color = '#516878';
  } else if (score === 3) {
    label = 'Fair';
    color = '#8C6223';
  }
  return { checks, score, label, color };
}

export default function HospitalRegisterView({
  onRegistered,
  onBackToLogin,
  onOpenLegal,
  localEmailPreviewEnabled = false,
  onOpenEmailPreview,
}) {
  const [form, setForm] = useState({
    hospital_name: '',
    hospital_type: 'Multispeciality Hospital',
    email: '',
    mobile_number: '',
    address: '',
    city: '',
    state: '',
    registration_number: '',
    full_name: '',
    representative_designation: '',
    representative_email: '',
    representative_phone: '',
    password: '',
    confirm_password: '',
    accepted_terms: false,
    accepted_privacy: false,
  });
  const [showPw, setShowPw] = useState(false);
  const [showConfirmPw, setShowConfirmPw] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [successData, setSuccessData] = useState(null);

  const pwInfo = useMemo(() => evaluatePassword(form.password), [form.password]);

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
    if (!form.hospital_name.trim() || !form.full_name.trim()) {
      setError('Hospital name and authorized representative name are required.');
      return;
    }
    if (pwInfo.score < 5) {
      setError('Password must include at least 8 characters, uppercase, lowercase, a number, and a special character.');
      return;
    }
    if (form.password !== form.confirm_password) {
      setError('Password and confirm password do not match.');
      return;
    }
    if (!form.accepted_terms || !form.accepted_privacy) {
      setError('Please accept both the Terms of Service and Privacy Policy.');
      return;
    }

    setLoading(true);
    try {
      const payload = {
        hospital_name: form.hospital_name.trim(),
        hospital_type: form.hospital_type,
        email: form.email.trim().toLowerCase(),
        mobile_number: form.mobile_number.trim(),
        address: form.address.trim(),
        city: form.city.trim(),
        state: form.state.trim(),
        registration_number: form.registration_number.trim(),
        full_name: form.full_name.trim(),
        representative_designation: form.representative_designation.trim(),
        representative_email: form.representative_email.trim().toLowerCase(),
        representative_phone: form.representative_phone.trim(),
        password: form.password,
        confirm_password: form.confirm_password,
        accepted_terms: form.accepted_terms,
        accepted_privacy: form.accepted_privacy,
      };
      const res = await api.registerHospital(payload);
      setSuccessData(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  if (successData) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span
            style={{
              width: 36,
              height: 36,
              borderRadius: '50%',
              background: '#E7EFE9',
              color: '#3F6A58',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              flexShrink: 0,
            }}
          >
            <IconCheckCircle size={20} />
          </span>
          <div>
            <h1 style={{ margin: 0, fontSize: 20 }}>Registration Complete</h1>
            <p className="muted" style={{ margin: 0 }}>
              {successData.hospital?.official_name} workspace has been created.
            </p>
          </div>
        </div>

        <div className="card-subtle" style={{ padding: '14px 16px', fontSize: 13 }}>
          <strong style={{ display: 'block', marginBottom: 8, color: '#292D2A' }}>
            Quick Setup Steps
          </strong>
          <ol style={{ margin: 0, paddingLeft: 18, display: 'flex', flexDirection: 'column', gap: 6, color: 'var(--text-secondary)' }}>
            <li><strong>Registration received:</strong> Your hospital profile and initial Hospital Admin account have been created.</li>
            <li><strong>Verify your email:</strong> Confirm <code>{successData.admin?.email}</code> using the single-use verification link.</li>
            <li><strong>Complete hospital setup:</strong> Finish your profile details and upload applicable registration documents for private record-keeping.</li>
            <li><strong>Start immediately:</strong> Your workspace activates automatically with no manual Platform Admin approval required.</li>
          </ol>
        </div>

        {successData.email_notice && (
          <div className={`alert ${successData.email_sent ? 'alert-success' : 'alert-warning'}`} style={{ flexDirection: 'column', alignItems: 'flex-start', gap: 8 }}>
            <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
              <IconShield size={16} />
              <span>{successData.email_notice}</span>
            </div>
            {successData.email_captured_locally && localEmailPreviewEnabled && onOpenEmailPreview && (
              <button type="button" className="btn btn-secondary btn-sm" onClick={onOpenEmailPreview}>
                <IconMail size={14} />
                Open Local Email Preview
              </button>
            )}
          </div>
        )}

        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn btn-primary"
            style={{ flex: 1 }}
            onClick={() =>
              onRegistered(
                successData.access_token,
                successData.admin,
                successData.email_notice
              )
            }
          >
            Continue to Onboarding Portal
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={onBackToLogin}
          >
            Back to Sign In
          </button>
        </div>
      </div>
    );
  }

  return (
    <div>
      <div style={{ marginBottom: 16 }}>
        <div className="mobile-only-brand" style={{ marginBottom: 12 }}>
          <BrandIdentity markSize={38} nameSize={20} gap={11} />
        </div>
        <h1>Register your hospital</h1>
        <p className="muted" style={{ margin: 0 }}>
          Create your self-service hospital workspace. Verify your email and start engaging patients right away.
        </p>
      </div>

      {error && (
        <div className="alert alert-error" role="alert" style={{ marginBottom: 14 }}>
          <IconAlert size={16} />
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleSubmit} noValidate style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        {/* Section 1: Hospital Information */}
        <div className="card-subtle" style={{ padding: '12px 14px' }}>
          <div style={{ fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--sage)', marginBottom: 10 }}>
            Hospital Information
          </div>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="hospitalName">Hospital Name *</label>
              <input
                id="hospitalName"
                className="input"
                required
                value={form.hospital_name}
                onChange={(e) => setForm({ ...form, hospital_name: e.target.value })}
                placeholder="Sunrise Multispeciality Hospital"
              />
            </div>
            <div className="field">
              <label htmlFor="hospitalType">Hospital Type</label>
              <select
                id="hospitalType"
                className="select"
                value={form.hospital_type}
                onChange={(e) => setForm({ ...form, hospital_type: e.target.value })}
              >
                {HOSPITAL_TYPES.map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
            </div>
          </div>

          <div className="form-grid">
            <div className="field">
              <label htmlFor="regEmail">Official Hospital Email *</label>
              <input
                id="regEmail"
                className="input"
                type="email"
                required
                value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
                placeholder="admin@hospital.org"
              />
            </div>
            <div className="field">
              <label htmlFor="regMobile">Contact Number *</label>
              <input
                id="regMobile"
                className="input"
                required
                value={form.mobile_number}
                onChange={(e) => setForm({ ...form, mobile_number: e.target.value })}
                placeholder="+919876543210"
              />
            </div>
          </div>

          <div className="field">
            <label htmlFor="regAddress">Address</label>
            <input
              id="regAddress"
              className="input"
              value={form.address}
              onChange={(e) => setForm({ ...form, address: e.target.value })}
              placeholder="Street address, area, landmark"
            />
          </div>

          <div className="form-grid">
            <div className="field">
              <label htmlFor="regCity">City</label>
              <input
                id="regCity"
                className="input"
                value={form.city}
                onChange={(e) => setForm({ ...form, city: e.target.value })}
                placeholder="Pune"
              />
            </div>
            <div className="field">
              <label htmlFor="regState">State</label>
              <input
                id="regState"
                className="input"
                value={form.state}
                onChange={(e) => setForm({ ...form, state: e.target.value })}
                placeholder="Maharashtra"
              />
            </div>
          </div>

          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="regLicence">Registration / Licence Number (where applicable)</label>
            <input
              id="regLicence"
              className="input"
              value={form.registration_number}
              onChange={(e) => setForm({ ...form, registration_number: e.target.value })}
              placeholder="e.g., MH/CEA/2024/00123"
            />
          </div>
        </div>

        {/* Section 2: Authorized Representative */}
        <div className="card-subtle" style={{ padding: '12px 14px' }}>
          <div style={{ fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--sage)', marginBottom: 10 }}>
            Authorized Representative
          </div>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="repName">Full Name *</label>
              <input
                id="repName"
                className="input"
                required
                value={form.full_name}
                onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                placeholder="Dr. Kavita Rao"
              />
            </div>
            <div className="field">
              <label htmlFor="repDesignation">Designation</label>
              <input
                id="repDesignation"
                className="input"
                value={form.representative_designation}
                onChange={(e) => setForm({ ...form, representative_designation: e.target.value })}
                placeholder="Medical Superintendent"
              />
            </div>
          </div>
          <div className="form-grid" style={{ marginBottom: 0 }}>
            <div className="field" style={{ marginBottom: 0 }}>
              <label htmlFor="repEmail">Representative Email (if different)</label>
              <input
                id="repEmail"
                className="input"
                type="email"
                value={form.representative_email}
                onChange={(e) => setForm({ ...form, representative_email: e.target.value })}
                placeholder="Optional"
              />
            </div>
            <div className="field" style={{ marginBottom: 0 }}>
              <label htmlFor="repPhone">Representative Contact (if different)</label>
              <input
                id="repPhone"
                className="input"
                value={form.representative_phone}
                onChange={(e) => setForm({ ...form, representative_phone: e.target.value })}
                placeholder="Optional"
              />
            </div>
          </div>
        </div>

        {/* Section 3: Account Credentials */}
        <div className="card-subtle" style={{ padding: '12px 14px' }}>
          <div style={{ fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--sage)', marginBottom: 10 }}>
            Account Information
          </div>
          <div className="form-grid">
            <div className="field" style={{ marginBottom: 6 }}>
              <label htmlFor="regPw">Password *</label>
              <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
                <input
                  id="regPw"
                  className="input"
                  type={showPw ? 'text' : 'password'}
                  required
                  minLength={8}
                  value={form.password}
                  onChange={(e) => setForm({ ...form, password: e.target.value })}
                  placeholder="Min 8 chars, Aa1@"
                  style={{ paddingRight: 36, width: '100%' }}
                />
                <button
                  type="button"
                  onClick={() => setShowPw((v) => !v)}
                  aria-label={showPw ? 'Hide password' : 'Show password'}
                  style={{ position: 'absolute', right: 8, background: 'none', border: 'none', padding: 4, cursor: 'pointer', color: 'var(--text-muted)', display: 'flex' }}
                >
                  {showPw ? <IconEyeOff size={15} /> : <IconEye size={15} />}
                </button>
              </div>
            </div>
            <div className="field" style={{ marginBottom: 6 }}>
              <label htmlFor="regConfirmPw">Confirm Password *</label>
              <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
                <input
                  id="regConfirmPw"
                  className="input"
                  type={showConfirmPw ? 'text' : 'password'}
                  required
                  minLength={8}
                  value={form.confirm_password}
                  onChange={(e) => setForm({ ...form, confirm_password: e.target.value })}
                  style={{ paddingRight: 36, width: '100%' }}
                />
                <button
                  type="button"
                  onClick={() => setShowConfirmPw((v) => !v)}
                  aria-label={showConfirmPw ? 'Hide confirm password' : 'Show confirm password'}
                  style={{ position: 'absolute', right: 8, background: 'none', border: 'none', padding: 4, cursor: 'pointer', color: 'var(--text-muted)', display: 'flex' }}
                >
                  {showConfirmPw ? <IconEyeOff size={15} /> : <IconEye size={15} />}
                </button>
              </div>
            </div>
          </div>

          {form.password && (
            <div style={{ marginTop: 4 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11.5, marginBottom: 4 }}>
                <span className="muted">Password strength</span>
                <strong style={{ color: pwInfo.color }}>{pwInfo.label}</strong>
              </div>
              <div style={{ height: 5, background: '#E2DFD7', borderRadius: 4, overflow: 'hidden' }}>
                <div
                  style={{
                    width: `${(pwInfo.score / 5) * 100}%`,
                    height: '100%',
                    background: pwInfo.color,
                    transition: 'width 0.15s ease',
                  }}
                />
              </div>
              <div style={{ display: 'flex', gap: '4px 10px', flexWrap: 'wrap', fontSize: 11, marginTop: 6, color: 'var(--text-muted)' }}>
                <span style={{ color: pwInfo.checks.length ? '#3F6A58' : undefined }}>{pwInfo.checks.length ? '✓' : '○'} 8+ chars</span>
                <span style={{ color: pwInfo.checks.upper ? '#3F6A58' : undefined }}>{pwInfo.checks.upper ? '✓' : '○'} Uppercase</span>
                <span style={{ color: pwInfo.checks.lower ? '#3F6A58' : undefined }}>{pwInfo.checks.lower ? '✓' : '○'} Lowercase</span>
                <span style={{ color: pwInfo.checks.digit ? '#3F6A58' : undefined }}>{pwInfo.checks.digit ? '✓' : '○'} Number</span>
                <span style={{ color: pwInfo.checks.special ? '#3F6A58' : undefined }}>{pwInfo.checks.special ? '✓' : '○'} Special</span>
              </div>
            </div>
          )}
        </div>

        {/* Section 4: Legal Acceptance */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: 12.5 }}>
          <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={form.accepted_terms}
              onChange={(e) => setForm({ ...form, accepted_terms: e.target.checked })}
              style={{ marginTop: 2 }}
            />
            <span>
              I accept the{' '}
              <button
                type="button"
                onClick={() => onOpenLegal('terms_of_service')}
                style={{ background: 'none', border: 'none', padding: 0, color: 'var(--sage)', textDecoration: 'underline', cursor: 'pointer' }}
              >
                Terms of Service
              </button>
              .
            </span>
          </label>
          <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={form.accepted_privacy}
              onChange={(e) => setForm({ ...form, accepted_privacy: e.target.checked })}
              style={{ marginTop: 2 }}
            />
            <span>
              I accept the{' '}
              <button
                type="button"
                onClick={() => onOpenLegal('privacy_policy')}
                style={{ background: 'none', border: 'none', padding: 0, color: 'var(--sage)', textDecoration: 'underline', cursor: 'pointer' }}
              >
                Privacy Policy
              </button>{' '}
              and acknowledge the{' '}
              <button
                type="button"
                onClick={() => onOpenLegal('hospital_responsibility_policy')}
                style={{ background: 'none', border: 'none', padding: 0, color: 'var(--sage)', textDecoration: 'underline', cursor: 'pointer' }}
              >
                Hospital Responsibility Policy
              </button>
              .
            </span>
          </label>
        </div>

        <button
          className="btn btn-primary"
          type="submit"
          disabled={loading}
          style={{ width: '100%', padding: '10px 16px' }}
        >
          {loading ? 'Submitting registration…' : 'Register Hospital Account'}
        </button>
      </form>

      <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border-subtle)', textAlign: 'center' }}>
        <button type="button" className="btn btn-ghost btn-sm" onClick={onBackToLogin}>
          Already registered? Back to Sign In
        </button>
      </div>
    </div>
  );
}
