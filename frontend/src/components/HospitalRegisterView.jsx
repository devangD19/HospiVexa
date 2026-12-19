import { useState } from 'react';
import { api } from '../api/client';
import { IconAlert } from './Icons';

export default function HospitalRegisterView({ onRegistered, onBackToLogin, onOpenLegal }) {
  const [form, setForm] = useState({
    hospital_name: '',
    full_name: '',
    email: '',
    mobile_number: '',
    password: '',
    confirm_password: '',
    accepted_terms: false,
    accepted_privacy: false,
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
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
      const res = await api.registerHospital(form);
      onRegistered(res.access_token, res.admin, res.email_notice);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <div style={{ marginBottom: 18 }}>
        <h1>Register your hospital</h1>
        <p className="muted" style={{ margin: 0 }}>
          Submit your hospital account for onboarding and Platform Admin verification.
        </p>
      </div>

      {error && (
        <div className="alert alert-error" style={{ marginBottom: 14 }}>
          <IconAlert size={16} />
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleSubmit}>
        <div className="field">
          <label htmlFor="hospitalName">Hospital Official Name *</label>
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
          <label htmlFor="repName">Representative Full Name *</label>
          <input
            id="repName"
            className="input"
            required
            value={form.full_name}
            onChange={(e) => setForm({ ...form, full_name: e.target.value })}
            placeholder="Dr. Kavita Rao"
          />
        </div>

        <div className="form-grid">
          <div className="field">
            <label htmlFor="regEmail">Official Email *</label>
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
            <label htmlFor="regMobile">Mobile Number *</label>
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

        <div className="form-grid">
          <div className="field">
            <label htmlFor="regPw">Password *</label>
            <input
              id="regPw"
              className="input"
              type="password"
              required
              minLength={8}
              value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })}
              placeholder="Min 8 chars, Aa1@"
            />
          </div>
          <div className="field">
            <label htmlFor="regConfirmPw">Confirm Password *</label>
            <input
              id="regConfirmPw"
              className="input"
              type="password"
              required
              minLength={8}
              value={form.confirm_password}
              onChange={(e) => setForm({ ...form, confirm_password: e.target.value })}
            />
          </div>
        </div>
        <p className="field-hint" style={{ marginTop: -6, marginBottom: 12 }}>
          Use uppercase, lowercase, a number, and a special character.
        </p>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginBottom: 16, fontSize: 12.5 }}>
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

      <div style={{ marginTop: 16, paddingTop: 14, borderTop: '1px solid var(--border-subtle)', textAlign: 'center' }}>
        <button type="button" className="btn btn-ghost btn-sm" onClick={onBackToLogin}>
          Already registered? Back to Sign In
        </button>
      </div>
    </div>
  );
}
