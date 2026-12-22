import { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api } from '../api/client';
import {
  IconAlert,
  IconChart,
  IconFileText,
  IconMessageCircle,
  IconSend,
  IconUsers,
} from './Icons';

function statusBadgeClass(status) {
  if (status === 'completed') return 'badge badge-sage';
  if (status === 'failed' || status === 'cancelled') return 'badge badge-terracotta';
  if (status === 'scheduled' || status === 'running' || status === 'approved') return 'badge badge-slate';
  if (status === 'paused') return 'badge badge-ochre';
  return 'badge badge-neutral';
}

export default function DashboardView({ onNavigate }) {
  const [days, setDays] = useState(30);
  const [waStatus, setWaStatus] = useState(null);
  const [overview, setOverview] = useState(null);
  const [campaigns, setCampaigns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  async function loadSummary(selectedDays = days) {
    setLoading(true);
    setError('');
    try {
      const [wa, ov, camps] = await Promise.all([
        api.getWhatsappStatus(),
        api.getAnalyticsOverview({ days: selectedDays }),
        api.getCampaigns({ limit: 6 }),
      ]);
      setWaStatus(wa);
      setOverview(ov);
      setCampaigns(camps.campaigns || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadSummary(days);
  }, [days]);

  const totals = overview?.totals || {};
  const trends = overview?.delivery_trends || [];
  const statusData = (overview?.campaign_status_distribution || []).filter((r) => r.count > 0);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Hospital Dashboard</h2>
          <p>Real-time patient subscription counts, campaign lifecycle metrics, and WhatsApp delivery performance.</p>
        </div>
        <div className="row-actions" style={{ flexWrap: 'wrap' }}>
          <select className="select" style={{ width: 'auto' }} value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>Last 7 Days</option>
            <option value={30}>Last 30 Days</option>
            <option value={90}>Last 90 Days</option>
          </select>
          <button type="button" className="btn btn-secondary" onClick={() => onNavigate('patients')}>
            Add / Import Patients
          </button>
          <button type="button" className="btn btn-primary" onClick={() => onNavigate('campaigns')}>
            <IconSend size={14} />
            New Campaign
          </button>
        </div>
      </div>

      {error && (
        <div className="alert alert-error">
          <IconAlert size={16} />
          <span>{error}</span>
        </div>
      )}

      {waStatus && !waStatus.configured && (
        <div className="alert alert-warning">
          <IconAlert size={16} />
          <div>
            <strong>Hospital WhatsApp Cloud API not configured yet.</strong> Contacts, segments,
            templates, and campaign drafts work locally. Open{' '}
            <button
              type="button"
              onClick={() => onNavigate('whatsapp_config')}
              style={{ background: 'none', border: 'none', padding: 0, color: 'inherit', fontWeight: 600, textDecoration: 'underline', cursor: 'pointer' }}
            >
              WhatsApp Setup
            </button>{' '}
            to save your hospital’s encrypted Meta credentials before live dispatch.
          </div>
        </div>
      )}

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">Total Patients</span>
            <span className="kpi-icon"><IconUsers size={16} /></span>
          </div>
          <div className="kpi-value">{loading ? '—' : totals.total_patients ?? 0}</div>
          <div className="kpi-meta tabular">
            {totals.subscribed_patients ?? 0} subscribed · {totals.unsubscribed_patients ?? 0} unsubscribed
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">Campaigns ({days}d)</span>
            <span className="kpi-icon"><IconSend size={16} /></span>
          </div>
          <div className="kpi-value">{loading ? '—' : totals.total_campaigns ?? 0}</div>
          <div className="kpi-meta tabular">
            {totals.active_campaigns ?? 0} active · {totals.scheduled_campaigns ?? 0} scheduled · {totals.completed_campaigns ?? 0} done · {totals.failed_campaigns ?? 0} failed
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">Accepted by Meta</span>
            <span className="kpi-icon"><IconMessageCircle size={16} /></span>
          </div>
          <div className="kpi-value">{loading ? '—' : totals.total_sent ?? 0}</div>
          <div className="kpi-meta tabular">
            {totals.total_delivered ?? 0} delivered · {totals.total_read ?? 0} read
            {(totals.total_simulated ?? 0) > 0 ? ` · ${totals.total_simulated} sim` : ''}
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">Delivery / Failure</span>
            <span className="kpi-icon"><IconChart size={16} /></span>
          </div>
          <div className="kpi-value">
            {loading ? '—' : totals.has_delivery_data ? `${totals.delivery_rate}%` : '—'}
          </div>
          <div className="kpi-meta tabular">
            {totals.total_failed ?? 0} failed · Read: {totals.has_read_data ? `${totals.read_rate}%` : '—'}
          </div>
        </div>
      </div>

      <div className="grid-2">
        <section className="card">
          <div className="card-header" style={{ marginBottom: 10 }}>
            <div>
              <h3 className="card-title">Message Delivery Trend</h3>
              <p className="card-desc">Accepted (sent) vs delivered, read &amp; failed (excludes simulated demo sends).</p>
            </div>
          </div>
          {trends.length === 0 ? (
            <div className="muted" style={{ padding: '42px 0', textAlign: 'center', fontSize: 13 }}>
              No live message events recorded in the last {days} days.
            </div>
          ) : (
            <div style={{ width: '100%', height: 220 }}>
              <ResponsiveContainer>
                <LineChart data={trends}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5E2D9" />
                  <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#5F645F' }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#5F645F' }} />
                  <Tooltip />
                  <Line type="monotone" dataKey="sent" name="Accepted (Sent)" stroke="#5C7A89" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="delivered" name="Delivered" stroke="#3F6A58" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="read" name="Read" stroke="#292D2A" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="failed" name="Failed" stroke="#B86B4B" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-header" style={{ marginBottom: 10 }}>
            <div>
              <h3 className="card-title">Campaign Status Distribution</h3>
              <p className="card-desc">Breakdown of campaigns created in the selected range.</p>
            </div>
          </div>
          {statusData.length === 0 ? (
            <div className="muted" style={{ padding: '42px 0', textAlign: 'center', fontSize: 13 }}>
              No campaigns created in the last {days} days.
            </div>
          ) : (
            <div style={{ width: '100%', height: 220 }}>
              <ResponsiveContainer>
                <BarChart data={statusData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5E2D9" />
                  <XAxis dataKey="status" tick={{ fontSize: 11, fill: '#5F645F' }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#5F645F' }} />
                  <Tooltip />
                  <Bar dataKey="count" name="Campaigns" fill="#3F6A58" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>
      </div>

      <div className="grid-sidebar-split">
        <section className="card card-flush">
          <div className="card-header">
            <div>
              <h3 className="card-title">Recent Campaigns</h3>
              <p className="card-desc">Accepted (sent) counts are tracked separately from webhook-confirmed deliveries.</p>
            </div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => onNavigate('campaigns')}>
              View All
            </button>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Campaign</th>
                  <th>Template</th>
                  <th>Status</th>
                  <th className="num">Recipients</th>
                  <th className="num">Sent</th>
                  <th className="num">Delivered</th>
                  <th className="num">Read</th>
                </tr>
              </thead>
              <tbody>
                {campaigns.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="table-empty">
                      No campaigns created yet. Create an approved template to schedule your first outreach.
                    </td>
                  </tr>
                ) : (
                  campaigns.map((c) => (
                    <tr key={c.id}>
                      <td className="cell-primary">{c.name}</td>
                      <td><code>{c.template_name}</code></td>
                      <td><span className={statusBadgeClass(c.status)}>{c.status}</span></td>
                      <td className="num">{c.total_recipients}</td>
                      <td className="num">{c.sent_count}</td>
                      <td className="num">{c.delivered_count}</td>
                      <td className="num">{c.read_count}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>

        <aside style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="card">
            <div className="card-header" style={{ marginBottom: 12 }}>
              <h3 className="card-title">Quick Workflows</h3>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <button type="button" className="btn btn-secondary" style={{ justifyContent: 'flex-start' }} onClick={() => onNavigate('patients')}>
                <IconUsers size={15} />
                Manage &amp; Import Patient Contacts
              </button>
              <button type="button" className="btn btn-secondary" style={{ justifyContent: 'flex-start' }} onClick={() => onNavigate('templates')}>
                <IconFileText size={15} />
                Author Message Template
              </button>
              <button type="button" className="btn btn-secondary" style={{ justifyContent: 'flex-start' }} onClick={() => onNavigate('analytics')}>
                <IconChart size={15} />
                Full Delivery Analytics
              </button>
              <button type="button" className="btn btn-secondary" style={{ justifyContent: 'flex-start' }} onClick={() => onNavigate('hospibot')}>
                <IconMessageCircle size={15} />
                Preview HospiBot Assistant
              </button>
            </div>
          </div>

          <div className="card card-subtle">
            <h3 className="card-title" style={{ marginBottom: 6 }}>Reporting Integrity</h3>
            <p className="muted" style={{ margin: 0, lineHeight: 1.55, fontSize: 12.5 }}>
              Meta API acceptance is counted as <strong>Accepted (Sent)</strong>, not Delivered.
              Simulated demo sends are excluded from real delivery rates.
            </p>
          </div>
        </aside>
      </div>
    </div>
  );
}
