import { useEffect, useState } from 'react';
import { api } from '../api/client';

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

  async function exportReport(id, name) {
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
        {error ? <div className="alert alert-error">{error}</div> : <div className="muted">Loading analytics...</div>}
      </div>
    );
  }

  const { totals, consent_breakdown: consent, department_breakdown: departments, campaign_performance: campaigns } =
    overview;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {error && <div className="alert alert-error">{error}</div>}

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Total Campaigns</div>
          <div className="kpi-value">{totals.total_campaigns}</div>
          <div className="kpi-sub">{totals.completed_campaigns} completed</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Messages Sent</div>
          <div className="kpi-value">{totals.total_sent}</div>
          <div className="kpi-sub">{totals.total_failed} failed</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Delivery Rate</div>
          <div className="kpi-value">{totals.delivery_rate}%</div>
          <div className="kpi-sub">{totals.total_delivered} delivered</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Read Rate</div>
          <div className="kpi-value">{totals.read_rate}%</div>
          <div className="kpi-sub">{totals.total_read} read by patients</div>
        </div>
      </div>

      <div className="form-grid">
        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Patient Consent Compliance</h3>
          </div>
          {['opted_in', 'opted_out', 'pending'].map((key) => {
            const count = consent[key] || 0;
            const totalContacts = (consent.opted_in || 0) + (consent.opted_out || 0) + (consent.pending || 0);
            const pct = totalContacts ? Math.round((count / totalContacts) * 100) : 0;
            return (
              <div key={key} style={{ marginBottom: 12 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, marginBottom: 4 }}>
                  <span>{key}</span>
                  <strong>{count} ({pct}%)</strong>
                </div>
                <div className="bar-track">
                  <div className="bar-fill" style={{ width: `${pct}%` }} />
                </div>
              </div>
            );
          })}
        </div>

        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Contacts by Department</h3>
          </div>
          {departments.length === 0 ? (
            <div className="muted">No department data available yet.</div>
          ) : (
            departments.map((d) => (
              <div key={d.department} style={{ display: 'flex', justifyContent: 'space-between', padding: '6px 0', borderBottom: '1px solid #edf2f7' }}>
                <span>{d.department}</span>
                <strong>{d.patient_count} ({d.opted_in_count} opted-in)</strong>
              </div>
            ))
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h3 className="card-title">Campaign Performance Report</h3>
          <button type="button" className="btn btn-secondary btn-sm" onClick={loadOverview}>
            Refresh
          </button>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Campaign</th>
                <th>Status</th>
                <th>Recipients</th>
                <th>Sent</th>
                <th>Delivered</th>
                <th>Read</th>
                <th>Failed</th>
                <th>Delivery %</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {campaigns.length === 0 ? (
                <tr>
                  <td colSpan={9} className="muted">No campaigns available for reporting yet.</td>
                </tr>
              ) : (
                campaigns.map((c) => (
                  <tr key={c.id}>
                    <td><strong>{c.name}</strong></td>
                    <td><span className="badge badge-info">{c.status}</span></td>
                    <td>{c.total_recipients}</td>
                    <td>{c.sent_count}</td>
                    <td>{c.delivered_count}</td>
                    <td>{c.read_count}</td>
                    <td>{c.failed_count}</td>
                    <td>{c.delivery_rate}%</td>
                    <td>
                      <div className="row-actions">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => inspectCampaign(c.id)}>
                          Breakdown
                        </button>
                        <button type="button" className="btn btn-primary btn-sm" onClick={() => exportReport(c.id, c.name)}>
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
      </div>

      {selectedDetail && (
        <div className="card">
          <div className="card-header">
            <h3 className="card-title">Breakdown: {selectedDetail.campaign.name}</h3>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setSelectedDetail(null)}>
              Close
            </button>
          </div>
          <div className="row-actions">
            {Object.entries(selectedDetail.status_breakdown || {}).map(([st, cnt]) => (
              <span key={st} className="badge badge-neutral">
                {st}: {cnt}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
