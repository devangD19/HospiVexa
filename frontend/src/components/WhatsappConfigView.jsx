import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { IconAlert, IconCheckCircle, IconShield } from './Icons';

const STATUS_BADGE = {
  not_configured: { cls: 'badge badge-neutral', label: 'Not Configured' },
  verification_required: { cls: 'badge badge-ochre', label: 'Verification Required' },
  connected: { cls: 'badge badge-sage', label: 'Connected' },
  connection_failed: { cls: 'badge badge-terracotta', label: 'Connection Failed' },
  token_invalid: { cls: 'badge badge-terracotta', label: 'Token Expired / Invalid' },
};

function formatDateTime(value) {
  if (!value) return 'Never';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString();
}

export default function WhatsappConfigView({ admin, onStatusChange }) {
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
  const [testForm, setTestForm] = useState({
    to_phone: '',
    template_name: 'hello_world',
    language_code: 'en_US',
  });
  const [saving, setSaving] = useState(false);
  const [validating, setValidating] = useState(false);
  const [testing, setTesting] = useState(false);
  const [confirmDisconnect, setConfirmDisconnect] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [testResult, setTestResult] = useState(null);

  const isHospitalAdmin = admin?.role === 'admin';

  function applyConfig(nextConfig) {
    setConfig(nextConfig);
    if (onStatusChange) {
      onStatusChange(nextConfig);
    }
  }

  async function loadConfig() {
    setError('');
    try {
      const res = isHospitalAdmin ? await api.getWhatsappConfig() : { config: await api.getWhatsappStatus() };
      const c = res.config;
      applyConfig(c);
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
    setTestResult(null);
    setSaving(true);
    try {
      const res = await api.saveWhatsappConfig(form);
      applyConfig(res.config);
      setForm((prev) => ({ ...prev, access_token: '', app_secret: '', webhook_verify_token: '' }));
      setNotice(
        res.message ||
          'Encrypted WhatsApp credentials saved. Secret fields were cleared. Run Verify Connection to confirm Meta access.'
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function handleValidate() {
    setError('');
    setNotice('');
    setTestResult(null);
    setValidating(true);
    try {
      const res = await api.validateWhatsappConfig();
      if (res.config) applyConfig(res.config);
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

  async function handleTestMessage(e) {
    e.preventDefault();
    setError('');
    setNotice('');
    setTestResult(null);
    setTesting(true);
    try {
      const res = await api.sendWhatsappTestMessage(testForm);
      setTestResult(res);
      if (res.sent_via_meta) {
        setNotice(res.message);
        loadConfig();
      } else if (res.simulated) {
        setNotice(res.message);
      } else {
        setError(res.message);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setTesting(false);
    }
  }

  async function handleDisconnect() {
    setError('');
    setNotice('');
    setTestResult(null);
    setDisconnecting(true);
    try {
      const res = await api.deleteWhatsappConfig();
      applyConfig(res.config);
      setForm({
        api_version: res.config?.api_version || 'v21.0',
        waba_id: '',
        phone_number_id: '',
        access_token: '',
        app_secret: '',
        webhook_verify_token: '',
        is_active: true,
      });
      setConfirmDisconnect(false);
      setNotice('WhatsApp Business integration disconnected and stored credentials removed.');
    } catch (err) {
      setError(err.message);
    } finally {
      setDisconnecting(false);
    }
  }

  const badgeMeta =
    STATUS_BADGE[config?.connection_status] || STATUS_BADGE.not_configured;

  const webhookCallbackUrl = config?.webhook_url_path
    ? `${window.location.origin}${config.webhook_url_path}`
    : '';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>WhatsApp Business Setup</h2>
          <p>
            Configure, verify, and monitor your hospital’s own official Meta WhatsApp Business Cloud API integration.
          </p>
        </div>
        {config && <span className={badgeMeta.cls}>{badgeMeta.label}</span>}
      </div>

      {config?.simulated_mode && (
        <div className="alert" style={{ background: '#F4EDE3', borderColor: '#DFCBB0', color: '#6C4A22' }}>
          <IconAlert size={16} />
          <span>
            <strong>DEMO MODE Active:</strong> Real Meta Graph API verification and live test message delivery are disabled.
            No connection is marked as Connected and no WhatsApp message is actually sent in demo mode. Local templates,
            patient lists, and other Hospivexa features remain fully usable.
          </span>
        </div>
      )}

      <div className="alert alert-info">
        <IconShield size={16} />
        <span>
          Access tokens, App Secrets, and Webhook Verify Tokens are <strong>encrypted at rest</strong>{' '}
          (Fernet AES + HMAC) and are <strong>never returned</strong> by the API or stored in browser storage.
          Leave secret fields blank when updating IDs to keep saved secrets unchanged.
        </span>
      </div>

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}
      {notice && <div className="alert alert-success"><IconCheckCircle size={16} /><span>{notice}</span></div>}

      {config && (
        <section className="card">
          <div className="card-header" style={{ marginBottom: 14, alignItems: 'flex-start' }}>
            <div>
              <h3 className="card-title">Connection Health</h3>
              <p className="card-desc">
                Saving credentials does not mark the integration Connected — click <strong>Verify Connection</strong> to confirm live Meta API access.
              </p>
            </div>
            {isHospitalAdmin && config.source === 'hospital' && (
              <div className="row-actions" style={{ flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={validating}
                  onClick={handleValidate}
                >
                  {validating ? 'Verifying…' : 'Verify Connection'}
                </button>
                {!confirmDisconnect ? (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => setConfirmDisconnect(true)}
                  >
                    Disconnect
                  </button>
                ) : (
                  <div className="row-actions">
                    <button
                      type="button"
                      className="btn btn-danger-solid btn-sm"
                      disabled={disconnecting}
                      onClick={handleDisconnect}
                    >
                      {disconnecting ? 'Removing…' : 'Confirm Disconnect'}
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setConfirmDisconnect(false)}
                    >
                      Cancel
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="form-grid" style={{ fontSize: 13 }}>
            <div className="card-subtle">
              <div className="muted" style={{ fontSize: 11.5, marginBottom: 2 }}>Connection Status</div>
              <strong>{badgeMeta.label}</strong>
            </div>
            <div className="card-subtle">
              <div className="muted" style={{ fontSize: 11.5, marginBottom: 2 }}>Business Account ID (WABA)</div>
              <strong>{config.waba_id || 'Not set'}</strong>
            </div>
            <div className="card-subtle">
              <div className="muted" style={{ fontSize: 11.5, marginBottom: 2 }}>Phone Number ID</div>
              <strong>{config.phone_number_id || 'Not set'}</strong>
            </div>
            <div className="card-subtle">
              <div className="muted" style={{ fontSize: 11.5, marginBottom: 2 }}>Verified Business Phone</div>
              <strong>
                {config.verified_name || config.display_phone_number
                  ? [config.verified_name, config.display_phone_number].filter(Boolean).join(' · ')
                  : 'Not yet verified'}
              </strong>
            </div>
            <div className="card-subtle">
              <div className="muted" style={{ fontSize: 11.5, marginBottom: 2 }}>Last Verification Attempt</div>
              <strong>{formatDateTime(config.last_validated_at)}</strong>
            </div>
            <div className="card-subtle">
              <div className="muted" style={{ fontSize: 11.5, marginBottom: 2 }}>Last Successful Check</div>
              <strong>{formatDateTime(config.last_success_at)}</strong>
            </div>
            <div className="card-subtle">
              <div className="muted" style={{ fontSize: 11.5, marginBottom: 2 }}>Webhook Setup</div>
              <strong>
                {config.webhook_configured
                  ? 'Configured (HMAC + Verify Token)'
                  : 'Incomplete (fail-closed)'}
              </strong>
            </div>
            <div className="card-subtle">
              <div className="muted" style={{ fontSize: 11.5, marginBottom: 2 }}>Last Webhook Activity</div>
              <strong>{formatDateTime(config.last_webhook_at)}</strong>
            </div>
          </div>

          <div className="form-grid" style={{ fontSize: 12.5, marginTop: 10 }}>
            <div className="card-subtle">
              Access Token: <strong>{config.has_access_token ? 'Saved (masked & encrypted)' : 'Missing'}</strong>
            </div>
            <div className="card-subtle">
              App Secret: <strong>{config.has_app_secret ? 'Saved (masked & encrypted)' : 'Missing (fail-closed)'}</strong>
            </div>
            <div className="card-subtle">
              Webhook Verify Token: <strong>{config.has_webhook_verify_token ? 'Saved (masked & encrypted)' : 'Missing'}</strong>
            </div>
            <div className="card-subtle">
              Graph API Version: <strong>{config.api_version || 'v21.0'}</strong>
            </div>
          </div>

          {config.last_validation_message && (
            <p className="muted" style={{ marginBottom: 0, marginTop: 12, fontSize: 13 }}>
              <strong>Last verification note:</strong> {config.last_validation_message}
            </p>
          )}
        </section>
      )}

      {isHospitalAdmin && (
        <section className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">Cloud API Credentials</h3>
              <p className="card-desc">Updating core IDs or the access token resets status to Verification Required until re-verified.</p>
            </div>
          </div>
          <form onSubmit={handleSave}>
            <div className="form-grid">
              <div className="field">
                <label>Graph API Version</label>
                <input
                  className="input"
                  value={form.api_version}
                  onChange={(e) => setForm({ ...form, api_version: e.target.value })}
                  placeholder="v21.0"
                />
              </div>
              <div className="field">
                <label>WhatsApp Business Account ID (WABA ID)</label>
                <input
                  className="input"
                  value={form.waba_id}
                  onChange={(e) => setForm({ ...form, waba_id: e.target.value })}
                  placeholder="e.g., 102938475610293"
                />
              </div>
              <div className="field">
                <label>Phone Number ID (Unique per hospital)</label>
                <input
                  className="input"
                  value={form.phone_number_id}
                  onChange={(e) => setForm({ ...form, phone_number_id: e.target.value })}
                  placeholder="e.g., 109876543210987"
                />
              </div>
              <div className="field">
                <label>System User Access Token (Write-only)</label>
                <input
                  className="input"
                  type="password"
                  autoComplete="new-password"
                  value={form.access_token}
                  onChange={(e) => setForm({ ...form, access_token: e.target.value })}
                  placeholder={config?.has_access_token ? '•••••••• (unchanged if blank)' : 'Paste permanent token'}
                />
              </div>
              <div className="field">
                <label>Meta App Secret (Write-only, HMAC signature verification)</label>
                <input
                  className="input"
                  type="password"
                  autoComplete="new-password"
                  value={form.app_secret}
                  onChange={(e) => setForm({ ...form, app_secret: e.target.value })}
                  placeholder={config?.has_app_secret ? '•••••••• (unchanged if blank)' : 'Paste Meta App Secret'}
                />
              </div>
              <div className="field">
                <label>Webhook Verify Token (Write-only)</label>
                <input
                  className="input"
                  type="password"
                  autoComplete="new-password"
                  value={form.webhook_verify_token}
                  onChange={(e) => setForm({ ...form, webhook_verify_token: e.target.value })}
                  placeholder={config?.has_webhook_verify_token ? '•••••••• (unchanged if blank)' : 'Choose shared verify token'}
                />
              </div>
            </div>
            <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, marginBottom: 14 }}>
              <input
                type="checkbox"
                checked={form.is_active}
                onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
              />
              Enable WhatsApp Cloud API integration for this hospital
            </label>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? 'Encrypting & Saving…' : 'Save Configuration'}
            </button>
          </form>
        </section>
      )}

      {isHospitalAdmin && (
        <div className="grid-2">
          <section className="card">
            <div className="card-header">
              <div>
                <h3 className="card-title">Send Test Message</h3>
                <p className="card-desc">
                  Requires a <strong>Connected</strong> status (verified against Meta). Sends a single template message to an authorized test number.
                </p>
              </div>
            </div>
            <form onSubmit={handleTestMessage} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div className="field">
                <label>Recipient Phone (E.164 or 10-digit Indian mobile)</label>
                <input
                  className="input"
                  value={testForm.to_phone}
                  onChange={(e) => setTestForm({ ...testForm, to_phone: e.target.value })}
                  placeholder="+919876543210"
                  required
                />
              </div>
              <div className="form-grid">
                <div className="field">
                  <label>Approved Template Name</label>
                  <input
                    className="input"
                    value={testForm.template_name}
                    onChange={(e) => setTestForm({ ...testForm, template_name: e.target.value })}
                    placeholder="hello_world"
                  />
                </div>
                <div className="field">
                  <label>Language Code</label>
                  <input
                    className="input"
                    value={testForm.language_code}
                    onChange={(e) => setTestForm({ ...testForm, language_code: e.target.value })}
                    placeholder="en_US"
                  />
                </div>
              </div>
              <div>
                <button
                  type="submit"
                  className="btn btn-secondary"
                  disabled={testing || (!config?.simulated_mode && config?.connection_status !== 'connected')}
                >
                  {testing ? 'Sending Test…' : 'Send Test Message'}
                </button>
              </div>
              {testResult && (
                <div className="card-subtle" style={{ fontSize: 12.5 }}>
                  <div>
                    Result:{' '}
                    <strong>
                      {testResult.simulated
                        ? 'Simulated (not sent via Meta)'
                        : testResult.sent_via_meta
                        ? `Accepted by Meta (ID: ${testResult.message_id || 'pending'})`
                        : 'Rejected by Meta'}
                    </strong>
                  </div>
                  <div className="muted" style={{ marginTop: 4 }}>{testResult.message}</div>
                </div>
              )}
            </form>
          </section>

          <section className="card">
            <div className="card-header">
              <h3 className="card-title">Meta Webhook Setup Instructions</h3>
            </div>
            <ol style={{ margin: 0, paddingLeft: 18, fontSize: 13, lineHeight: 1.65, color: 'var(--text-secondary)' }}>
              <li>Open your Meta Developer App → <strong>WhatsApp → Configuration</strong>.</li>
              <li>
                Set the <strong>Callback URL</strong> to:
                <div style={{ marginTop: 4 }}>
                  <code style={{ wordBreak: 'break-all' }}>{webhookCallbackUrl || '/api/webhooks/whatsapp/<hospital_id>'}</code>
                </div>
                <span className="muted" style={{ fontSize: 12 }}>
                  (Unified endpoint <code>/api/webhooks/whatsapp</code> is also supported and routes strictly by verified <code>phone_number_id</code>.)
                </span>
              </li>
              <li>Enter the exact <strong>Webhook Verify Token</strong> saved above and click <em>Verify and Save</em>.</li>
              <li>Save your <strong>Meta App Secret</strong> so Hospivexa can validate <code>X-Hub-Signature-256</code> on every POST webhook (fail-closed).</li>
              <li>Subscribe to the <code>messages</code> webhook field for delivery/read statuses and <code>STOP</code>/<code>START</code> patient opt-out handling.</li>
            </ol>
          </section>
        </div>
      )}
    </div>
  );
}
