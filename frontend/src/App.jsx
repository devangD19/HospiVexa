import { useEffect, useState } from 'react';
import { api, getStoredToken, setStoredToken, setUnauthorizedHandler } from './api/client';
import AnalyticsView from './components/AnalyticsView';
import CampaignsView from './components/CampaignsView';
import DashboardView from './components/DashboardView';
import HospiBotPlaceholderView from './components/HospiBotPlaceholderView';
import {
  BrandLogo,
  IconChart,
  IconDashboard,
  IconFileText,
  IconList,
  IconLogOut,
  IconMenu,
  IconMessageCircle,
  IconSend,
  IconSettings,
  IconUsers,
} from './components/Icons';
import LoginView from './components/LoginView';
import LogsView from './components/LogsView';
import PatientsView from './components/PatientsView';
import SettingsView from './components/SettingsView';
import TemplatesView from './components/TemplatesView';
import { getRoleLabel } from './utils/roles';

const NAV_GROUPS = [
  {
    label: 'Operations',
    items: [
      { id: 'dashboard', label: 'Overview', subtitle: 'Hospital communication summary', icon: IconDashboard },
      { id: 'patients', label: 'Patient Contacts', subtitle: 'Directory, consent & CSV imports', icon: IconUsers },
      { id: 'templates', label: 'Message Templates', subtitle: 'WhatsApp-compatible approved templates', icon: IconFileText },
      { id: 'campaigns', label: 'Campaigns', subtitle: 'Audience targeting & scheduled dispatch', icon: IconSend },
    ],
  },
  {
    label: 'Insights & Logs',
    items: [
      { id: 'analytics', label: 'Analytics & Reports', subtitle: 'Delivery, read & consent performance', icon: IconChart },
      { id: 'logs', label: 'Delivery Logs', subtitle: 'Outbound attempts, webhooks & opt-outs', icon: IconList },
    ],
  },
  {
    label: 'Assistant',
    items: [
      { id: 'hospibot', label: 'HospiBot', subtitle: 'Hospital knowledge assistant (preview)', icon: IconMessageCircle, tag: 'Soon' },
    ],
  },
  {
    label: 'Administration',
    items: [
      { id: 'settings', label: 'Settings', subtitle: 'WhatsApp integration & account security', icon: IconSettings },
    ],
  },
];

const ALL_NAV_ITEMS = NAV_GROUPS.flatMap((g) => g.items);

function getInitials(name) {
  return (name || 'HA')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join('');
}

