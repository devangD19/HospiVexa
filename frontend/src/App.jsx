import { lazy, Suspense, useEffect, useState } from 'react';
import { api, getStoredToken, setStoredToken, setUnauthorizedHandler } from './api/client';
import {
  BrandLogo,
  IconBook,
  IconChart,
  IconDashboard,
  IconFileText,
  IconList,
  IconLogOut,
  IconMenu,
  IconMessageCircle,
  IconSend,
  IconSettings,
  IconShield,
  IconUsers,
} from './components/Icons';
import LegalPageView from './components/LegalPageView';
import LocalEmailPreviewModal from './components/LocalEmailPreviewModal';
import LoginView from './components/LoginView';
import TokenActionView from './components/TokenActionView';

const AnalyticsView = lazy(() => import('./components/AnalyticsView'));
const CampaignsView = lazy(() => import('./components/CampaignsView'));
const DashboardView = lazy(() => import('./components/DashboardView'));
const HospiBotPlaceholderView = lazy(() => import('./components/HospiBotPlaceholderView'));
const HospiBotWidget = lazy(() => import('./components/HospiBotWidget'));
const HospitalOnboardingView = lazy(() => import('./components/HospitalOnboardingView'));
const LogsView = lazy(() => import('./components/LogsView'));
const PatientsView = lazy(() => import('./components/PatientsView'));
const PlatformAdminView = lazy(() => import('./components/PlatformAdminView'));
const PlatformAuditLogsView = lazy(() => import('./components/PlatformAuditLogsView'));
const PlatformTemplateLibraryView = lazy(() => import('./components/PlatformTemplateLibraryView'));
const SettingsView = lazy(() => import('./components/SettingsView'));
const SegmentsView = lazy(() => import('./components/SegmentsView'));
const TemplatesView = lazy(() => import('./components/TemplatesView'));
const WhatsappConfigView = lazy(() => import('./components/WhatsappConfigView'));
import {
  canConfigureWhatsapp,
  canManageHospitalProfile,
  canViewAnalytics,
  canViewCampaigns,
  canViewLogs,
  canViewTemplates,
  getRoleLabel,
  isPlatformAdmin,
  isVerifiedHospitalUser,
} from './utils/roles';

