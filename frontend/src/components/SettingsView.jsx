import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { IconAlert, IconCheckCircle } from './Icons';

export default function SettingsView({ admin }) {
  const [waStatus, setWaStatus] = useState(null);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    api.getWhatsappStatus().then(setWaStatus).catch((err) => setError(err.message));
  }, []);

  async function handlePasswordChange(e) {
    e.preventDefault();
    setError('');
    setNotice('');
    try {
      const res = await api.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setNotice(res.message);
      setCurrentPassword('');
      setNewPassword('');
    } catch (err) {
      setError(err.message);
    }
  }

  const envRows = waStatus
    ? [
        ['WHATSAPP_PHONE_NUMBER_ID', waStatus.has_phone_number_id, 'Sender phone number ID from Meta Developer App'],
        ['WHATSAPP_BUSINESS_ACCOUNT_ID', waStatus.has_business_account_id, 'Required to sync approved templates from Meta'],
        ['WHATSAPP_ACCESS_TOKEN', waStatus.has_access_token, 'System user permanent token for Cloud API'],
        ['WHATSAPP_WEBHOOK_VERIFY_TOKEN', waStatus.has_webhook_verify_token, 'Shared token for GET /api/webhooks/whatsapp verification'],
        ['WHATSAPP_APP_SECRET', waStatus.has_app_secret, 'Required for fail-closed HMAC-SHA256 webhook verification'],
      ]
    : [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Settings</h2>
          <p>Review WhatsApp Cloud API readiness and manage your administrator credentials.</p>
        </div>
      </div>

      {error && (
        <div className="alert alert-error">
          <IconAlert size={16} />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="alert alert-success">
          <IconCheckCircle size={16} />
          <span>{notice}</span>
        </div>
      )}

      <section className="card card-flush">
        <div className="card-header">
          <div>
            <h3 className="card-title">Meta WhatsApp Cloud API Readiness</h3>
            <p className="card-desc">
              Credentials stay strictly in <code>backend/.env</code> and are never exposed to the browser.
            </p>
          </div>
          {waStatus && (
            <span className={`badge ${waStatus.configured ? 'badge-sage' : 'badge-ochre'}`}>
              {waStatus.configured ? 'Configured' : 'Pending Setup'}
            </span>
          )}
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Environment Variable</th>
                <th>Status</th>
                <th>Purpose</th>
              </tr>
            </thead>
            <tbody>
              {!waStatus ? (
                <tr>
                  <td colSpan={3} className="table-empty">Loading integration status…</td>
                </tr>
              ) : (
                envRows.map(([name, isSet, purpose]) => (
                  <tr key={name}>
                    <td><code>{name}</code></td>
                    <td>
                      <span className={`badge ${isSet ? 'badge-sage' : 'badge-neutral'}`}>
                        {isSet ? 'Configured' : 'Missing'}
                      </span>
                    </td>
                    <td className="muted">{purpose}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <div className="card-header" style={{ marginBottom: 14 }}>
          <div>
            <h3 className="card-title">Administrator Account</h3>
            <p className="card-desc">
              Signed in as <strong>{admin.full_name}</strong> ({admin.email}) · Role:{' '}
              <code>{admin.role}</code>
            </p>
          </div>
        </div>

        <form onSubmit={handlePasswordChange} style={{ maxWidth: 400 }}>
          <div className="field">
            <label htmlFor="currentPassword">Current Password</label>
            <input
              id="currentPassword"
              className="input"
              type="password"
              required
              autoComplete="current-password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="newPassword">New Password</label>
            <input
              id="newPassword"
              className="input"
              type="password"
              required
              minLength={8}
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
            />
            <span className="field-hint">Use at least 8 characters.</span>
          </div>
          <button type="submit" className="btn btn-primary">
            Update Password
          </button>
        </form>
      </section>
    </div>
  );
}
