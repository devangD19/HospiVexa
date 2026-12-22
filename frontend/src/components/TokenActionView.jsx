import { useEffect, useRef, useState } from 'react';
import { api } from '../api/client';
import { BrandLogo, IconAlert, IconCheckCircle } from './Icons';

export default function TokenActionView({
  mode,
  token,
  isAuthenticated = false,
  onVerified,
  onDone,
}) {
  const [status, setStatus] = useState(mode === 'verify-email' ? 'loading' : 'form');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const verifiedTokenRef = useRef('');

  useEffect(() => {
    if (mode !== 'verify-email') return;
    if (!token) {
      setStatus('error');
      setError('Verification token is missing from the link.');
      return;
    }
    if (verifiedTokenRef.current === token) return;
    verifiedTokenRef.current = token;
    api
      .verifyEmail(token)
      .then((res) => {
        setStatus('success');
        setMessage(res.message || 'Email verified successfully.');
        if (onVerified) onVerified();
      })
      .catch((err) => {
        setStatus('error');
        setError(err.message);
      });
  }, [mode, token]);

  async function handleResetSubmit(e) {
    e.preventDefault();
    setError('');
    if (!token) {
      setError('Reset token is missing from the link.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('New password and confirm password do not match.');
      return;
    }
    setSubmitting(true);
    try {
      const res = await api.resetPassword({ token, new_password: newPassword });
      setStatus('success');
      setMessage(res.message || 'Password reset successfully.');
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-main" style={{ minHeight: '100vh', background: 'var(--bg-page)' }}>
      <div className="auth-card" style={{ maxWidth: 430 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 18 }}>
          <BrandLogo size={28} />
          <span className="brand-wordmark">Hospivexa</span>
        </div>

        {mode === 'verify-email' ? (
          <>
            <h1>Email verification</h1>
            {status === 'loading' && <p className="muted">Verifying your email address…</p>}
            {status === 'success' && (
              <div className="alert alert-success" style={{ marginTop: 12 }}>
                <IconCheckCircle size={16} />
                <span>{message}</span>
              </div>
            )}
            {status === 'error' && (
              <div className="alert alert-error" style={{ marginTop: 12 }}>
                <IconAlert size={16} />
                <span>{error}</span>
              </div>
            )}
          </>
        ) : (
          <>
            <h1>Set a new password</h1>
            <p className="muted" style={{ marginTop: 0, marginBottom: 16 }}>
              Choose a strong password to complete recovery and revoke all previous sessions.
            </p>
            {error && (
              <div className="alert alert-error" style={{ marginBottom: 14 }}>
                <IconAlert size={16} />
                <span>{error}</span>
              </div>
            )}
            {status === 'success' ? (
              <div className="alert alert-success">
                <IconCheckCircle size={16} />
                <span>{message}</span>
              </div>
            ) : (
              <form onSubmit={handleResetSubmit}>
                <div className="field">
                  <label htmlFor="resetNewPw">New Password</label>
                  <input
                    id="resetNewPw"
                    className="input"
                    type="password"
                    required
                    minLength={8}
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="Min 8 chars, Aa1@"
                  />
                </div>
                <div className="field">
                  <label htmlFor="resetConfirmPw">Confirm New Password</label>
                  <input
                    id="resetConfirmPw"
                    className="input"
                    type="password"
                    required
                    minLength={8}
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                  />
                </div>
                <button type="submit" className="btn btn-primary" disabled={submitting} style={{ width: '100%' }}>
                  {submitting ? 'Updating password…' : 'Reset Password'}
                </button>
              </form>
            )}
          </>
        )}

        <div style={{ marginTop: 18, paddingTop: 14, borderTop: '1px solid var(--border-subtle)', textAlign: 'center' }}>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onDone}>
            {mode === 'verify-email' && isAuthenticated
              ? 'Continue to Workspace'
              : 'Continue to Sign In'}
          </button>
        </div>
      </div>
    </div>
  );
}
