import { useState } from 'react';
import { api } from '../api/client';
import { BrandLogo, IconAlert, IconFileText, IconSend, IconShield } from './Icons';

export default function LoginView({ initialized, onAuthenticated }) {
  const [mode, setMode] = useState(initialized ? 'login' : 'register');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const data =
        mode === 'register'
          ? await api.register({ full_name: fullName, email, password })
          : await api.login({ email, password });
      onAuthenticated(data.access_token, data.admin);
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
            <BrandLogo size={32} />
            <div>
              <div className="brand-wordmark" style={{ fontSize: 17 }}>Hospivexa</div>
              <div className="brand-tagline">Hospital Communication Platform</div>
            </div>
          </div>

          <h2 className="auth-aside-title">
            Clear, dependable patient communication for hospital teams.
          </h2>
          <p className="auth-aside-copy">
            Coordinate patient outreach, consent records, approved WhatsApp templates, and
            delivery reporting from one calm administrative workspace.
          </p>

          <div className="auth-pillars">
            <div className="auth-pillar">
              <IconShield size={17} />
              <div>
                <strong>Consent &amp; Opt-Out Integrity</strong>
                New contacts default to pending until verified opt-in, with immutable audit history.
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
                <strong>Controlled Hospital Administration</strong>
                Role-separated access across super admin, admin, and front-desk staff accounts.
              </div>
            </div>
          </div>
        </div>

        <div className="auth-footnote">
          Administrative communication system · Non-diagnostic · Authorized staff only
        </div>
      </aside>

      <main className="auth-main">
        <div className="auth-card">
          <div style={{ marginBottom: 20 }}>
            <h1>{mode === 'register' ? 'Initial Super Admin Setup' : 'Sign in to Hospivexa'}</h1>
            <p className="muted" style={{ margin: 0 }}>
              {mode === 'register'
                ? 'No administrator exists yet. Create the primary account to initialize this workspace.'
                : 'Enter your hospital administrator credentials to continue.'}
            </p>
          </div>

          {error && (
            <div className="alert alert-error" style={{ marginBottom: 16 }}>
              <IconAlert size={16} />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit}>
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
                placeholder="admin@hospital.org"
              />
            </div>

            <div className="field">
              <label htmlFor="password">Password</label>
              <input
                id="password"
                className="input"
                type="password"
                required
                minLength={8}
                autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Minimum 8 characters"
              />
            </div>

            <button
              className="btn btn-primary"
              type="submit"
              disabled={loading}
              style={{ width: '100%', marginTop: 8, padding: '10px 16px' }}
            >
              {loading
                ? 'Signing in…'
                : mode === 'register'
                ? 'Create Super Admin Account'
                : 'Sign In'}
            </button>
          </form>

          {!initialized && (
            <div style={{ marginTop: 16, paddingTop: 14, borderTop: '1px solid var(--border-subtle)', textAlign: 'center' }}>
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
        </div>
      </main>
    </div>
  );
}
