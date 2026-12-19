import { useState } from 'react';
import { api } from '../api/client';
import { IconAlert, IconMail, IconShield } from './Icons';

const EMAIL_PATTERN = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/;

export default function ForgotPasswordView({
  initialEmail = '',
  localEmailPreviewEnabled = false,
  onOpenEmailPreview,
  onBack,
}) {
  const [email, setEmail] = useState(initialEmail);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [responseNotice, setResponseNotice] = useState('');
  const [capturedLocally, setCapturedLocally] = useState(false);

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
    setResponseNotice('');
    setCapturedLocally(false);

    const normalized = email.trim().toLowerCase();
    if (!normalized) {
      setError('Please enter your registered work email address.');
      return;
    }
    if (!EMAIL_PATTERN.test(normalized)) {
      setError('Please enter a valid email address.');
      return;
    }

    setLoading(true);
    try {
      const res = await api.forgotPassword(normalized);
      setResponseNotice(res.message || 'Password recovery request processed.');
      setCapturedLocally(Boolean(res.email_captured_locally));
    } catch (err) {
      if (err.status === 503) {
        setResponseNotice(err.message);
      } else {
        setError(err.message);
      }
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <div style={{ marginBottom: 20 }}>
        <h1>Password recovery</h1>
        <p className="muted" style={{ margin: 0 }}>
          {localEmailPreviewEnabled
            ? 'SMTP is not configured locally. Recovery messages are captured in the LOCAL EMAIL PREVIEW mailbox.'
            : 'Enter your registered work email to receive a single-use password reset link.'}
        </p>
      </div>

      {error && (
        <div className="alert alert-error" style={{ marginBottom: 16 }}>
          <IconAlert size={16} />
          <span>{error}</span>
        </div>
      )}

      {responseNotice && (
        <div className="alert alert-warning" style={{ marginBottom: 16, flexDirection: 'column', alignItems: 'flex-start', gap: 8 }}>
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
            <IconShield size={16} />
            <span>{responseNotice}</span>
          </div>
          {capturedLocally && onOpenEmailPreview && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={onOpenEmailPreview}
            >
              <IconMail size={14} />
              Open Local Email Preview
            </button>
          )}
        </div>
      )}

      <form onSubmit={handleSubmit} noValidate>
        <div className="field">
          <label htmlFor="recoveryEmail">Work Email</label>
          <input
            id="recoveryEmail"
            className="input"
            type="email"
            required
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="name@hospital.org"
          />
        </div>

        <button
          className="btn btn-primary"
          type="submit"
          disabled={loading}
          style={{ width: '100%', marginTop: 8, padding: '10px 16px' }}
        >
          {loading ? 'Processing request…' : 'Request Password Recovery'}
        </button>
      </form>

      <div
        className="card-subtle"
        style={{ marginTop: 18, padding: '12px 14px', fontSize: 12.5, color: 'var(--text-secondary)' }}
      >
        {localEmailPreviewEnabled ? (
          <>
            <strong style={{ color: 'var(--text-primary)', display: 'block', marginBottom: 2 }}>
              LOCAL EMAIL PREVIEW (Dev / Demo only)
            </strong>
            No real emails are sent. Captured password-reset links remain single-use, expire
            automatically, and are stored only on localhost.
            {onOpenEmailPreview && (
              <div style={{ marginTop: 8 }}>
                <button type="button" className="btn btn-ghost btn-sm" onClick={onOpenEmailPreview}>
                  <IconMail size={14} />
                  View Local Email Preview Mailbox
                </button>
              </div>
            )}
          </>
        ) : (
          <>
            <strong style={{ color: 'var(--text-primary)', display: 'block', marginBottom: 2 }}>
              Email recovery notice
            </strong>
            Automated reset emails and OTP delivery are currently disabled because no email/SMTP
            service is configured for this server. Contact your hospital Super Admin if you cannot
            access your account.
          </>
        )}
      </div>

      <div style={{ marginTop: 16, paddingTop: 14, borderTop: '1px solid var(--border-subtle)', textAlign: 'center' }}>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={onBack}
        >
          Back to Sign In
        </button>
      </div>
    </div>
  );
}
