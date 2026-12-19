import { useEffect, useState } from 'react';
import { api } from '../api/client';

export default function LogsView() {
  const [logs, setLogs] = useState([]);
  const [direction, setDirection] = useState('');
  const [error, setError] = useState('');

  async function loadLogs() {
    setError('');
    try {
      const data = await api.getWebhookLogs({ direction, limit: 80 });
      setLogs(data.logs || []);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    loadLogs();
  }, [direction]);

  return (
    <div className="card">
      <div className="card-header">
        <div>
          <h3 className="card-title">Message Delivery &amp; Webhook Audit Logs</h3>
          <div className="muted">Tracks outbound sends, Meta status callbacks, and inbound STOP/START replies.</div>
        </div>
        <div className="toolbar">
          <select
            className="select"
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

      {error && <div className="alert alert-error" style={{ marginBottom: 12 }}>{error}</div>}

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Time</th>
              <th>Direction</th>
              <th>Event</th>
              <th>Campaign</th>
              <th>Patient</th>
              <th>Status</th>
              <th>Message ID</th>
            </tr>
          </thead>
          <tbody>
            {logs.length === 0 ? (
              <tr>
                <td colSpan={7} className="muted">No message logs recorded yet.</td>
              </tr>
            ) : (
              logs.map((log) => (
                <tr key={log.id}>
                  <td style={{ fontSize: 12 }}>{String(log.created_at)}</td>
                  <td><span className="badge badge-neutral">{log.direction}</span></td>
                  <td>{log.event_type}</td>
                  <td>{log.campaign_name || '—'}</td>
                  <td>{log.patient_name ? `${log.patient_name} (${log.patient_phone})` : '—'}</td>
                  <td><span className="badge badge-info">{log.status || '—'}</span></td>
                  <td style={{ fontSize: 12 }}>{log.whatsapp_message_id || '—'}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
