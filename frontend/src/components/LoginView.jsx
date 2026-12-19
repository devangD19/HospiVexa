import { useState } from 'react';
import { api } from '../api/client';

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
    <div className="auth-page">
      <div className="auth-card">
        <div className="auth-brand">
          <div className="brand-mark">H+</div>
          <div>
            <div style={{ fontWeight: 700, fontSize: 18 }}>Hospital WhatsApp Portal</div>
            <div className="muted">Patient Communication &amp; Campaign Manager</div>
          </div>
        </div>

        <h2 style={{ margin: '8px 0 4px', fontSize: 20 }}>
          {mode === 'register' ? 'Initial Super Admin Setup' : 'Admin Sign In'}
        </h2>
        <p className="muted" style={{ marginTop: 0, marginBottom: 18 }}>
          {mode === 'register'
            ? 'No admin account exists yet. Create the first Super Admin account to initialize the platform.'
            : 'Sign in with your hospital administrator credentials.'}
        </p>

        {error && (
          <div className="alert alert-error" style={{ marginBottom: 14 }}>
            {error}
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
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Dr. Ananya Verma"
              />
            </div>
          )}

          <div className="field">
            <label htmlFor="email">Email Address</label>
            <input
              id="email"
              className="input"
              type="email"
              required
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
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 8 characters"
            />
          </div>

          <button className="btn btn-primary" type="submit" disabled={loading} style={{ width: '100%', marginTop: 6 }}>
            {loading
              ? 'Please wait...'
              : mode === 'register'
              ? 'Create Super Admin & Enter'
              : 'Sign In'}
          </button>
        </form>

        {!initialized && (
          <div style={{ marginTop: 14, textAlign: 'center' }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setMode(mode === 'register' ? 'login' : 'register')}
            >
              {mode === 'register' ? 'Already initialized? Switch to Sign In' : 'Back to Initial Setup'}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
