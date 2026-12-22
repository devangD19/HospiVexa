import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { IconAlert, IconShield } from './Icons';

const CATEGORIES = ['auth', 'hospital', 'patient', 'template', 'campaign', 'whatsapp', 'platform', 'legal', 'other'];

export default function PlatformAuditLogsView() {
  const [logs, setLogs] = useState([]);
  const [pagination, setPagination] = useState({ page: 1, limit: 25, total: 0, total_pages: 1 });
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  async function loadLogs(page = 1) {
    setLoading(true);
    setError('');
    try {
      const res = await api.getPlatformAuditLogs({
        page,
        limit: 25,
        search,
        category,
        date_from: dateFrom,
        date_to: dateTo,
      });
      setLogs(res.logs || []);
      setPagination(res.pagination || { page: 1, limit: 25, total: 0, total_pages: 1 });
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadLogs(1);
  }, [category]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Platform Audit Logs</h2>
          <p>Security-relevant actions across hospitals and platform governance with sensitive values redacted.</p>
        </div>
      </div>

      <div className="alert alert-info">
        <IconShield size={16} />
        <span>Passwords, OTPs, access tokens, App Secrets, and webhook verify tokens are always redacted before display.</span>
      </div>

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}

      <section className="card card-flush">
        <div className="card-header">
          <form
            className="toolbar"
            style={{ width: '100%', flexWrap: 'wrap' }}
            onSubmit={(e) => {
              e.preventDefault();
              loadLogs(1);
            }}
          >
            <input
              className="input"
              style={{ maxWidth: 230 }}
              placeholder="Search action, actor, hospital…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <select className="select" style={{ maxWidth: 160 }} value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">All Categories</option>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
            <input className="input" type="date" style={{ maxWidth: 145 }} value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
            <input className="input" type="date" style={{ maxWidth: 145 }} value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
            <button type="submit" className="btn btn-secondary btn-sm">Filter</button>
          </form>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Timestamp</th>
                <th>Category</th>
                <th>Action</th>
                <th>Actor</th>
                <th>Hospital</th>
                <th>Safe Metadata</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={6} className="table-empty">Loading audit logs…</td></tr>
              ) : logs.length === 0 ? (
                <tr><td colSpan={6} className="table-empty">No audit events match your filters.</td></tr>
              ) : (
                logs.map((row) => (
                  <tr key={row.id}>
                    <td style={{ fontSize: 12, whiteSpace: 'nowrap' }}>
                      {row.created_at ? new Date(row.created_at).toLocaleString() : '—'}
                    </td>
                    <td><span className="badge badge-neutral">{row.category}</span></td>
                    <td><code style={{ fontSize: 11.5 }}>{row.action}</code></td>
                    <td>
                      <div className="cell-primary" style={{ fontSize: 12.5 }}>{row.actor_name}</div>
                      <div className="cell-secondary" style={{ fontSize: 11 }}>{row.actor_role}</div>
                    </td>
                    <td style={{ fontSize: 12.5 }}>{row.hospital_name || 'Platform'}</td>
                    <td style={{ fontSize: 11.5, maxWidth: 280, wordBreak: 'break-word' }} className="muted">
                      {row.details ? JSON.stringify(row.details) : '—'}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '12px 16px', fontSize: 12.5 }}>
          <span className="muted">
            Page {pagination.page} of {pagination.total_pages} ({pagination.total} events)
          </span>
          <div className="row-actions">
            <button type="button" className="btn btn-secondary btn-sm" disabled={pagination.page <= 1} onClick={() => loadLogs(pagination.page - 1)}>
              Previous
            </button>
            <button type="button" className="btn btn-secondary btn-sm" disabled={pagination.page >= pagination.total_pages} onClick={() => loadLogs(pagination.page + 1)}>
              Next
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
