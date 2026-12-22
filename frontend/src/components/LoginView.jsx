import { useState } from 'react';
import { api } from '../api/client';
import ForgotPasswordView from './ForgotPasswordView';
import HospitalRegisterView from './HospitalRegisterView';
import {
  BrandLogo,
  IconAlert,
  IconEye,
  IconEyeOff,
  IconFileText,
  IconSend,
  IconShield,
} from './Icons';

const EMAIL_PATTERN = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/;

export default function LoginView({
  initialized,
  onAuthenticated,
  onOpenLegal,
  localEmailPreviewEnabled = false,
  onOpenEmailPreview,
  sessionNotice = '',
}) {
  const [mode, setMode] = useState(initialized ? 'login' : 'register');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');

    const normalizedEmail = email.trim().toLowerCase();
    if (!normalizedEmail || !EMAIL_PATTERN.test(normalizedEmail)) {
      setError('Please enter a valid work email address.');
      return;
    }
    if (!password || (mode === 'register' && password.length < 8)) {
      setError(
        mode === 'register'
          ? 'Password must be at least 8 characters long.'
          : 'Please enter your password.'
      );
      return;
    }

    setLoading(true);
    try {
      const data =
        mode === 'register'
          ? await api.register({ full_name: fullName.trim(), email: normalizedEmail, password })
          : await api.login({ email: normalizedEmail, password, remember_me: rememberMe });
      onAuthenticated(
        data.access_token,
        data.admin,
        data.status_notice || '',
        mode === 'register' ? true : rememberMe
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="auth-shell">
      <aside className="auth-aside" aria-label="Platform overview">
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 11 }}>
            <BrandLogo size={34} />
            <div>
              <div className="brand-wordmark" style={{ fontSize: 18 }}>Hospivexa</div>
              <div className="brand-tagline">Connecting Hospitals, Caring for Patients.</div>
            </div>
          </div>

          <h2 className="auth-aside-title">
            Clear, dependable patient communication for hospital teams.
          </h2>
          <p className="auth-aside-copy">
            Coordinate patient outreach, consent records, approved WhatsApp templates, and
            delivery reporting inside isolated, verified hospital workspaces.
          </p>

          <div className="auth-pillars">
            <div className="auth-pillar">
              <IconShield size={17} />
              <div>
                <strong>Self-Service Multi-Hospital Workspaces</strong>
                Register, verify your email, complete your hospital profile, and work inside strictly isolated hospital workspaces.
              </div>
            </div>
            <div className="auth-pillar">
              <IconFileText size={17} />
              <div>
                <strong>Official WhatsApp Business Cloud API</strong>
                Template-validated messaging with webhook signature enforcement and status tracking.
              </div>
            </div>
            <div className="auth-pillar">
              <IconSend size={17} />
              <div>
                <strong>Role-Based Hospital Access</strong>
                Dedicated permissions for Platform Admin, Hospital Admin, Campaign Manager, and Hospital Staff.
              </div>
            </div>
          </div>
        </div>

        <div
          className="auth-footnote"
          style={{
            display: 'flex',
            gap: '8px 14px',
            flexWrap: 'wrap',
            marginTop: 24,
            paddingTop: 14,
            borderTop: '1px solid var(--border-subtle)',
          }}
        >
          <button type="button" onClick={() => onOpenLegal('terms_of_service')} style={{ background: 'none', border: 'none', padding: 0, color: 'var(--text-muted)', textDecoration: 'underline', cursor: 'pointer', fontSize: 12 }}>
            Terms of Service
          </button>
          <button type="button" onClick={() => onOpenLegal('privacy_policy')} style={{ background: 'none', border: 'none', padding: 0, color: 'var(--text-muted)', textDecoration: 'underline', cursor: 'pointer', fontSize: 12 }}>
            Privacy Policy
          </button>
          <button type="button" onClick={() => onOpenLegal('hospital_responsibility_policy')} style={{ background: 'none', border: 'none', padding: 0, color: 'var(--text-muted)', textDecoration: 'underline', cursor: 'pointer', fontSize: 12 }}>
            Hospital Responsibility Policy
          </button>
          {localEmailPreviewEnabled && onOpenEmailPreview && (
            <button type="button" onClick={onOpenEmailPreview} style={{ background: 'none', border: 'none', padding: 0, color: 'var(--sage)', textDecoration: 'underline', cursor: 'pointer', fontSize: 12, fontWeight: 500 }}>
              Local Email Preview
            </button>
          )}
        </div>
      </aside>

      <main className="auth-main">
        <div
          className="auth-card"
          style={{ maxWidth: mode === 'hospital_register' ? 620 : 420, width: '100%' }}
        >
          {mode === 'forgot' ? (
            <ForgotPasswordView
              initialEmail={email}
              localEmailPreviewEnabled={localEmailPreviewEnabled}
              onOpenEmailPreview={onOpenEmailPreview}
              onBack={() => {
                setError('');
                setPassword('');
                setMode('login');
              }}
            />
          ) : mode === 'hospital_register' ? (
            <HospitalRegisterView
              localEmailPreviewEnabled={localEmailPreviewEnabled}
              onOpenEmailPreview={onOpenEmailPreview}
              onRegistered={(token, user, emailNotice) => onAuthenticated(token, user, emailNotice, false)}
              onBackToLogin={() => {
                setError('');
                setMode('login');
              }}
              onOpenLegal={onOpenLegal}
            />
          ) : (
            <>
              <div style={{ marginBottom: 20 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 9, marginBottom: 10 }}>
                  <BrandLogo size={26} />
                  <span style={{ fontWeight: 700, fontSize: 15, color: '#292D2A' }}>Hospivexa</span>
                </div>
                <h1>{mode === 'register' ? 'Initial Platform Admin Setup' : 'Sign in to Hospivexa'}</h1>
                <p className="muted" style={{ margin: 0 }}>
                  {mode === 'register'
                    ? 'No administrator exists yet. Create the primary Platform Admin account to initialize Hospivexa.'
                    : 'Connecting Hospitals, Caring for Patients.'}
                </p>
              </div>

              {sessionNotice && !error && (
                <div className="alert alert-info" style={{ marginBottom: 16 }}>
                  <IconShield size={16} />
                  <span>{sessionNotice}</span>
                </div>
              )}

              {error && (
                <div className="alert alert-error" role="alert" style={{ marginBottom: 16 }}>
                  <IconAlert size={16} />
                  <span>{error}</span>
                </div>
              )}

              <form onSubmit={handleSubmit} noValidate>
                {mode === 'register' && (
                  <div className="field">
                    <label htmlFor="fullName">Full Name</label>
                    <input
                      id="fullName"
                      className="input"
                      type="text"
                      required
                      autoComplete="name"
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      placeholder="Dr. Ananya Verma"
                    />
                  </div>
                )}

                <div className="field">
                  <label htmlFor="email">Work Email</label>
                  <input
                    id="email"
                    className="input"
                    type="email"
                    required
                    autoComplete="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="name@hospital.org"
                  />
                </div>

                <div className="field">
                  <label htmlFor="password">Password</label>
                  <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
                    <input
                      id="password"
                      className="input"
                      type={showPassword ? 'text' : 'password'}
                      required
                      minLength={mode === 'register' ? 8 : undefined}
                      autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder={mode === 'register' ? 'Minimum 8 characters' : 'Enter your password'}
                      style={{ paddingRight: 40, width: '100%' }}
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword((prev) => !prev)}
                      aria-label={showPassword ? 'Hide password' : 'Show password'}
                      title={showPassword ? 'Hide password' : 'Show password'}
                      style={{
                        position: 'absolute',
                        right: 8,
                        background: 'transparent',
                        border: 'none',
                        padding: 4,
                        cursor: 'pointer',
                        color: 'var(--text-muted)',
                        display: 'flex',
                        alignItems: 'center',
                      }}
                    >
                      {showPassword ? <IconEyeOff size={16} /> : <IconEye size={16} />}
                    </button>
                  </div>
                </div>

                {mode === 'login' && (
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      gap: 12,
                      marginTop: -2,
                      marginBottom: 14,
                    }}
                  >
                    <label
                      style={{
                        display: 'inline-flex',
                        alignItems: 'center',
                        gap: 7,
                        fontSize: 12.5,
                        color: 'var(--text-secondary)',
                        cursor: 'pointer',
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={rememberMe}
                        onChange={(e) => setRememberMe(e.target.checked)}
                      />
                      <span>Remember me</span>
                    </label>
                    <button
                      type="button"
                      style={{
                        padding: '2px 4px',
                        fontSize: 12.5,
                        color: 'var(--sage)',
                        background: 'transparent',
                        border: 'none',
                        cursor: 'pointer',
                        fontWeight: 500,
                        textDecoration: 'underline',
                        textUnderlineOffset: 3,
                      }}
                      onClick={() => {
                        setError('');
                        setMode('forgot');
                      }}
                    >
                      Forgot Password?
                    </button>
                  </div>
                )}

                <button
                  className="btn btn-primary"
                  type="submit"
                  disabled={loading}
                  style={{ width: '100%', marginTop: mode === 'login' ? 2 : 8, padding: '10px 16px' }}
                >
                  {loading
                    ? mode === 'register'
                      ? 'Creating account…'
                      : 'Signing in…'
                    : mode === 'register'
                    ? 'Create Platform Admin Account'
                    : 'Sign In'}
                </button>
              </form>

              {mode === 'login' && (
                <div style={{ marginTop: 16, paddingTop: 14, borderTop: '1px solid var(--border-subtle)', textAlign: 'center' }}>
                  <span className="muted" style={{ marginRight: 6 }}>New hospital?</span>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    style={{ color: 'var(--sage)', fontWeight: 600 }}
                    onClick={() => {
                      setError('');
                      setMode('hospital_register');
                    }}
                  >
                    Register a Hospital
                  </button>
                </div>
              )}

              {!initialized && (
                <div style={{ marginTop: 10, textAlign: 'center' }}>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => setMode(mode === 'register' ? 'login' : 'register')}
                  >
                    {mode === 'register'
                      ? 'Already initialized? Switch to Sign In'
                      : 'Back to Initial Setup'}
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      </main>
    </div>
  );
}