export default function App() {
  const [booting, setBooting] = useState(true);
  const [initialized, setInitialized] = useState(true);
  const [admin, setAdmin] = useState(null);
  const [activeTab, setActiveTab] = useState('dashboard');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [waConfigured, setWaConfigured] = useState(null);
  const [sessionNotice, setSessionNotice] = useState('');

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setStoredToken('');
      setAdmin(null);
    });
    return () => setUnauthorizedHandler(null);
  }, []);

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

  useEffect(() => {
    if (!admin) {
      setWaConfigured(null);
      return;
    }
    api
      .getWhatsappStatus()
      .then((res) => setWaConfigured(Boolean(res.configured)))
      .catch(() => setWaConfigured(false));
  }, [admin]);

  function handleAuthenticated(token, adminUser) {
    setStoredToken(token);
    setAdmin(adminUser);
    setInitialized(true);
    setSessionNotice('');
    setActiveTab('dashboard');
  }

  async function handleLogout(notice = '') {
    try {
      await api.logout();
    } catch {
      // Clear local session regardless of network outcome
    }
    setStoredToken('');
    setAdmin(null);
    setSidebarOpen(false);
    setSessionNotice(typeof notice === 'string' ? notice : '');
  }

  function handleSelectTab(tabId) {
    setActiveTab(tabId);
    setSidebarOpen(false);
  }

  if (booting) {
    return (
      <div className="auth-main" style={{ minHeight: '100vh' }}>
        <div className="card" style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '18px 24px' }}>
          <BrandLogo size={26} />
          <span className="muted" style={{ fontSize: 13.5 }}>Loading Hospivexa administration portal…</span>
        </div>
      </div>
    );
  }

  if (!admin) {
    return (
      <LoginView
        initialized={initialized}
        onAuthenticated={handleAuthenticated}
        sessionNotice={sessionNotice}
      />
    );
  }

  const currentNav = ALL_NAV_ITEMS.find((n) => n.id === activeTab) || ALL_NAV_ITEMS[0];

  return (
    <div className="app-shell">
      <div
        className={`mobile-backdrop ${sidebarOpen ? 'open' : ''}`}
        onClick={() => setSidebarOpen(false)}
        aria-hidden="true"
      />

      <aside className={`sidebar ${sidebarOpen ? 'open' : ''}`} aria-label="Primary navigation">
        <div className="sidebar-brand">
          <BrandLogo size={30} />
          <div>
            <div className="brand-wordmark">Hospivexa</div>
            <div className="brand-tagline">Patient Communication</div>
          </div>
        </div>

        <nav>
          {NAV_GROUPS.map((group) => (
            <div className="sidebar-section" key={group.label}>
              <div className="sidebar-section-label">{group.label}</div>
              <div className="nav-list">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`nav-btn ${activeTab === item.id ? 'active' : ''}`}
                      aria-current={activeTab === item.id ? 'page' : undefined}
                      onClick={() => handleSelectTab(item.id)}
                    >
                      <Icon size={16} />
                      <span>{item.label}</span>
                      {item.tag && <span className="nav-tag">{item.tag}</span>}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        <div className="sidebar-spacer" />

        <div className="sidebar-footer">
          <div className="user-summary">
            <div className="user-avatar" aria-hidden="true">
              {getInitials(admin.full_name)}
            </div>
            <div style={{ minWidth: 0 }}>
              <div className="user-name">{admin.full_name}</div>
              <div className="user-role">{admin.role_label || getRoleLabel(admin.role)}</div>
            </div>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={handleLogout}
            style={{ width: '100%' }}
          >
            <IconLogOut size={14} />
            Sign Out
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="btn btn-secondary btn-sm mobile-menu-btn"
              onClick={() => setSidebarOpen((open) => !open)}
              aria-label="Toggle navigation menu"
            >
              <IconMenu size={16} />
            </button>
            <div>
              <h1 className="topbar-title">{currentNav.label}</h1>
            </div>
            <span className="topbar-subtitle">· {currentNav.subtitle}</span>
          </div>

          <div className="topbar-right">
            <span className="status-pill" title="Meta WhatsApp Business Cloud API status">
              <span
                className={`status-dot ${
                  waConfigured === null ? '' : waConfigured ? 'online' : 'pending'
                }`}
              />
              {waConfigured === null
                ? 'Checking API'
                : waConfigured
                ? 'WhatsApp Connected'
                : 'WhatsApp Pending Setup'}
            </span>
          </div>
        </header>

        <main className="content">
          {activeTab === 'dashboard' && <DashboardView onNavigate={handleSelectTab} />}
          {activeTab === 'patients' && <PatientsView admin={admin} />}
          {activeTab === 'templates' && <TemplatesView admin={admin} />}
          {activeTab === 'campaigns' && <CampaignsView admin={admin} />}
          {activeTab === 'analytics' && <AnalyticsView />}
          {activeTab === 'logs' && <LogsView />}
          {activeTab === 'hospibot' && <HospiBotPlaceholderView />}
          {activeTab === 'settings' && (
            <SettingsView
              admin={admin}
              onSessionRevoked={(msg) => {
                setStoredToken('');
                setAdmin(null);
                setSidebarOpen(false);
                setSessionNotice(msg || 'Your password was updated. Please sign in again.');
              }}
            />
          )}
        </main>
      </div>
    </div>
  );
}