function buildNavGroups(admin) {
  if (isPlatformAdmin(admin)) {
    return [
      {
        label: 'Platform Governance',
        items: [
          { id: 'platform_verification', label: 'Platform Overview', subtitle: 'Hospital usage, analytics & safety controls', icon: IconShield },
          { id: 'platform_templates', label: 'Template Library', subtitle: 'Publish reusable shared templates for hospitals', icon: IconFileText },
          { id: 'platform_audit_logs', label: 'Audit Logs', subtitle: 'Security events & governance trail', icon: IconList },
          { id: 'hospibot', label: 'HospiBot', subtitle: 'RAG operational assistant & docs', icon: IconMessageCircle },
        ],
      },
      {
        label: 'Legal & Policies',
        items: [
          { id: 'legal_terms', label: 'Terms of Service', subtitle: 'Draft terms for review', icon: IconBook },
          { id: 'legal_privacy', label: 'Privacy Policy', subtitle: 'Draft privacy policy', icon: IconBook },
          { id: 'legal_responsibility', label: 'Hospital Responsibility', subtitle: 'Draft accountability policy', icon: IconBook },
        ],
      },
      {
        label: 'Administration',
        items: [
          { id: 'settings', label: 'Settings', subtitle: 'Account & platform security', icon: IconSettings },
        ],
      },
    ];
  }

  if (!isVerifiedHospitalUser(admin)) {
    return [
      {
        label: 'Hospital Onboarding',
        items: [
          { id: 'onboarding_status', label: 'Application Status', subtitle: 'Track verification progress', icon: IconShield },
          { id: 'onboarding_profile', label: 'Hospital Profile', subtitle: 'Details, legal info & representative', icon: IconFileText },
          { id: 'onboarding_documents', label: 'Documents', subtitle: 'Private licence & certificate uploads', icon: IconList },
        ],
      },
      {
        label: 'Legal & Policies',
        items: [
          { id: 'legal_terms', label: 'Terms of Service', subtitle: 'Draft terms for review', icon: IconBook },
          { id: 'legal_privacy', label: 'Privacy Policy', subtitle: 'Draft privacy policy', icon: IconBook },
          { id: 'legal_responsibility', label: 'Hospital Responsibility', subtitle: 'Draft accountability policy', icon: IconBook },
        ],
      },
      {
        label: 'Account',
        items: [
          { id: 'settings', label: 'Settings', subtitle: 'Password & account details', icon: IconSettings },
        ],
      },
    ];
  }

  const role = admin?.role;
  const operationsItems = [
    { id: 'dashboard', label: 'Overview', subtitle: 'Hospital communication summary', icon: IconDashboard },
    { id: 'patients', label: 'Patient Contacts', subtitle: role === 'staff' ? 'Add, update & WhatsApp status' : 'Directory, WhatsApp status & CSV imports', icon: IconUsers },
    { id: 'segments', label: 'Tags & Segments', subtitle: 'Reusable hospital-scoped audiences', icon: IconList },
  ];
  if (canViewTemplates(role)) {
    operationsItems.push({ id: 'templates', label: 'Message Templates', subtitle: 'WhatsApp-compatible approved templates', icon: IconFileText });
  }
  if (canViewCampaigns(role)) {
    operationsItems.push({ id: 'campaigns', label: 'Campaigns', subtitle: 'Approval, scheduling & dispatch queue', icon: IconSend });
  }

  const groups = [{ label: 'Operations', items: operationsItems }];

  const insightItems = [];
  if (canViewAnalytics(role)) {
    insightItems.push({ id: 'analytics', label: 'Analytics & Reports', subtitle: 'Delivery, read & consent performance', icon: IconChart });
  }
  if (canViewLogs(role)) {
    insightItems.push({ id: 'logs', label: 'Delivery Logs', subtitle: 'Outbound attempts, webhooks & opt-outs', icon: IconList });
  }
  if (insightItems.length > 0) {
    groups.push({ label: 'Insights & Logs', items: insightItems });
  }

  groups.push({
    label: 'Assistant',
    items: [
      { id: 'hospibot', label: 'HospiBot', subtitle: 'RAG operational assistant & docs', icon: IconMessageCircle },
    ],
  });

  const adminItems = [];
  if (canManageHospitalProfile(role)) {
    adminItems.push({ id: 'onboarding_status', label: 'Hospital Profile', subtitle: 'Profile, documents & setup checklist', icon: IconShield });
  }
  if (canConfigureWhatsapp(role)) {
    adminItems.push({ id: 'whatsapp_config', label: 'WhatsApp Setup', subtitle: 'Encrypted hospital Cloud API config', icon: IconMessageCircle });
  }
  adminItems.push({
    id: 'settings',
    label: role === 'admin' ? 'Staff & Settings' : 'Settings',
    subtitle: role === 'admin' ? 'Team roles & account security' : 'Password & account security',
    icon: IconSettings,
  });
  groups.push({ label: role === 'admin' ? 'Hospital & Staff' : 'Account', items: adminItems });

  return groups;
}

