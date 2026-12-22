import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { IconAlert, IconMail } from './Icons';

export default function LocalEmailPreviewModal({ onClose }) {
  const [previews, setPreviews] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [copiedId, setCopiedId] = useState('');

  async function loadPreviews() {
    setLoading(true);
    setError('');
    try {
      const res = await api.getDevEmailPreviews();
      setPreviews(res.previews || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadPreviews();
  }, []);

  async function handleDelete(id) {
    try {
      await api.deleteDevEmailPreview(id);
      setPreviews((prev) => prev.filter((item) => item.id !== id));
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleClearAll() {
    try {
      await api.clearDevEmailPreviews();
      setPreviews([]);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCopyText(id, value) {
    if (!value) return;
    try {
      await navigator.clipboard.writeText(value);
      setCopiedId(id);
      setTimeout(() => setCopiedId(''), 1800);
    } catch {
      setError('Could not copy automatically. Select the text manually.');
    }
  }

  function handleOpenLink(rawUrl) {
    try {
      const parsed = new URL(rawUrl, window.location.origin);
      window.location.href = `${parsed.pathname}${parsed.search}`;
    } catch {
      window.location.href = rawUrl;
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Local Email Preview mailbox"
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(31, 42, 51, 0.45)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: 18,
        zIndex: 1000,
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="card"
        style={{
          width: '100%',
          maxWidth: 720,
          maxHeight: '86vh',
          display: 'flex',
          flexDirection: 'column',
          gap: 14,
          overflow: 'hidden',
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <IconMail size={18} />
            <h2 style={{ margin: 0, fontSize: 17 }}>Local Email Preview Mailbox</h2>
            <span className="badge badge-ochre">DEV / DEMO ONLY</span>
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <button type="button" className="btn btn-secondary btn-sm" onClick={loadPreviews}>
              Refresh
            </button>
            {previews.length > 0 && (
              <button type="button" className="btn btn-secondary btn-sm" onClick={handleClearAll}>
                Clear All
              </button>
            )}
            <button type="button" className="btn btn-primary btn-sm" onClick={onClose}>
              Close
            </button>
          </div>
        </div>

        <div
          style={{
            background: '#F4EDE3',
            border: '1px solid #DFCBB0',
            color: '#6C4A22',
            borderRadius: 6,
            padding: '8px 12px',
            fontSize: 12.5,
          }}
        >
          <strong>LOCAL EMAIL PREVIEW:</strong> SMTP is not configured, so these messages were captured
          locally in <code>backend/private_storage/local_mailbox/</code> and were{' '}
          <strong>not</strong> delivered over email. This viewer is disabled in production and
          restricted to localhost.
        </div>

        {error && (
          <div className="alert alert-error">
            <IconAlert size={16} />
            <span>{error}</span>
          </div>
        )}

        <div style={{ overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 12, paddingRight: 4 }}>
          {loading ? (
            <p className="muted" style={{ margin: '18px 0', textAlign: 'center' }}>
              Loading local email previews…
            </p>
          ) : previews.length === 0 ? (
            <p className="muted" style={{ margin: '18px 0', textAlign: 'center' }}>
              No captured emails yet. Register a hospital or request password recovery to generate one.
            </p>
          ) : (
            previews.map((item) => (
              <article
                key={item.id}
                style={{
                  border: '1px solid var(--border-subtle)',
                  borderRadius: 8,
                  padding: '12px 14px',
                  background: '#FFFFFF',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10, marginBottom: 6 }}>
                  <div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <strong style={{ fontSize: 14 }}>{item.subject}</strong>
                      <span className="badge badge-neutral">
                        {String(item.category || 'general').replaceAll('_', ' ')}
                      </span>
                      <span className="badge badge-ochre">Not Sent (Local Preview)</span>
                    </div>
                    <div className="muted" style={{ fontSize: 12, marginTop: 2 }}>
                      To: <strong>{item.to_email}</strong> · {new Date(item.created_at).toLocaleString()}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => handleDelete(item.id)}
                  >
                    Delete
                  </button>
                </div>

                <pre
                  style={{
                    margin: '8px 0',
                    padding: '10px 12px',
                    background: 'var(--bg-subtle, #F5F3EE)',
                    border: '1px solid var(--border-subtle)',
                    borderRadius: 6,
                    fontSize: 12,
                    whiteSpace: 'pre-wrap',
                    wordBreak: 'break-word',
                    fontFamily: 'inherit',
                  }}
                >
                  {item.body_text}
                </pre>

                {item.demo_otp && (
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 12,
                      padding: '10px 12px',
                      margin: '8px 0',
                      background: '#F7F0E1',
                      border: '1px solid #E2CFA8',
                      borderRadius: 6,
                    }}
                  >
                    <div>
                      <div style={{ fontSize: 11, fontWeight: 600, color: '#6C4A22', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                        LOCAL DEMO OTP (Dev / Demo Only)
                      </div>
                      <div style={{ fontSize: 22, fontWeight: 700, letterSpacing: '0.2em', color: '#292D2A', fontFamily: 'var(--font-mono)' }}>
                        {item.demo_otp}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => handleCopyText(`otp-${item.id}`, item.demo_otp)}
                    >
                      {copiedId === `otp-${item.id}` ? 'Copied!' : 'Copy OTP'}
                    </button>
                  </div>
                )}

                {item.action_url && (
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginTop: 8 }}>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => handleOpenLink(item.action_url)}
                    >
                      Open Link
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => handleCopyText(item.id, item.action_url)}
                    >
                      {copiedId === item.id ? 'Copied!' : 'Copy Link'}
                    </button>
                  </div>
                )}
              </article>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
