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
import { IconAlert, IconCheckCircle, IconShield } from './Icons';

const STATUS_BADGE = {
  active: 'badge badge-sage',
  verified: 'badge badge-sage',
  pending: 'badge badge-ochre',
  under_review: 'badge badge-slate',
  additional_info_required: 'badge badge-ochre',
  rejected: 'badge badge-terracotta',
  suspended: 'badge badge-terracotta',
};

const WA_COLORS = {
  connected: '#3F6A58',
  verification_required: '#C08A3E',
  not_configured: '#9EA29D',
  connection_failed: '#B86B4B',
  token_invalid: '#8C3F32',
};

export default function PlatformAdminView() {
  const [days, setDays] = useState(30);
  const [hospitals, setHospitals] = useState([]);
  const [analytics, setAnalytics] = useState(null);
  const [waHealth, setWaHealth] = useState([]);
  const [filterStatus, setFilterStatus] = useState('');
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState(null);
  const [reason, setReason] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function loadAll(selectedDays = days) {
    setError('');
    try {
      const [hRes, aRes, healthRes] = await Promise.all([
        api.getPlatformHospitals({ status: filterStatus, search }),
        api.getPlatformAnalytics({ days: selectedDays, status: filterStatus, search }),
        api.getPlatformWhatsappHealth().catch(() => ({ hospitals: [] })),
      ]);
      setHospitals(hRes.hospitals || []);
      setAnalytics(aRes);
      setWaHealth(healthRes.hospitals || []);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadAll(days);
  }, [filterStatus, days]);

  async function inspectHospital(id) {
    setError('');
    setNotice('');
    try {
      const res = await api.getPlatformHospital(id);
      setSelected(res.hospital);
      setReason('');
      setNotes(res.hospital.review_notes || '');
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleStatusAction(newStatus) {
    if (!selected) return;
    if (['rejected', 'additional_info_required', 'suspended'].includes(newStatus) && !reason.trim()) {
      setError(`Please provide a reason before setting status to '${newStatus}'.`);
      return;
    }
    setError('');
    setNotice('');
    try {
      const res = await api.updateHospitalStatus(selected.id, {
        status: newStatus,
        reason: reason.trim() || undefined,
        review_notes: notes.trim() || undefined,
      });
      setSelected(res.hospital);
      setReason('');
      setNotice(res.message);
      loadAll(days);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleDownloadDoc(doc) {
    if (!selected) return;
    setError('');
    try {
      const resp = await api.downloadPlatformDocument(selected.id, doc.id);
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = doc.original_filename;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message);
    }
  }

  const pt = analytics?.platform_totals || {};
  const usageRows = analytics?.hospital_usage || [];
  const regTrends = analytics?.registration_trends || [];
  const delTrends = analytics?.delivery_trends || [];
  const waPie = (analytics?.whatsapp_health_distribution || []).filter((d) => d.count > 0);
  const hospActivePie = [
    { name: 'Active', value: pt.active_hospitals || 0 },
    { name: 'Suspended', value: pt.suspended_hospitals || 0 },
  ].filter((d) => d.value > 0);
  const usageChartData = usageRows.slice(0, 8).map((u) => ({
    name: u.official_name.length > 14 ? `${u.official_name.slice(0, 14)}…` : u.official_name,
    campaigns: u.total_campaigns,
    sent: u.total_sent,
    delivered: u.total_delivered,
  }));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Platform Admin Dashboard</h2>
          <p>Aggregated hospital-wise usage, WhatsApp integration health, and safety governance — zero patient PII exposed.</p>
        </div>
        <select className="select" style={{ width: 'auto' }} value={days} onChange={(e) => setDays(Number(e.target.value))}>
          <option value={7}>Last 7 Days</option>
          <option value={30}>Last 30 Days</option>
          <option value={90}>Last 90 Days</option>
        </select>
      </div>

      <div className="alert alert-info">
        <IconShield size={16} />
        <span>
          <strong>Privacy Separation:</strong> Platform Admin monitors aggregated operational counts only.
          Patient names, phone numbers, message contents, access tokens, and App Secrets are never returned here.
        </span>
      </div>

      {error && <div className="alert alert-error"><IconAlert size={16} /><span>{error}</span></div>}
      {notice && <div className="alert alert-success"><IconCheckCircle size={16} /><span>{notice}</span></div>}

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Registered Hospitals</div>
          <div className="kpi-value">{pt.total_hospitals ?? 0}</div>
          <div className="kpi-meta tabular">{pt.active_hospitals ?? 0} active · {pt.suspended_hospitals ?? 0} suspended</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Onboarding / WhatsApp</div>
          <div className="kpi-value">{pt.onboarding_completed_hospitals ?? 0}</div>
          <div className="kpi-meta tabular">{pt.whatsapp_configured_hospitals ?? 0} WA configured · {pt.whatsapp_connected_hospitals ?? 0} connected</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Total Campaigns ({days}d)</div>
          <div className="kpi-value">{pt.total_campaigns ?? 0}</div>
          <div className="kpi-meta tabular">Across matching hospitals</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Messages ({days}d)</div>
          <div className="kpi-value">{pt.total_sent ?? 0}</div>
          <div className="kpi-meta tabular">{pt.total_delivered ?? 0} delivered · {pt.total_failed ?? 0} failed</div>
        </div>
      </div>

      <div className="grid-2">
        <section className="card">
          <div className="card-header" style={{ marginBottom: 10 }}>
            <div>
              <h3 className="card-title">Hospital Registration Trends</h3>
              <p className="card-desc">New hospital registrations in the last {days} days.</p>
            </div>
          </div>
          {regTrends.length === 0 ? (
            <div className="muted" style={{ padding: '40px 0', textAlign: 'center', fontSize: 13 }}>No registrations in this period.</div>
          ) : (
            <div style={{ width: '100%', height: 220 }}>
              <ResponsiveContainer>
                <LineChart data={regTrends}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5E2D9" />
                  <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#5F645F' }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#5F645F' }} />
                  <Tooltip />
                  <Line type="monotone" dataKey="count" name="Hospitals" stroke="#3F6A58" strokeWidth={2} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-header" style={{ marginBottom: 10 }}>
            <div>
              <h3 className="card-title">Platform Delivery Trends</h3>
              <p className="card-desc">Aggregated accepted, delivered, read &amp; failed counts across hospitals.</p>
            </div>
          </div>
          {delTrends.length === 0 ? (
            <div className="muted" style={{ padding: '40px 0', textAlign: 'center', fontSize: 13 }}>No live delivery events in this period.</div>
          ) : (
            <div style={{ width: '100%', height: 220 }}>
              <ResponsiveContainer>
                <LineChart data={delTrends}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5E2D9" />
                  <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#5F645F' }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#5F645F' }} />
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Line type="monotone" dataKey="sent" name="Accepted" stroke="#5C7A89" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="delivered" name="Delivered" stroke="#3F6A58" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="failed" name="Failed" stroke="#B86B4B" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>
      </div>

      <div className="grid-2">
        <section className="card">
          <div className="card-header" style={{ marginBottom: 10 }}>
            <div>
              <h3 className="card-title">Hospital Usage Comparison</h3>
              <p className="card-desc">Campaign counts and message throughput per hospital.</p>
            </div>
          </div>
          {usageChartData.length === 0 ? (
            <div className="muted" style={{ padding: '40px 0', textAlign: 'center', fontSize: 13 }}>No hospital data available.</div>
          ) : (
            <div style={{ width: '100%', height: 220 }}>
              <ResponsiveContainer>
                <BarChart data={usageChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E5E2D9" />
                  <XAxis dataKey="name" tick={{ fontSize: 10, fill: '#5F645F' }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#5F645F' }} />
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Bar dataKey="campaigns" name="Campaigns" fill="#5C7A89" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="delivered" name="Delivered" fill="#3F6A58" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-header" style={{ marginBottom: 10 }}>
            <div>
              <h3 className="card-title">WhatsApp Health &amp; Hospital Status</h3>
              <p className="card-desc">Integration health distribution across registered hospitals.</p>
            </div>
          </div>
          <div className="grid-2">
            <div style={{ width: '100%', height: 190 }}>
              <ResponsiveContainer>
                <PieChart>
                  <Pie data={waPie} dataKey="count" nameKey="status" cx="50%" cy="50%" outerRadius={62}>
                    {waPie.map((entry, idx) => (
                      <Cell key={idx} fill={WA_COLORS[entry.status] || '#9EA29D'} />
                    ))}
                  </Pie>
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: 10 }} />
                </PieChart>
              </ResponsiveContainer>
            </div>
            <div style={{ width: '100%', height: 190 }}>
              <ResponsiveContainer>
                <PieChart>
                  <Pie data={hospActivePie} dataKey="value" nameKey="name" cx="50%" cy="50%" outerRadius={62}>
                    {hospActivePie.map((entry, idx) => (
                      <Cell key={idx} fill={entry.name === 'Active' ? '#3F6A58' : '#B86B4B'} />
                    ))}
                  </Pie>
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: 10 }} />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </div>
        </section>
      </div>

      <section className="card card-flush">
        <div className="card-header">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              loadAll(days);
            }}
            className="toolbar"
            style={{ width: '100%' }}
          >
            <input
              className="input"
              style={{ maxWidth: 260 }}
              placeholder="Search hospital name…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <select className="select" style={{ maxWidth: 220 }} value={filterStatus} onChange={(e) => setFilterStatus(e.target.value)}>
              <option value="">All Statuses</option>
              <option value="active">Active</option>
              <option value="verified">Legacy Verified</option>
              <option value="pending">Pending</option>
              <option value="suspended">Suspended</option>
              <option value="rejected">Rejected</option>
            </select>
            <button type="submit" className="btn btn-secondary">Filter</button>
          </form>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Hospital</th>
                <th>Status</th>
                <th className="num">Patients</th>
                <th className="num">Campaigns</th>
                <th className="num">Active</th>
                <th className="num">Accepted</th>
                <th className="num">Delivered</th>
                <th className="num">Failed</th>
                <th>WhatsApp</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {usageRows.length === 0 ? (
                <tr><td colSpan={10} className="table-empty">No registered hospitals found.</td></tr>
              ) : (
                usageRows.map((u) => {
                  const waCls =
                    u.connection_status === 'connected'
                      ? 'badge badge-sage'
                      : u.connection_status === 'verification_required'
                      ? 'badge badge-ochre'
                      : u.connection_status === 'not_configured'
                      ? 'badge badge-neutral'
                      : 'badge badge-terracotta';
                  return (
                    <tr key={u.hospital_id}>
                      <td className="cell-primary">{u.official_name}</td>
                      <td>
                        <span className={STATUS_BADGE[u.verification_status] || 'badge badge-neutral'}>
                          {u.verification_status.replaceAll('_', ' ')}
                        </span>
                      </td>
                      <td className="num">{u.total_patients}</td>
                      <td className="num">{u.total_campaigns}</td>
                      <td className="num">{u.active_campaigns}</td>
                      <td className="num">{u.total_sent}</td>
                      <td className="num">{u.total_delivered}</td>
                      <td className="num">{u.total_failed}</td>
                      <td>
                        <span className={waCls}>
                          {(u.connection_status || 'not_configured').replaceAll('_', ' ')}
                        </span>
                      </td>
                      <td>
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => inspectHospital(u.hospital_id)}>
                          Inspect
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>

      {selected && (
        <section className="card">
          <div className="card-header">
            <div>
              <h3 className="card-title">{selected.official_name}</h3>
              <p className="card-desc">
                {selected.official_email} · {selected.contact_number || 'No phone'}
              </p>
            </div>
            <div className="row-actions">
              <span className={STATUS_BADGE[selected.verification_status] || 'badge badge-neutral'}>
                {selected.verification_status.replaceAll('_', ' ')}
              </span>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSelected(null)}>Close</button>
            </div>
          </div>

          <div className="grid-2" style={{ marginBottom: 16 }}>
            <div className="card-subtle" style={{ fontSize: 13 }}>
              <strong style={{ display: 'block', marginBottom: 6 }}>Profile &amp; Legal Info</strong>
              <div>Type: {selected.profile?.hospital_type || '—'}</div>
              <div>Entity: {selected.profile?.legal_entity_name || '—'}</div>
              <div>Licence: {selected.profile?.registration_number || '—'}</div>
              <div>Authority: {selected.profile?.registration_authority || '—'}</div>
              <div>Address: {selected.profile?.registered_address || '—'}, {selected.profile?.city || ''} {selected.profile?.state || ''}</div>
              <div>Representative: {selected.profile?.representative_name || '—'} ({selected.profile?.representative_designation || '—'})</div>
            </div>

            <div className="card-subtle" style={{ fontSize: 13 }}>
              <strong style={{ display: 'block', marginBottom: 6 }}>Submitted Documents ({(selected.documents || []).length})</strong>
              {(selected.documents || []).length === 0 ? (
                <div className="muted">No documents uploaded.</div>
              ) : (
                selected.documents.map((doc) => (
                  <div key={doc.id} className="dept-row">
                    <span>{doc.document_type.replaceAll('_', ' ')} — {doc.original_filename}</span>
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleDownloadDoc(doc)}>
                      Download
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="form-grid">
            <div className="field">
              <label>Decision Reason (Required for suspend / reject)</label>
              <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g., Security policy violation" />
            </div>
            <div className="field">
              <label>Internal Review Notes (Optional)</label>
              <input className="input" value={notes} onChange={(e) => setNotes(e.target.value)} />
            </div>
          </div>

          <div className="row-actions" style={{ marginTop: 4 }}>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => handleStatusAction('active')}>
              Activate / Restore Workspace
            </button>
            <button type="button" className="btn btn-danger-solid btn-sm" onClick={() => handleStatusAction('suspended')}>
              Suspend Account
            </button>
          </div>
        </section>
      )}
    </div>
  );
}
