import { useEffect, useState } from 'react';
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

const EMAIL_PATTERN = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/;

function formatSeconds(sec) {
  const s = Math.max(0, Number(sec) || 0);
  const mm = Math.floor(s / 60);
  const ss = s % 60;
  return `${mm}:${String(ss).padStart(2, '0')}`;
}

export default function ForgotPasswordView({
  initialEmail = '',
  localEmailPreviewEnabled = false,
  onOpenEmailPreview,
  onBack,
}) {
  const [step, setStep] = useState(1); // 1: Email, 2: OTP, 3: New Password, 4: Success
  const [email, setEmail] = useState(initialEmail);
  const [otp, setOtp] = useState('');
  const [resetToken, setResetToken] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showNewPw, setShowNewPw] = useState(false);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [capturedLocally, setCapturedLocally] = useState(false);
  const [expiryLeft, setExpiryLeft] = useState(0);
  const [cooldownLeft, setCooldownLeft] = useState(0);

  useEffect(() => {
    if (step !== 2) return undefined;
    const timer = setInterval(() => {
      setExpiryLeft((prev) => (prev > 0 ? prev - 1 : 0));
      setCooldownLeft((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [step]);

  async function handleRequestOtp(e) {
    if (e) e.preventDefault();
    setError('');
    setNotice('');

    const normalized = email.trim().toLowerCase();
    if (!normalized || !EMAIL_PATTERN.test(normalized)) {
      setError('Please enter a valid registered email address.');
      return;
    }

    setLoading(true);
    try {
      const res = await api.requestPasswordResetOtp(normalized);
      setNotice(res.message || 'Password recovery OTP request processed.');
      setCapturedLocally(Boolean(res.email_captured_locally));
      setExpiryLeft(Number(res.expires_in_seconds || 300));
      setCooldownLeft(Number(res.resend_cooldown_seconds || 60));
      setOtp('');
      setStep(2);
    } catch (err) {
      if (err.status === 503) {
        setNotice(err.message);
      } else {
        setError(err.message);
      }
    } finally {
      setLoading(false);
    }
  }

  async function handleVerifyOtp(e) {
    e.preventDefault();
    setError('');
    const cleanOtp = otp.trim();
    if (!/^\d{6}$/.test(cleanOtp)) {
      setError('Please enter the 6-digit numeric OTP.');
      return;
    }

    setLoading(true);
    try {
      const res = await api.verifyPasswordResetOtp(email.trim().toLowerCase(), cleanOtp);
      setResetToken(res.reset_token);
      setNotice(res.message || 'OTP verified. Choose your new password.');
      setStep(3);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleResetPassword(e) {
    e.preventDefault();
    setError('');
    if (newPassword.length < 8) {
      setError('Password must be at least 8 characters long.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('New password and confirm password do not match.');
      return;
    }

    setLoading(true);
    try {
      const res = await api.resetPasswordWithOtp({
        reset_token: resetToken,
        new_password: newPassword,
        confirm_password: confirmPassword,
      });
      setNotice(res.message || 'Password reset successfully.');
      setStep(4);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <div style={{ marginBottom: 18 }}>
        <div className="mobile-only-brand" style={{ marginBottom: 12 }}>
          <BrandIdentity markSize={38} nameSize={20} gap={11} />
        </div>
        <h1>Password recovery</h1>
        <p className="muted" style={{ margin: 0 }}>
          {step === 1 && 'Step 1 of 3 — Enter your registered email to request a 6-digit OTP.'}
          {step === 2 && 'Step 2 of 3 — Enter the 6-digit OTP code to verify your identity.'}
          {step === 3 && 'Step 3 of 3 — Set a strong new password for your account.'}
          {step === 4 && 'Your password has been updated and previous sessions were revoked.'}
        </p>
      </div>

      {/* Simple 3-step indicator */}
      {step <= 3 && (
        <div style={{ display: 'flex', gap: 6, marginBottom: 16 }}>
          {[
            { num: 1, label: 'Email' },
            { num: 2, label: 'Verify OTP' },
            { num: 3, label: 'New Password' },
          ].map((item) => (
            <div
              key={item.num}
              style={{
                flex: 1,
                textAlign: 'center',
                fontSize: 11.5,
                fontWeight: step === item.num ? 600 : 500,
                padding: '6px 4px',
                borderRadius: 4,
                background: step >= item.num ? '#E7EFE9' : 'var(--bg-muted)',
                color: step >= item.num ? '#3F6A58' : 'var(--text-muted)',
                border: `1px solid ${step === item.num ? '#C5D6CC' : 'transparent'}`,
              }}
            >
              {item.num}. {item.label}
            </div>
          ))}
        </div>
      )}

      {error && (
        <div className="alert alert-error" role="alert" style={{ marginBottom: 14 }}>
          <IconAlert size={16} />
          <span>{error}</span>
        </div>
      )}

      {notice && step !== 4 && (
        <div
          className={`alert ${capturedLocally ? 'alert-warning' : 'alert-info'}`}
          style={{ marginBottom: 14, flexDirection: 'column', alignItems: 'flex-start', gap: 8 }}
        >
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
            <IconShield size={16} />
            <span>{notice}</span>
          </div>
          {capturedLocally && localEmailPreviewEnabled && onOpenEmailPreview && (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={onOpenEmailPreview}
            >
              <IconMail size={14} />
              Open Local Demo OTP Mailbox
            </button>
          )}
        </div>
      )}

      {step === 1 && (
        <form onSubmit={handleRequestOtp} noValidate>
          <div className="field">
            <label htmlFor="recoveryEmail">Registered Work Email</label>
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
            {loading ? 'Sending OTP…' : 'Send 6-Digit OTP'}
          </button>
        </form>
      )}

      {step === 2 && (
        <form onSubmit={handleVerifyOtp} noValidate>
          <div className="field">
            <label htmlFor="otpInput">6-Digit OTP Code</label>
            <input
              id="otpInput"
              className="input"
              inputMode="numeric"
              maxLength={6}
              autoComplete="one-time-code"
              value={otp}
              onChange={(e) => setOtp(e.target.value.replace(/\D/g, '').slice(0, 6))}
              placeholder="000000"
              style={{
                textAlign: 'center',
                fontSize: 22,
                letterSpacing: '0.3em',
                fontFamily: 'var(--font-mono)',
                fontWeight: 600,
              }}
            />
          </div>

          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              fontSize: 12,
              color: 'var(--text-secondary)',
              marginBottom: 14,
            }}
          >
            <span>
              {expiryLeft > 0 ? (
                <>Expires in <strong>{formatSeconds(expiryLeft)}</strong></>
              ) : (
                <strong style={{ color: '#A94F3A' }}>OTP expired — request a new one</strong>
              )}
            </span>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={loading || cooldownLeft > 0}
              onClick={() => handleRequestOtp()}
              style={{ color: cooldownLeft > 0 ? 'var(--text-muted)' : 'var(--sage)' }}
            >
              {cooldownLeft > 0 ? `Resend in ${cooldownLeft}s` : 'Resend OTP'}
            </button>
          </div>

          <button
            className="btn btn-primary"
            type="submit"
            disabled={loading || otp.length !== 6}
            style={{ width: '100%', padding: '10px 16px' }}
          >
            {loading ? 'Verifying OTP…' : 'Verify OTP'}
          </button>

          <button
            type="button"
            className="btn btn-ghost btn-sm"
            style={{ width: '100%', marginTop: 8 }}
            onClick={() => {
              setError('');
              setNotice('');
              setStep(1);
            }}
          >
            Change email address
          </button>
        </form>
      )}

      {step === 3 && (
        <form onSubmit={handleResetPassword} noValidate>
          <div className="field">
            <label htmlFor="newResetPw">New Password</label>
            <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
              <input
                id="newResetPw"
                className="input"
                type={showNewPw ? 'text' : 'password'}
                required
                minLength={8}
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="Min 8 chars, Aa1@"
                style={{ paddingRight: 38, width: '100%' }}
              />
              <button
                type="button"
                onClick={() => setShowNewPw((v) => !v)}
                aria-label={showNewPw ? 'Hide password' : 'Show password'}
                style={{ position: 'absolute', right: 8, background: 'none', border: 'none', padding: 4, cursor: 'pointer', color: 'var(--text-muted)', display: 'flex' }}
              >
                {showNewPw ? <IconEyeOff size={15} /> : <IconEye size={15} />}
              </button>
            </div>
          </div>

          <div className="field">
            <label htmlFor="confirmResetPw">Confirm New Password</label>
            <input
              id="confirmResetPw"
              className="input"
              type={showNewPw ? 'text' : 'password'}
              required
              minLength={8}
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Re-enter your new password"
            />
          </div>

          <p className="field-hint" style={{ marginTop: -4, marginBottom: 12 }}>
            Use uppercase, lowercase, a number, and a special character. All existing sessions will be signed out.
          </p>

          <button
            className="btn btn-primary"
            type="submit"
            disabled={loading}
            style={{ width: '100%', padding: '10px 16px' }}
          >
            {loading ? 'Updating password…' : 'Reset Password'}
          </button>
        </form>
      )}

      {step === 4 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div className="alert alert-success">
            <IconCheckCircle size={18} />
            <span>{notice}</span>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            style={{ width: '100%', padding: '10px 16px' }}
            onClick={onBack}
          >
            Return to Sign In
          </button>
        </div>
      )}

      {step !== 4 && (
        <div style={{ marginTop: 16, paddingTop: 14, borderTop: '1px solid var(--border-subtle)', textAlign: 'center' }}>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onBack}>
            Back to Sign In
          </button>
        </div>
      )}
    </div>
  );
}
