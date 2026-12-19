import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { IconAlert } from './Icons';

function directionBadge(dir) {
  if (dir === 'outbound') return 'badge badge-slate';
  if (dir === 'inbound') return 'badge badge-sage';
  return 'badge badge-neutral';
}

function statusBadge(status) {
  if (status === 'read' || status === 'delivered' || status === 'received') return 'badge badge-sage';
  if (status === 'failed') return 'badge badge-terracotta';
  if (status === 'simulated') return 'badge badge-ochre';
  if (status === 'sent') return 'badge badge-slate';
  return 'badge badge-neutral';
}

export default function LogsView() {
  const [logs, setLogs] = useState([]);
  const [direction, setDirection] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  async function loadLogs() {
    setLoading(true);
    setError('');
    try {
      const data = await api.getWebhookLogs({ direction, limit: 80 });
      setLogs(data.logs || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadLogs();
  }, [direction]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Delivery Logs</h2>
          <p>Audit outbound send attempts, Meta delivery status webhooks, and inbound STOP/START replies.</p>
        </div>
        <div className="toolbar">
          <select
            className="select"
            style={{ width: 185 }}
            value={direction}
            onChange={(e) => setDirection(e.target.value)}
          >
            <option value="">All Directions</option>
            <option value="outbound">Outbound</option>
            <option value="webhook_status">Webhook Status</option>
            <option value="inbound">Inbound</option>
          </select>
          <button type="button" className="btn btn-secondary" onClick={loadLogs}>
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="alert alert-error">
          <IconAlert size={16} />
          <span>{error}</span>
        </div>
      )}

      <section className="card card-flush">
        <div className="card-header">
          <h3 className="card-title">Message &amp; Webhook Events ({logs.length})</h3>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Timestamp</th>
                <th>Direction</th>
                <th>Event</th>
                <th>Campaign</th>
                <th>Patient</th>
                <th>Status</th>
                <th>Message ID</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={7} className="table-empty">Loading delivery logs…</td>
                </tr>
              ) : logs.length === 0 ? (
                <tr>
                  <td colSpan={7} className="table-empty">
                    No message delivery or webhook events recorded yet.
                  </td>
                </tr>
              ) : (
                logs.map((log) => (
                  <tr key={log.id}>
                    <td className="muted tabular" style={{ whiteSpace: 'nowrap' }}>
                      {String(log.created_at)}
                    </td>
                    <td><span className={directionBadge(log.direction)}>{log.direction}</span></td>
                    <td><code>{log.event_type}</code></td>
                    <td>{log.campaign_name || '—'}</td>
                    <td>
                      {log.patient_name ? (
                        <div>
                          <div className="cell-primary" style={{ fontWeight: 500 }}>{log.patient_name}</div>
                          <div className="cell-secondary tabular">{log.patient_phone}</div>
                        </div>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td><span className={statusBadge(log.status)}>{log.status || '—'}</span></td>
                    <td><code style={{ fontSize: 11 }}>{log.whatsapp_message_id || '—'}</code></td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
