import { useEffect, useState } from 'react';
import { api, getStoredToken, setStoredToken } from './api/client';
import AnalyticsView from './components/AnalyticsView';
import CampaignsView from './components/CampaignsView';
import DashboardView from './components/DashboardView';
import LoginView from './components/LoginView';
import LogsView from './components/LogsView';
import PatientsView from './components/PatientsView';
import SettingsView from './components/SettingsView';
import TemplatesView from './components/TemplatesView';

const NAV_ITEMS = [
  { id: 'dashboard', label: 'Dashboard' },
  { id: 'patients', label: 'Patient Contacts' },
  { id: 'templates', label: 'WhatsApp Templates' },
  { id: 'campaigns', label: 'Campaigns' },
  { id: 'analytics', label: 'Analytics & Reports' },
  { id: 'logs', label: 'Delivery Logs' },
  { id: 'settings', label: 'Settings' },
];

export default function App() {
  const [booting, setBooting] = useState(true);
  const [initialized, setInitialized] = useState(true);
  const [admin, setAdmin] = useState(null);
  const [activeTab, setActiveTab] = useState('dashboard');

  useEffect(() => {
    async function bootstrap() {
      try {
        const status = await api.getAuthStatus();
        setInitialized(Boolean(status.initialized));

        if (getStoredToken()) {
          try {
            const me = await api.getMe();
            setAdmin(me.admin);
          } catch {
            setStoredToken('');
          }
        }
      } catch {
        setInitialized(true);
      } finally {
        setBooting(false);
      }
    }
    bootstrap();
  }, []);

  function handleAuthenticated(token, adminUser) {
    setStoredToken(token);
    setAdmin(adminUser);
    setInitialized(true);
  }

  function handleLogout() {
    setStoredToken('');
    setAdmin(null);
  }

  if (booting) {
    return (
      <div className="auth-page">
        <div className="card">Loading Hospital WhatsApp Campaign Portal...</div>
      </div>
    );
  }

  if (!admin) {
    return <LoginView initialized={initialized} onAuthenticated={handleAuthenticated} />;
  }

  const currentNav = NAV_ITEMS.find((n) => n.id === activeTab) || NAV_ITEMS[0];

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-header">
          <div className="brand-mark">H+</div>
          <div>
            <div className="sidebar-title">Hospital WhatsApp</div>
            <div className="sidebar-subtitle">Campaign Manager</div>
          </div>
        </div>

        <nav className="nav-list">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`nav-btn ${activeTab === item.id ? 'active' : ''}`}
              onClick={() => setActiveTab(item.id)}
            >
              {item.label}
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div style={{ fontWeight: 600 }}>{admin.full_name}</div>
          <div className="sidebar-subtitle" style={{ marginBottom: 10 }}>
            {admin.role}
          </div>
          <button type="button" className="btn btn-secondary btn-sm" onClick={handleLogout} style={{ width: '100%' }}>
            Sign Out
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div>
            <h1 style={{ margin: 0, fontSize: 20 }}>{currentNav.label}</h1>
          </div>
          <div className="muted">Hospital Communication Platform · Official WhatsApp Cloud API</div>
        </header>

        <main className="content">
          {activeTab === 'dashboard' && <DashboardView onNavigate={setActiveTab} />}
          {activeTab === 'patients' && <PatientsView />}
          {activeTab === 'templates' && <TemplatesView />}
          {activeTab === 'campaigns' && <CampaignsView />}
          {activeTab === 'analytics' && <AnalyticsView />}
          {activeTab === 'logs' && <LogsView />}
          {activeTab === 'settings' && <SettingsView admin={admin} />}
        </main>
      </div>
    </div>
  );
}
