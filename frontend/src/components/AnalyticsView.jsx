import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { IconAlert, IconChart, IconCheckCircle, IconSend, IconShield } from './Icons';

function statusBadge(status) {
  if (status === 'completed') return 'badge badge-sage';
  if (status === 'failed' || status === 'cancelled') return 'badge badge-terracotta';
  if (status === 'scheduled' || status === 'running') return 'badge badge-slate';
  return 'badge badge-neutral';
}

const CONSENT_META = [
  { key: 'opted_in', label: 'Opted In', tone: 'sage' },
  { key: 'pending', label: 'Pending Consent', tone: 'ochre' },
  { key: 'opted_out', label: 'Opted Out', tone: 'terracotta' },
];

export default function AnalyticsView() {
  const [overview, setOverview] = useState(null);
  const [selectedDetail, setSelectedDetail] = useState(null);
  const [error, setError] = useState('');

  async function loadOverview() {
    setError('');
    try {
      const data = await api.getAnalyticsOverview();
      setOverview(data);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadOverview();
  }, []);

  async function inspectCampaign(id) {
    setError('');
    try {
      const data = await api.getCampaignAnalytics(id);
      setSelectedDetail(data);
    } catch (err) {
      setError(err.message);
    }
  }

  async function exportReport(id) {
    try {
      const resp = await api.downloadCampaignReport(id);
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `campaign_${id}_report.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message);
    }
  }

  if (!overview) {
    return (
      <div className="card">
        {error ? (
          <div className="alert alert-error">
            <IconAlert size={16} />
            <span>{error}</span>
          </div>
        ) : (
          <div className="muted">Loading analytics report…</div>
        )}
      </div>
    );
  }

  const {
    totals,
    consent_breakdown: consent,
    department_breakdown: departments,
    campaign_performance: campaigns,
  } = overview;
  const totalContacts = (consent.opted_in || 0) + (consent.opted_out || 0) + (consent.pending || 0);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Analytics &amp; Reports</h2>
          <p>Aggregate delivery performance, patient consent compliance, and CSV reporting.</p>
        </div>
        <button type="button" className="btn btn-secondary" onClick={loadOverview}>
          Refresh Report
        </button>
      </div>

      {error && (
        <div className="alert alert-error">
          <IconAlert size={16} />
          <span>{error}</span>
        </div>
      )}

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">Total Campaigns</span>
            <span className="kpi-icon"><IconSend size={16} /></span>
          </div>
          <div className="kpi-value">{totals.total_campaigns}</div>
          <div className="kpi-meta tabular">{totals.completed_campaigns} completed</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">Messages Sent</span>
            <span className="kpi-icon"><IconChart size={16} /></span>
          </div>
          <div className="kpi-value">{totals.total_sent}</div>
          <div className="kpi-meta tabular">
            {totals.total_failed} failed
            {totals.total_simulated > 0 ? ` · ${totals.total_simulated} simulated (demo)` : ''}
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">Delivery Rate</span>
            <span className="kpi-icon"><IconCheckCircle size={16} /></span>
          </div>
          <div className="kpi-value">{totals.delivery_rate}%</div>
          <div className="kpi-meta tabular">{totals.total_delivered} delivered</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">Read Rate</span>
            <span className="kpi-icon"><IconShield size={16} /></span>
          </div>
          <div className="kpi-value">{totals.read_rate}%</div>
          <div className="kpi-meta tabular">{totals.total_read} read by patients</div>
        </div>
      </div>

      <div className="grid-2">
        <section className="card">
          <div className="card-header" style={{ marginBottom: 14 }}>
            <div>
              <h3 className="card-title">Consent Compliance</h3>
              <p className="card-desc">Active (non-archived) contacts grouped by WhatsApp consent state.</p>
            </div>
          </div>
          {CONSENT_META.map(({ key, label, tone }) => {
            const count = consent[key] || 0;
            const pct = totalContacts ? Math.round((count / totalContacts) * 100) : 0;
            return (
              <div key={key} className="bar-row">
                <div className="bar-label-line">
                  <span>{label}</span>
                  <strong className="tabular">{count} ({pct}%)</strong>
                </div>
                <div className="bar-track">
                  <div className={`bar-fill ${tone}`} style={{ width: `${pct}%` }} />
                </div>
              </div>
            );
          })}
        </section>

        <section className="card">
          <div className="card-header" style={{ marginBottom: 10 }}>
            <div>
              <h3 className="card-title">Contacts by Department</h3>
              <p className="card-desc">Eligible opted-in counts per hospital department.</p>
            </div>
          </div>
          {departments.length === 0 ? (
            <div className="muted" style={{ padding: '18px 0' }}>
              No department data available yet.
            </div>
          ) : (
            departments.map((d) => (
              <div key={d.department} className="dept-row">
                <span style={{ color: 'var(--text-primary)', fontWeight: 500 }}>{d.department}</span>
                <span className="muted tabular">
                  <strong style={{ color: 'var(--text-primary)' }}>{d.patient_count}</strong> total ·{' '}
                  {d.opted_in_count} opted in
                </span>
              </div>
            ))
          )}
        </section>
      </div>

      <section className="card card-flush">
        <div className="card-header">
          <div>
            <h3 className="card-title">Campaign Performance Report</h3>
            <p className="card-desc">Per-campaign delivery outcomes with formula-safe CSV export.</p>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Campaign</th>
                <th>Status</th>
                <th className="num">Recipients</th>
                <th className="num">Sent</th>
                <th className="num">Delivered</th>
                <th className="num">Read</th>
                <th className="num">Failed</th>
                <th className="num">Delivery %</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {campaigns.length === 0 ? (
                <tr>
                  <td colSpan={9} className="table-empty">
                    No campaigns available for reporting yet.
                  </td>
                </tr>
              ) : (
                campaigns.map((c) => (
                  <tr key={c.id}>
                    <td className="cell-primary">{c.name}</td>
                    <td><span className={statusBadge(c.status)}>{c.status}</span></td>
                    <td className="num">{c.total_recipients}</td>
                    <td className="num">{c.sent_count}</td>
                    <td className="num">{c.delivered_count}</td>
                    <td className="num">{c.read_count}</td>
                    <td className="num">{c.failed_count}</td>
                    <td className="num">{c.delivery_rate}%</td>
                    <td>
                      <div className="row-actions">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => inspectCampaign(c.id)}>
                          Breakdown
                        </button>
                        <button type="button" className="btn btn-primary btn-sm" onClick={() => exportReport(c.id)}>
                          Export CSV
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {selectedDetail && (
        <section className="card">
          <div className="card-header" style={{ marginBottom: 12 }}>
            <div>
              <h3 className="card-title">Status Breakdown: {selectedDetail.campaign.name}</h3>
              <p className="card-desc">
                Delivery rate: {selectedDetail.delivery_rate}% · Read rate: {selectedDetail.read_rate}%
              </p>
            </div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setSelectedDetail(null)}>
              Close
            </button>
          </div>
          <div className="row-actions">
            {Object.entries(selectedDetail.status_breakdown || {}).length === 0 ? (
              <span className="muted">No recipient records yet.</span>
            ) : (
              Object.entries(selectedDetail.status_breakdown || {}).map(([st, cnt]) => (
                <span key={st} className="badge badge-neutral tabular">
                  {st}: <strong>{cnt}</strong>
                </span>
              ))
            )}
          </div>
        </section>
      )}
    </div>
  );
}
