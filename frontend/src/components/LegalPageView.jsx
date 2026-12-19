import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { BrandLogo, IconAlert, IconShield } from './Icons';

export default function LegalPageView({ documentType, onBack, standalone = false }) {
  const [doc, setDoc] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    setDoc(null);
    setError('');
    api
      .getLegalDocument(documentType)
      .then((res) => setDoc(res.document))
      .catch((err) => setError(err.message));
  }, [documentType]);

  const content = (
    <div style={{ maxWidth: 820, margin: standalone ? '0 auto' : 0, width: '100%' }}>
      {standalone && (
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <BrandLogo size={28} />
            <span className="brand-wordmark">Hospivexa</span>
          </div>
          {onBack && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={onBack}>
              Back
            </button>
          )}
        </div>
      )}

      {error && (
        <div className="alert alert-error" style={{ marginBottom: 16 }}>
          <IconAlert size={16} />
          <span>{error}</span>
        </div>
      )}

      {!doc && !error && <div className="card muted">Loading legal document…</div>}

      {doc && (
        <article className="card" style={{ padding: '28px 32px' }}>
          <div className="card-header" style={{ marginBottom: 14 }}>
            <div>
              <h2 style={{ margin: 0, fontSize: 22, letterSpacing: '-0.02em' }}>{doc.title}</h2>
              <p className="card-desc">Version {doc.version}</p>
            </div>
            {doc.is_draft && <span className="badge badge-ochre">Draft — Pending Legal Review</span>}
          </div>

          {doc.is_draft && (
            <div className="alert alert-warning" style={{ marginBottom: 18 }}>
              <IconShield size={16} />
              <span>
                <strong>Legal Notice:</strong> This is a draft policy document prepared for product
                development. It must be reviewed and approved by a qualified Indian legal
                professional before production launch.
              </span>
            </div>
          )}

          <div
            style={{
              whiteSpace: 'pre-wrap',
              fontSize: 13.5,
              lineHeight: 1.72,
              color: 'var(--text-secondary)',
            }}
          >
            {doc.content}
          </div>
        </article>
      )}
    </div>
  );

  if (standalone) {
    return (
      <div style={{ minHeight: '100vh', background: 'var(--bg-page)', padding: '32px 20px 60px' }}>
        {content}
      </div>
    );
  }
  return content;
}
