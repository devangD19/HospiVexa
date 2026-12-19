import { useEffect, useState } from 'react';
import { api } from '../api/client';

export default function DashboardView({ onNavigate }) {
  const [health, setHealth] = useState(null);
  const [waStatus, setWaStatus] = useState(null);
  const [campaigns, setCampaigns] = useState([]);
  const [patientTotal, setPatientTotal] = useState(0);
  const [optedOutTotal, setOptedOutTotal] = useState(0);
  const [templateTotal, setTemplateTotal] = useState(0);
  const [error, setError] = useState('');

  useEffect(() => {
    async function loadSummary() {
      try {
        const [h, wa, pAll, pOut, tpls, camps] = await Promise.all([
          api.getHealth(),
          api.getWhatsappStatus(),
          api.getPatients({ limit: 1 }),
          api.getPatients({ consent_status: 'opted_out', limit: 1 }),
          api.getTemplates(),
          api.getCampaigns({ limit: 5 }),
        ]);
        setHealth(h);
        setWaStatus(wa);
        setPatientTotal(pAll.pagination?.total || 0);
        setOptedOutTotal(pOut.pagination?.total || 0);
        setTemplateTotal((tpls.templates || []).length);
        setCampaigns(camps.campaigns || []);
      } catch (err) {
        setError(err.message);
      }
    }
    loadSummary();
  }, []);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {error && <div className="alert alert-error">{error}</div>}

      {waStatus && !waStatus.configured && (
        <div className="alert alert-warning">
          <strong>Meta WhatsApp Cloud API is not yet configured.</strong> Contacts, templates, and
          campaign drafting work locally, and live sending activates once{' '}
          <code>WHATSAPP_PHONE_NUMBER_ID</code> and <code>WHATSAPP_ACCESS_TOKEN</code> are set in{' '}
          <code>backend/.env</code>.
        </div>
      )}

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Patient Contacts</div>
          <div className="kpi-value">{patientTotal}</div>
          <div className="kpi-sub">{optedOutTotal} opted out</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">WhatsApp Templates</div>
          <div className="kpi-value">{templateTotal}</div>
          <div className="kpi-sub">Approved &amp; draft templates</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Recent Campaigns</div>
          <div className="kpi-value">{campaigns.length}</div>
          <div className="kpi-sub">Latest tracked drives</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">System Health</div>
          <div className="kpi-value" style={{ fontSize: 20, paddingTop: 6 }}>
            {health?.database === 'connected' ? 'MySQL Connected' : 'Checking...'}
          </div>
          <div className="kpi-sub">
            WhatsApp API: {waStatus?.configured ? 'Ready' : 'Pending credentials'}
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h3 className="card-title">Quick Actions</h3>
        </div>
        <div className="row-actions">
          <button type="button" className="btn btn-primary" onClick={() => onNavigate('patients')}>
            Manage &amp; Import Contacts
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => onNavigate('templates')}>
            Create WhatsApp Template
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => onNavigate('campaigns')}>
            Launch Campaign
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => onNavigate('analytics')}>
            View Analytics
          </button>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h3 className="card-title">Recent Campaigns</h3>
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
                <th>Recipients</th>
                <th>Sent</th>
                <th>Delivered</th>
                <th>Read</th>
              </tr>
            </thead>
            <tbody>
              {campaigns.length === 0 ? (
                <tr>
                  <td colSpan={7} className="muted">No campaigns created yet.</td>
                </tr>
              ) : (
                campaigns.map((c) => (
                  <tr key={c.id}>
                    <td><strong>{c.name}</strong></td>
                    <td>{c.template_name}</td>
                    <td><span className="badge badge-info">{c.status}</span></td>
                    <td>{c.total_recipients}</td>
                    <td>{c.sent_count}</td>
                    <td>{c.delivered_count}</td>
                    <td>{c.read_count}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