function getInitialTab(user) {
  if (isPlatformAdmin(user)) return 'platform_verification';
  if (!isVerifiedHospitalUser(user)) return 'onboarding_status';
  return 'dashboard';
}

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
  const [waStatus, setWaStatus] = useState(null);
  const [sessionNotice, setSessionNotice] = useState('');
  const [onboardingNotice, setOnboardingNotice] = useState('');
  const [publicLegalDoc, setPublicLegalDoc] = useState('');
  const [platformInfo, setPlatformInfo] = useState({
    demo_mode: false,
    simulated_whatsapp: false,
    local_email_preview_enabled: false,
    environment: 'development',
  });
  const [emailPreviewOpen, setEmailPreviewOpen] = useState(false);
  const [tokenRoute, setTokenRoute] = useState(() => {
    const path = window.location.pathname;
    const params = new URLSearchParams(window.location.search);
    if (path === '/verify-email') return { mode: 'verify-email', token: params.get('token') || '' };
    if (path === '/reset-password') return { mode: 'reset-password', token: params.get('token') || '' };
    return null;
  });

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
        const [status, info] = await Promise.all([
          api.getAuthStatus(),
          api.getInfo().catch(() => null),
        ]);
        setInitialized(Boolean(status.initialized));
        if (info) {
          setPlatformInfo({
            demo_mode: Boolean(info.demo_mode),
            simulated_whatsapp: Boolean(info.simulated_whatsapp),
            local_email_preview_enabled: Boolean(info.local_email_preview_enabled),
            environment: info.environment || 'development',
          });
        }

        if (getStoredToken()) {
          try {
            const me = await api.getMe();
            setAdmin(me.admin);
            setActiveTab(getInitialTab(me.admin));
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
    if (!admin || isPlatformAdmin(admin)) {
      setWaStatus(null);
      return;
    }
    api
      .getWhatsappStatus()
      .then((res) => setWaStatus(res.connection_status || (res.configured ? 'verification_required' : 'not_configured')))
      .catch(() => setWaStatus('not_configured'));
  }, [admin]);

  function handleAuthenticated(token, adminUser, emailNotice = '', rememberMe = true) {
    setStoredToken(token, rememberMe);
    setAdmin(adminUser);
    setInitialized(true);
    setSessionNotice('');
    setOnboardingNotice(emailNotice || '');
    setPublicLegalDoc('');
    setActiveTab(getInitialTab(adminUser));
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
    setOnboardingNotice('');
    setSessionNotice(typeof notice === 'string' ? notice : '');
  }

  async function refreshAdmin(redirectTab = false) {
    if (!getStoredToken()) return;
    try {
      const me = await api.getMe();
      setAdmin(me.admin);
      if (redirectTab) {
        setActiveTab(getInitialTab(me.admin));
      }
    } catch {
      // Leave unauthorizedHandler to clear session if 401
    }
  }

  function handleSelectTab(tabId) {
    setActiveTab(tabId);
    setSidebarOpen(false);
  }

  if (booting) {
    return (
      <div className="auth-main" style={{ minHeight: '100vh' }}>
        <div className="card" style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '18px 24px' }} role="status" aria-live="polite">
          <BrandLogo size={32} variant="mark" />
          <span className="muted" style={{ fontSize: 13.5 }}>Loading HospiVexa workspace…</span>
        </div>
      </div>
    );
  }

  if (tokenRoute) {
    const hasSession = Boolean(getStoredToken());
    return (
      <TokenActionView
        mode={tokenRoute.mode}
        token={tokenRoute.token}
        isAuthenticated={hasSession}
        onVerified={() => {
          if (tokenRoute.mode === 'verify-email') {
            refreshAdmin(false);
          }
        }}
        onDone={async () => {
          window.history.replaceState({}, '', '/');
          if (getStoredToken()) {
            await refreshAdmin(true);
          }
          setTokenRoute(null);
        }}
      />
    );
  }

  if (!admin) {
    return (
      <>
        {(platformInfo.demo_mode || platformInfo.simulated_whatsapp) && (
          <div
            role="status"
            style={{
              background: '#F4EDE3',
              borderBottom: '1px solid #DFCBB0',
              color: '#6C4A22',
              padding: '7px 16px',
              fontSize: 12.5,
              textAlign: 'center',
              fontWeight: 500,
            }}
          >
            DEMO ENVIRONMENT — Fictional sample data only. WhatsApp dispatch is simulated and Meta API is not called.
          </div>
        )}
        {publicLegalDoc && (
          <LegalPageView
            documentType={publicLegalDoc}
            standalone
            onBack={() => setPublicLegalDoc('')}
          />
        )}
        <div style={{ display: publicLegalDoc ? 'none' : 'contents' }}>
          <LoginView
            initialized={initialized}
            onAuthenticated={handleAuthenticated}
            onOpenLegal={(docType) => setPublicLegalDoc(docType)}
            localEmailPreviewEnabled={platformInfo.local_email_preview_enabled}
            onOpenEmailPreview={() => setEmailPreviewOpen(true)}
            sessionNotice={sessionNotice}
          />
        </div>
        {emailPreviewOpen && platformInfo.local_email_preview_enabled && (
          <LocalEmailPreviewModal onClose={() => setEmailPreviewOpen(false)} />
        )}
      </>
    );
  }

  const navGroups = buildNavGroups(admin);
  const allNavItems = navGroups.flatMap((g) => g.items);
  const currentNav = allNavItems.find((n) => n.id === activeTab) || allNavItems[0];
  const platformUser = isPlatformAdmin(admin);
  const verifiedHospital = isVerifiedHospitalUser(admin);

  return (
    <div className="app-shell">
      <div
        className={`mobile-backdrop ${sidebarOpen ? 'open' : ''}`}
        onClick={() => setSidebarOpen(false)}
        aria-hidden="true"
      />

      <aside className={`sidebar ${sidebarOpen ? 'open' : ''}`} aria-label="Primary navigation">
        <div className="sidebar-brand" style={{ flexDirection: 'column', alignItems: 'flex-start', gap: 4 }}>
          <BrandLogo size={32} variant="horizontal" />
          <div className="brand-tagline" style={{ paddingLeft: 2 }}>
            {platformUser ? 'Platform Administration' : admin.hospital_name || 'Hospital Workspace'}
          </div>
        </div>

        <nav>
          {navGroups.map((group) => (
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
              <h1 className="topbar-title">{currentNav?.label || 'HospiVexa'}</h1>
            </div>
            <span className="topbar-subtitle">· {currentNav?.subtitle || ''}</span>
          </div>

          <div className="topbar-right">
            {platformInfo.local_email_preview_enabled && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setEmailPreviewOpen(true)}
                title="LOCAL EMAIL PREVIEW (dev/demo only — disabled in production)"
              >
                Local Emails
              </button>
            )}
            {(platformInfo.demo_mode || platformInfo.simulated_whatsapp) && (
              <span
                className="badge badge-ochre"
                title="Simulated WhatsApp dispatch active — Meta API is NOT called"
                style={{ fontWeight: 600, letterSpacing: '0.03em' }}
              >
                DEMO MODE
              </span>
            )}
            {platformUser ? (
              <span className="status-pill">
                <span className="status-dot online" />
                Platform Admin
              </span>
            ) : !verifiedHospital ? (
              <span className="status-pill">
                <span className="status-dot pending" />
                {admin.hospital_verification_status === 'suspended' || admin.hospital_verification_status === 'rejected'
                  ? admin.hospital_verification_status
                  : !admin.email_verified
                  ? 'Verify Email'
                  : 'Setup Incomplete'}
              </span>
            ) : (
              <span className="status-pill" title="Meta WhatsApp Business Cloud API status">
                <span
                  className={`status-dot ${
                    waStatus === null
                      ? ''
                      : waStatus === 'connected'
                      ? 'online'
                      : 'pending'
                  }`}
                />
                {waStatus === null
                  ? 'Checking API'
                  : waStatus === 'connected'
                  ? 'WhatsApp Connected'
                  : waStatus === 'verification_required'
                  ? 'Verification Required'
                  : waStatus === 'token_invalid'
                  ? 'Token Invalid'
                  : waStatus === 'connection_failed'
                  ? 'Connection Failed'
                  : 'WhatsApp Pending Setup'}
              </span>
            )}
          </div>
        </header>

        <main className="content">
          {(platformInfo.demo_mode || platformInfo.simulated_whatsapp) && (
            <div
              role="status"
              style={{
                background: '#F4EDE3',
                border: '1px solid #DFCBB0',
                color: '#6C4A22',
                borderRadius: 6,
                padding: '9px 14px',
                fontSize: 12.5,
                marginBottom: 16,
              }}
            >
              <strong>DEMO MODE:</strong> Showing fictional college demonstration data. Outbound WhatsApp sends are recorded strictly as <code>simulated</code> — the real Meta Cloud API is never called.
            </div>
          )}
          <Suspense fallback={<div className="card muted" role="status" aria-live="polite">Loading view…</div>}>
            {activeTab === 'platform_verification' && platformUser && <PlatformAdminView />}
            {activeTab === 'platform_templates' && platformUser && <PlatformTemplateLibraryView />}
            {activeTab === 'platform_audit_logs' && platformUser && <PlatformAuditLogsView />}
            {activeTab === 'dashboard' && verifiedHospital && <DashboardView onNavigate={handleSelectTab} />}
            {activeTab === 'patients' && verifiedHospital && <PatientsView admin={admin} />}
            {activeTab === 'segments' && verifiedHospital && <SegmentsView admin={admin} />}
            {activeTab === 'templates' && verifiedHospital && canViewTemplates(admin.role) && <TemplatesView admin={admin} />}
            {activeTab === 'campaigns' && verifiedHospital && canViewCampaigns(admin.role) && <CampaignsView admin={admin} />}
            {activeTab === 'whatsapp_config' && verifiedHospital && canConfigureWhatsapp(admin.role) && (
              <WhatsappConfigView
                admin={admin}
                onStatusChange={(next) => setWaStatus(next?.connection_status || 'not_configured')}
              />
            )}
            {activeTab === 'analytics' && verifiedHospital && canViewAnalytics(admin.role) && <AnalyticsView />}
            {activeTab === 'logs' && verifiedHospital && canViewLogs(admin.role) && <LogsView />}
            {activeTab === 'hospibot' && (verifiedHospital || platformUser) && <HospiBotPlaceholderView />}
            {(activeTab === 'onboarding_status' ||
              activeTab === 'onboarding_profile' ||
              activeTab === 'onboarding_documents') && !platformUser && (
              <HospitalOnboardingView
                admin={admin}
                emailNotice={onboardingNotice}
                localEmailPreviewEnabled={platformInfo.local_email_preview_enabled}
                onOpenEmailPreview={() => setEmailPreviewOpen(true)}
                onRefreshUser={() => refreshAdmin(true)}
                onEnterDashboard={() => handleSelectTab('dashboard')}
                initialSection={
                  activeTab === 'onboarding_profile'
                    ? 'profile'
                    : activeTab === 'onboarding_documents'
                    ? 'documents'
                    : 'status'
                }
              />
            )}
            {activeTab === 'legal_terms' && <LegalPageView documentType="terms_of_service" />}
            {activeTab === 'legal_privacy' && <LegalPageView documentType="privacy_policy" />}
            {activeTab === 'legal_responsibility' && <LegalPageView documentType="hospital_responsibility_policy" />}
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
          </Suspense>

          <footer style={{ marginTop: 24, paddingTop: 14, borderTop: '1px solid var(--border-subtle)', display: 'flex', gap: 16, flexWrap: 'wrap', fontSize: 12, color: 'var(--text-muted)' }}>
            <span>HospiVexa — Connecting Hospitals, Caring for Patients.</span>
            <button type="button" onClick={() => setPublicLegalDoc('terms_of_service')} style={{ background: 'none', border: 'none', padding: 0, color: 'var(--text-muted)', textDecoration: 'underline', cursor: 'pointer', fontSize: 12 }}>
              Terms of Service
            </button>
            <button type="button" onClick={() => setPublicLegalDoc('privacy_policy')} style={{ background: 'none', border: 'none', padding: 0, color: 'var(--text-muted)', textDecoration: 'underline', cursor: 'pointer', fontSize: 12 }}>
              Privacy Policy
            </button>
            <button type="button" onClick={() => setPublicLegalDoc('hospital_responsibility_policy')} style={{ background: 'none', border: 'none', padding: 0, color: 'var(--text-muted)', textDecoration: 'underline', cursor: 'pointer', fontSize: 12 }}>
              Hospital Responsibility Policy
            </button>
          </footer>
        </main>
      </div>
      {emailPreviewOpen && platformInfo.local_email_preview_enabled && (
        <LocalEmailPreviewModal onClose={() => setEmailPreviewOpen(false)} />
      )}
      {admin && (verifiedHospital || platformUser) && (
        <Suspense fallback={null}>
          <HospiBotWidget />
        </Suspense>
      )}
    </div>
  );
}
