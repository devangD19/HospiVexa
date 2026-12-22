import { useEffect, useState } from 'react';
import { api } from '../api/client';
import {
  IconAlert,
  IconChart,
  IconFileText,
  IconMessageCircle,
  IconSend,
  IconShield,
  IconUsers,
} from './Icons';

function statusBadgeClass(status) {
  if (status === 'completed') return 'badge badge-sage';
  if (status === 'failed' || status === 'cancelled') return 'badge badge-terracotta';
  if (status === 'scheduled' || status === 'running') return 'badge badge-slate';
  return 'badge badge-neutral';
}

export default function DashboardView({ onNavigate }) {
  const [health, setHealth] = useState(null);
  const [waStatus, setWaStatus] = useState(null);
  const [campaigns, setCampaigns] = useState([]);
  const [campaignTotal, setCampaignTotal] = useState(0);
  const [patientTotal, setPatientTotal] = useState(0);
  const [optedOutTotal, setOptedOutTotal] = useState(0);
  const [templateTotal, setTemplateTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    async function loadSummary() {
      setLoading(true);
      try {
        const [h, wa, pAll, pOut, tpls, camps] = await Promise.all([
          api.getHealth(),
          api.getWhatsappStatus(),
          api.getPatients({ limit: 1 }),
          api.getPatients({ whatsapp_status: 'unsubscribed', limit: 1 }),
          api.getTemplates(),
          api.getCampaigns({ limit: 6 }),
        ]);
        setHealth(h);
        setWaStatus(wa);
        setPatientTotal(pAll.pagination?.total || 0);
        setOptedOutTotal(pOut.pagination?.total || 0);
        setTemplateTotal((tpls.templates || []).length);
        setCampaigns(camps.campaigns || []);
        setCampaignTotal(camps.pagination?.total || (camps.campaigns || []).length);
      } catch (err) {
        setError(err.message);
      } finally {
        setLoading(false);
      }
    }
    loadSummary();
  }, []);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Communication Overview</h2>
          <p>Current contact directory, template library, and recent WhatsApp campaign activity.</p>
        </div>
        <div className="row-actions">
          <button type="button" className="btn btn-secondary" onClick={() => onNavigate('patients')}>
            Import Contacts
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
            <span className="kpi-label">Patient Contacts</span>
            <span className="kpi-icon"><IconUsers size={16} /></span>
          </div>
          <div className="kpi-value">{patientTotal}</div>
          <div className="kpi-meta tabular">{optedOutTotal} unsubscribed</div>
        </div>

        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">Message Templates</span>
            <span className="kpi-icon"><IconFileText size={16} /></span>
          </div>
          <div className="kpi-value">{templateTotal}</div>
          <div className="kpi-meta">Approved, pending &amp; draft</div>
        </div>

        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">Total Campaigns</span>
            <span className="kpi-icon"><IconSend size={16} /></span>
          </div>
          <div className="kpi-value">{loading ? '—' : campaignTotal}</div>
          <div className="kpi-meta">{campaigns.length} shown below</div>
        </div>

        <div className="kpi-card">
          <div className="kpi-top">
            <span className="kpi-label">Platform Status</span>
            <span className="kpi-icon"><IconShield size={16} /></span>
          </div>
          <div className="kpi-value kpi-value-sm">
            {health?.database === 'connected' ? 'Database Connected' : 'Checking…'}
          </div>
          <div className="kpi-meta">
            Cloud API: {waStatus?.configured ? 'Ready' : 'Awaiting credentials'}
          </div>
        </div>
      </div>

      <div className="grid-sidebar-split">
        <section className="card card-flush">
          <div className="card-header">
            <div>
              <h3 className="card-title">Recent Campaigns</h3>
              <p className="card-desc">Delivery status across your latest outreach schedules.</p>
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
              <button
                type="button"
                className="btn btn-secondary"
                style={{ justifyContent: 'flex-start' }}
                onClick={() => onNavigate('patients')}
              >
                <IconUsers size={15} />
                Manage &amp; Import Patient Contacts
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ justifyContent: 'flex-start' }}
                onClick={() => onNavigate('templates')}
              >
                <IconFileText size={15} />
                Author Message Template
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ justifyContent: 'flex-start' }}
                onClick={() => onNavigate('analytics')}
              >
                <IconChart size={15} />
                Review Delivery Analytics
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                style={{ justifyContent: 'flex-start' }}
                onClick={() => onNavigate('hospibot')}
              >
                <IconMessageCircle size={15} />
                Preview HospiBot Assistant
              </button>
            </div>
          </div>

          <div className="card card-subtle">
            <h3 className="card-title" style={{ marginBottom: 6 }}>Compliance Reminder</h3>
            <p className="muted" style={{ margin: 0, lineHeight: 1.55 }}>
              Only <strong>subscribed</strong> patients receive WhatsApp campaigns. New contacts
              default to <strong>unsubscribed</strong> until explicit opt-in is recorded, and
              <code>STOP</code> replies unsubscribe automatically.
            </p>
          </div>
        </aside>
      </div>
    </div>
  );
}
