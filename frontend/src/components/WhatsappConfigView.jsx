import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { IconAlert, IconCheckCircle, IconShield } from './Icons';

export default function WhatsappConfigView({ admin }) {
  const [config, setConfig] = useState(null);
  const [form, setForm] = useState({
    api_version: 'v21.0',
    waba_id: '',
    phone_number_id: '',
    access_token: '',
    app_secret: '',
    webhook_verify_token: '',
    is_active: true,
  });
  const [saving, setSaving] = useState(false);
  const [validating, setValidating] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const isHospitalAdmin = admin?.role === 'admin';

  async function loadConfig() {
    setError('');
    try {
      const res = isHospitalAdmin ? await api.getWhatsappConfig() : { config: await api.getWhatsappStatus() };
      const c = res.config;
      setConfig(c);
      setForm((prev) => ({
        ...prev,
        api_version: c.api_version || 'v21.0',
        waba_id: c.waba_id || '',
        phone_number_id: c.phone_number_id || '',
        is_active: c.is_active !== false,
        access_token: '',
        app_secret: '',
        webhook_verify_token: '',
      }));
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadConfig();
  }, [isHospitalAdmin]);

  async function handleSave(e) {
    e.preventDefault();
    setError('');
    setNotice('');
    setSaving(true);
    try {
      const res = await api.saveWhatsappConfig(form);
      setConfig(res.config);
      setForm((prev) => ({ ...prev, access_token: '', app_secret: '', webhook_verify_token: '' }));
      setNotice('Encrypted WhatsApp credentials saved. Secret fields have been cleared from the form.');
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function handleValidate() {
    setError('');
    setNotice('');
    setValidating(true);
    try {
      const res = await api.validateWhatsappConfig();
      setConfig(res.config);
      if (res.valid) {
        setNotice(res.message);
      } else {
        setError(res.message);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setValidating(false);
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>WhatsApp Business Setup</h2>
          <p>Configure your hospital’s own encrypted Meta WhatsApp Business Cloud API credentials.</p>
        </div>
        {config && (
          <span className={`badge ${config.configured ? 'badge-sage' : 'badge-ochre'}`}>
            {config.configured ? 'Configured' : 'Not Configured'}
          </span>
        )}
      </div>

      <div className="alert alert-info">
        <IconShield size={16} />
        <span>
          Access tokens, app secrets, and webhook verify tokens are <strong>encrypted at rest</strong>{' '}
          (Fernet AES + HMAC) and are <strong>never returned</strong> by the API. Leave secret
          inputs blank when updating other fields to keep existing saved values.
        </span>
      </div>

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}
      {notice && <div className="alert alert-success"><IconCheckCircle size={16} /><span>{notice}</span></div>}

      {config && (
        <section className="card">
          <div className="card-header" style={{ marginBottom: 12 }}>
            <div>
              <h3 className="card-title">Connection Status</h3>
              <p className="card-desc">
                Webhook URL for Meta App: <code>{config.webhook_url_path}</code> (or unified <code>/api/webhooks/whatsapp</code>)
              </p>
            </div>
            {isHospitalAdmin && config.source === 'hospital' && (
              <button type="button" className="btn btn-secondary btn-sm" disabled={validating} onClick={handleValidate}>
                {validating ? 'Validating…' : 'Validate Connection (Read-Only)'}
              </button>
            )}
          </div>
          <div className="form-grid" style={{ fontSize: 13 }}>
            <div className="card-subtle">Access Token: <strong>{config.has_access_token ? 'Saved (encrypted)' : 'Missing'}</strong></div>
            <div className="card-subtle">App Secret: <strong>{config.has_app_secret ? 'Saved (encrypted)' : 'Missing (fail-closed)'}</strong></div>
            <div className="card-subtle">Verify Token: <strong>{config.has_webhook_verify_token ? 'Saved (encrypted)' : 'Missing'}</strong></div>
            <div className="card-subtle">Last Check: <strong>{config.last_validation_status || 'Never validated'}</strong></div>
          </div>
          {config.last_validation_message && (
            <p className="muted" style={{ marginBottom: 0, marginTop: 10 }}>{config.last_validation_message}</p>
          )}
        </section>
      )}

      {isHospitalAdmin && (
        <section className="card">
          <div className="card-header">
            <h3 className="card-title">Update Hospital Cloud API Credentials</h3>
          </div>
          <form onSubmit={handleSave}>
            <div className="form-grid">
              <div className="field">
                <label>Graph API Version</label>
                <input className="input" value={form.api_version} onChange={(e) => setForm({ ...form, api_version: e.target.value })} placeholder="v21.0" />
              </div>
              <div className="field">
                <label>WhatsApp Business Account ID (WABA ID)</label>
                <input className="input" value={form.waba_id} onChange={(e) => setForm({ ...form, waba_id: e.target.value })} />
              </div>
              <div className="field">
                <label>Phone Number ID (Unique per hospital)</label>
                <input className="input" value={form.phone_number_id} onChange={(e) => setForm({ ...form, phone_number_id: e.target.value })} />
              </div>
              <div className="field">
                <label>System User Access Token (Write-only)</label>
                <input className="input" type="password" value={form.access_token} onChange={(e) => setForm({ ...form, access_token: e.target.value })} placeholder={config?.has_access_token ? '•••••••• (unchanged if blank)' : 'Paste permanent token'} />
              </div>
              <div className="field">
                <label>Meta App Secret (Write-only, HMAC verification)</label>
                <input className="input" type="password" value={form.app_secret} onChange={(e) => setForm({ ...form, app_secret: e.target.value })} placeholder={config?.has_app_secret ? '•••••••• (unchanged if blank)' : 'Paste Meta App Secret'} />
              </div>
              <div className="field">
                <label>Webhook Verify Token (Write-only)</label>
                <input className="input" type="password" value={form.webhook_verify_token} onChange={(e) => setForm({ ...form, webhook_verify_token: e.target.value })} placeholder={config?.has_webhook_verify_token ? '•••••••• (unchanged if blank)' : 'Choose shared verify token'} />
              </div>
            </div>
            <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, marginBottom: 14 }}>
              <input type="checkbox" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} />
              Enable WhatsApp Cloud API integration for this hospital
            </label>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? 'Encrypting & Saving…' : 'Save Encrypted Configuration'}
            </button>
          </form>
        </section>
      )}
    </div>
  );
}
