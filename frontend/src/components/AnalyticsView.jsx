import { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api } from '../api/client';
import { IconAlert, IconChart, IconCheckCircle, IconSend, IconShield } from './Icons';

function statusBadge(status) {
  if (status === 'completed') return 'badge badge-sage';
  if (status === 'failed' || status === 'cancelled') return 'badge badge-terracotta';
  if (status === 'scheduled' || status === 'running' || status === 'approved') return 'badge badge-slate';
  if (status === 'paused') return 'badge badge-ochre';
  return 'badge badge-neutral';
}

const PIE_COLORS = ['#3F6A58', '#C08A3E', '#B86B4B'];

export default function AnalyticsView() {
  const [rangePreset, setRangePreset] = useState('30');
  const [customFrom, setCustomFrom] = useState('');
  const [customTo, setCustomTo] = useState('');
  const [overview, setOverview] = useState(null);
  const [selectedDetail, setSelectedDetail] = useState(null);
  const [error, setError] = useState('');

  async function loadOverview(preset = rangePreset) {
    setError('');
    try {
      const params =
        preset === 'custom'
          ? { date_from: customFrom, date_to: customTo }
          : { days: Number(preset) };
      const data = await api.getAnalyticsOverview(params);
      setOverview(data);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    if (rangePreset !== 'custom') {
      loadOverview(rangePreset);
    }
  }, [rangePreset]);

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
          <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>
        ) : (
          <div className="muted">Loading analytics report…</div>
        )}
      </div>
    );
  }

  const {
    totals,
    subscription_distribution: subDist,
    campaign_status_distribution: statusDist = [],
    delivery_trends: trends = [],
    department_breakdown: departments = [],
    campaign_performance: campaigns = [],
  } = overview;

  const pieData = [
    { name: 'Subscribed', value: subDist?.subscribed ?? 0 },
    { name: 'Unsubscribed', value: subDist?.unsubscribed ?? 0 },
  ].filter((d) => d.value > 0);

  const compData = campaigns
    .filter((c) => c.has_delivery_data || c.failed_count > 0)
    .slice(0, 8)
    .map((c) => ({
      name: c.name.length > 16 ? `${c.name.slice(0, 16)}…` : c.name,
      delivery_rate: c.delivery_rate,
      read_rate: c.read_rate,
      failure_rate: c.failure_rate,
    }));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Analytics &amp; Reports</h2>
          <p>Interactive delivery trends, campaign performance comparisons, subscription health, and CSV exports.</p>
        </div>
        <div className="row-actions" style={{ flexWrap: 'wrap' }}>
          <select className="select" style={{ width: 'auto' }} value={rangePreset} onChange={(e) => setRangePreset(e.target.value)}>
            <option value="7">Last 7 Days</option>
            <option value="30">Last 30 Days</option>
            <option value="90">Last 90 Days</option>
            <option value="custom">Custom Range</option>
          </select>
          {rangePreset === 'custom' && (
            <>
              <input className="input" type="date" style={{ width: 145 }} value={customFrom} onChange={(e) => setCustomFrom(e.target.value)} />
              <input className="input" type="date" style={{ width: 145 }} value={customTo} onChange={(e) => setCustomTo(e.target.value)} />
              <button type="button" className="btn btn-primary btn-sm" onClick={() => loadOverview('custom')}>Apply</button>
            </>
          )}
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => loadOverview(rangePreset)}>
            Refresh
          </button>
        </div>
      </div>

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-top"><span className="kpi-label">Total Campaigns</span><span className="kpi-icon"><IconSend size={16} /></span></div>
          <div className="kpi-value">{totals.total_campaigns}</div>
          <div className="kpi-meta tabular">{totals.completed_campaigns} completed · {totals.failed_campaigns} failed</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-top"><span className="kpi-label">Accepted by Meta</span><span className="kpi-icon"><IconChart size={16} /></span></div>
          <div className="kpi-value">{totals.total_sent}</div>
          <div className="kpi-meta tabular">
            {totals.total_failed} failed
            {totals.total_simulated > 0 ? ` · ${totals.total_simulated} simulated (demo)` : ''}
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-top"><span className="kpi-label">Delivery Rate</span><span className="kpi-icon"><IconCheckCircle size={16} /></span></div>
          <div className="kpi-value">{totals.has_delivery_data ? `${totals.delivery_rate}%` : '—'}</div>
          <div className="kpi-meta tabular">{totals.total_delivered} delivered of {totals.total_sent} accepted</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-top"><span className="kpi-label">Read / Failure Rate</span><span className="kpi-icon"><IconShield size={16} /></span></div>
          <div className="kpi-value">{totals.has_read_data ? `${totals.read_rate}%` : '—'}</div>
          <div className="kpi-meta tabular">
            Failure: {totals.has_failure_data ? `${totals.failure_rate}%` : '—'}
          </div>
        </div>
      </div>

      <div className="grid-2">
        <section className="card">
          <div className="card-header" style={{ marginBottom: 10 }}>
            <div>
              <h3 className="card-title">Message Delivery Trends</h3>
              <p className="card-desc">Daily accepted (sent), delivered, read &amp; failed counts (real events only).</p>
            </div>
          </div>
          {trends.length === 0 ? (
            <div className="muted" style={{ padding: '48px 0', textAlign: 'center', fontSize: 13 }}>No live delivery events in this date range.</div>
          ) : (
            <div style={{ width: '100%', height: 240 }}>
              <ResponsiveContainer>
                <LineChart data={trends}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5E2D9" />
                  <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#5F645F' }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#5F645F' }} />
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Line type="monotone" dataKey="sent" name="Accepted" stroke="#5C7A89" strokeWidth={2} />
                  <Line type="monotone" dataKey="delivered" name="Delivered" stroke="#3F6A58" strokeWidth={2} />
                  <Line type="monotone" dataKey="read" name="Read" stroke="#292D2A" strokeWidth={2} />
                  <Line type="monotone" dataKey="failed" name="Failed" stroke="#B86B4B" strokeWidth={2} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-header" style={{ marginBottom: 10 }}>
            <div>
              <h3 className="card-title">Campaign Performance Comparison</h3>
              <p className="card-desc">Delivery, read &amp; failure rates across campaigns with recorded outcomes.</p>
            </div>
          </div>
          {compData.length === 0 ? (
            <div className="muted" style={{ padding: '48px 0', textAlign: 'center', fontSize: 13 }}>No live campaign delivery rates available yet.</div>
          ) : (
            <div style={{ width: '100%', height: 240 }}>
              <ResponsiveContainer>
                <BarChart data={compData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5E2D9" />
                  <XAxis dataKey="name" tick={{ fontSize: 10, fill: '#5F645F' }} />
                  <YAxis domain={[0, 100]} unit="%" tick={{ fontSize: 11, fill: '#5F645F' }} />
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Bar dataKey="delivery_rate" name="Delivery %" fill="#3F6A58" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="read_rate" name="Read %" fill="#5C7A89" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="failure_rate" name="Failure %" fill="#B86B4B" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>
      </div>

      <div className="grid-2">
        <section className="card">
          <div className="card-header" style={{ marginBottom: 10 }}>
            <div>
              <h3 className="card-title">WhatsApp Subscription Distribution</h3>
              <p className="card-desc">Active (non-archived) contacts: {subDist?.total ?? 0} total.</p>
            </div>
          </div>
          {pieData.length === 0 ? (
            <div className="muted" style={{ padding: '42px 0', textAlign: 'center', fontSize: 13 }}>No patient contacts recorded yet.</div>
          ) : (
            <div style={{ width: '100%', height: 220 }}>
              <ResponsiveContainer>
                <PieChart>
                  <Pie data={pieData} dataKey="value" nameKey="name" cx="50%" cy="50%" outerRadius={74} label>
                    {pieData.map((_, idx) => <Cell key={idx} fill={PIE_COLORS[idx % PIE_COLORS.length]} />)}
                  </Pie>
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                </PieChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-header" style={{ marginBottom: 10 }}>
            <div>
              <h3 className="card-title">Campaign Status Distribution</h3>
              <p className="card-desc">Counts across draft, scheduled, running, paused, completed, failed &amp; cancelled.</p>
            </div>
          </div>
          <div style={{ width: '100%', height: 220 }}>
            <ResponsiveContainer>
              <BarChart data={statusDist}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E5E2D9" />
                <XAxis dataKey="status" tick={{ fontSize: 10, fill: '#5F645F' }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#5F645F' }} />
                <Tooltip />
                <Bar dataKey="count" name="Campaigns" fill="#5C7A89" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>
      </div>

      <section className="card">
        <div className="card-header" style={{ marginBottom: 10 }}>
          <div>
            <h3 className="card-title">Contacts by Department</h3>
            <p className="card-desc">Eligible subscribed counts per hospital department.</p>
          </div>
        </div>
        {departments.length === 0 ? (
          <div className="muted" style={{ padding: '14px 0' }}>No department data available yet.</div>
        ) : (
          departments.map((d) => (
            <div key={d.department} className="dept-row">
              <span style={{ color: 'var(--text-primary)', fontWeight: 500 }}>{d.department}</span>
              <span className="muted tabular">
                <strong style={{ color: 'var(--text-primary)' }}>{d.patient_count}</strong> total · {d.opted_in_count} subscribed
              </span>
            </div>
          ))
        )}
      </section>

      <section className="card card-flush">
        <div className="card-header">
          <div>
            <h3 className="card-title">Campaign Performance Report</h3>
            <p className="card-desc">Per-campaign outcomes with formula-safe CSV export.</p>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Campaign</th>
                <th>Status</th>
                <th className="num">Recipients</th>
                <th className="num">Accepted</th>
                <th className="num">Delivered</th>
                <th className="num">Read</th>
                <th className="num">Failed</th>
                <th className="num">Delivery %</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {campaigns.length === 0 ? (
                <tr><td colSpan={9} className="table-empty">No campaigns in this date range.</td></tr>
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
                    <td className="num">{c.has_delivery_data ? `${c.delivery_rate}%` : '—'}</td>
                    <td>
                      <div className="row-actions">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => inspectCampaign(c.id)}>Breakdown</button>
                        <button type="button" className="btn btn-primary btn-sm" onClick={() => exportReport(c.id)}>Export CSV</button>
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
                Delivery rate: {selectedDetail.has_delivery_data ? `${selectedDetail.delivery_rate}%` : '—'} · Read rate: {selectedDetail.has_delivery_data ? `${selectedDetail.read_rate}%` : '—'} · Failure rate: {selectedDetail.failure_rate}%
              </p>
            </div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setSelectedDetail(null)}>Close</button>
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
