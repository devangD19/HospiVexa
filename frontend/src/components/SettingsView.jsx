import { useEffect, useState } from 'react';
import { api } from '../api/client';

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

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}

      <div className="card">
        <div className="card-header">
          <h3 className="card-title">Meta WhatsApp Cloud API Integration Status</h3>
        </div>
        {waStatus ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div>
              Overall Readiness:{' '}
              <span className={`badge ${waStatus.configured ? 'badge-success' : 'badge-warning'}`}>
                {waStatus.configured ? 'Configured' : 'Needs Credentials in backend/.env'}
              </span>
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
                  <tr>
                    <td><code>WHATSAPP_PHONE_NUMBER_ID</code></td>
                    <td>{waStatus.has_phone_number_id ? 'Set' : 'Missing'}</td>
                    <td>Sender phone number ID from Meta Developer App</td>
                  </tr>
                  <tr>
                    <td><code>WHATSAPP_BUSINESS_ACCOUNT_ID</code></td>
                    <td>{waStatus.has_business_account_id ? 'Set' : 'Missing'}</td>
                    <td>Required to sync approved templates from Meta</td>
                  </tr>
                  <tr>
                    <td><code>WHATSAPP_ACCESS_TOKEN</code></td>
                    <td>{waStatus.has_access_token ? 'Set' : 'Missing'}</td>
                    <td>System user permanent token for Cloud API</td>
                  </tr>
                  <tr>
                    <td><code>WHATSAPP_WEBHOOK_VERIFY_TOKEN</code></td>
                    <td>{waStatus.has_webhook_verify_token ? 'Set' : 'Missing'}</td>
                    <td>Shared token for GET /api/webhooks/whatsapp verification</td>
                  </tr>
                  <tr>
                    <td><code>WHATSAPP_APP_SECRET</code></td>
                    <td>{waStatus.has_app_secret ? 'Set' : 'Optional'}</td>
                    <td>HMAC-SHA256 webhook signature validation</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        ) : (
          <div className="muted">Loading WhatsApp integration status...</div>
        )}
      </div>

      <div className="card">
        <div className="card-header">
          <h3 className="card-title">Admin Account &amp; Password</h3>
        </div>
        <p className="muted" style={{ marginTop: 0 }}>
          Signed in as <strong>{admin.full_name}</strong> ({admin.email}) · Role: <code>{admin.role}</code>
        </p>
        <form onSubmit={handlePasswordChange} style={{ maxWidth: 420 }}>
          <div className="field">
            <label>Current Password</label>
            <input
              className="input"
              type="password"
              required
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
          </div>
          <div className="field">
            <label>New Password (min 8 chars)</label>
            <input
              className="input"
              type="password"
              required
              minLength={8}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
            />
          </div>
          <button type="submit" className="btn btn-primary">
            Update Password
          </button>
        </form>
      </div>
    </div>
  );
}
