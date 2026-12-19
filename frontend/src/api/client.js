const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');
const TOKEN_KEY = 'hwc_admin_token';

let unauthorizedHandler = null;

export function setUnauthorizedHandler(fn) {
  unauthorizedHandler = fn;
}

export function getStoredToken() {
  return localStorage.getItem(TOKEN_KEY) || '';
}

export function setStoredToken(token) {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

async function request(path, options = {}) {
  const token = getStoredToken();
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (options.rawResponse) {
    if (!response.ok) {
      if (response.status === 401 && token && unauthorizedHandler) {
        unauthorizedHandler();
      }
      const errData = await response.json().catch(() => ({}));
      throw new Error(errData.error || `Request failed with status ${response.status}`);
    }
    return response;
  }

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (
      response.status === 401 &&
      token &&
      unauthorizedHandler &&
      !path.startsWith('/api/auth/login') &&
      !path.startsWith('/api/auth/register')
    ) {
      unauthorizedHandler();
    }
    const err = new Error(data.error || `Request failed (${response.status})`);
    err.status = response.status;
    err.details = data.details;
    throw err;
  }
  return data;
}

export const api = {
  getHealth: () => request('/health'),
  getInfo: () => request('/api/info'),
  getAuthStatus: () => request('/api/auth/status'),
  register: (payload) => request('/api/auth/register', { method: 'POST', body: JSON.stringify(payload) }),
  registerHospital: (payload) =>
    request('/api/hospitals/register', { method: 'POST', body: JSON.stringify(payload) }),
  verifyEmail: (token) =>
    request('/api/auth/verify-email', { method: 'POST', body: JSON.stringify({ token }) }),
  resendVerification: () => request('/api/auth/resend-verification', { method: 'POST' }),
  login: (payload) => request('/api/auth/login', { method: 'POST', body: JSON.stringify(payload) }),
  forgotPassword: (email) =>
    request('/api/auth/forgot-password', { method: 'POST', body: JSON.stringify({ email }) }),
  resetPassword: (payload) =>
    request('/api/auth/reset-password', { method: 'POST', body: JSON.stringify(payload) }),
  logout: () => request('/api/auth/logout', { method: 'POST' }),
  getMe: () => request('/api/auth/me'),
  changePassword: (payload) =>
    request('/api/auth/change-password', { method: 'POST', body: JSON.stringify(payload) }),
  getAdmins: () => request('/api/auth/admins'),
  updateAdmin: (id, payload) =>
    request(`/api/auth/admins/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),

  // Hospital Onboarding
  getMyHospital: () => request('/api/hospitals/me'),
  saveHospitalProfile: (payload) =>
    request('/api/hospitals/profile', { method: 'PUT', body: JSON.stringify(payload) }),
  uploadHospitalDocument: (documentType, file) => {
    const fd = new FormData();
    fd.append('document_type', documentType);
    fd.append('file', file);
    return request('/api/hospitals/documents', { method: 'POST', body: fd });
  },
  downloadOwnDocument: (docId) =>
    request(`/api/hospitals/documents/${docId}/download`, { rawResponse: true }),

  // Platform Admin Verification
  getPlatformHospitals: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/platform/hospitals${query ? `?${query}` : ''}`);
  },
  getPlatformHospital: (id) => request(`/api/platform/hospitals/${id}`),
  updateHospitalStatus: (id, payload) =>
    request(`/api/platform/hospitals/${id}/status`, { method: 'PATCH', body: JSON.stringify(payload) }),
  downloadPlatformDocument: (hospitalId, docId) =>
    request(`/api/platform/hospitals/${hospitalId}/documents/${docId}/download`, { rawResponse: true }),

  // Legal Documents
  getLegalDocuments: () => request('/api/legal/documents'),
  getLegalDocument: (docType) => request(`/api/legal/documents/${docType}`),
  acceptLegalDocument: (documentType) =>
    request('/api/legal/accept', { method: 'POST', body: JSON.stringify({ document_type: documentType }) }),
  getMyLegalAcceptances: () => request('/api/legal/acceptances'),

  getPatients: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/patients${query ? `?${query}` : ''}`);
  },
  createPatient: (payload) =>
    request('/api/patients', { method: 'POST', body: JSON.stringify(payload) }),
  updatePatient: (id, payload) =>
    request(`/api/patients/${id}`, { method: 'PUT', body: JSON.stringify(payload) }),
  updatePatientConsent: (id, payload) =>
    request(`/api/patients/${id}/consent`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deletePatient: (id) => request(`/api/patients/${id}`, { method: 'DELETE' }),
  importPatientsCsv: (file, duplicateMode = 'skip') => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('duplicate_mode', duplicateMode);
    return request('/api/patients/import-csv', { method: 'POST', body: formData });
  },
  downloadCsvTemplate: () => request('/api/patients/csv-template', { rawResponse: true }),

  getTemplates: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/templates${query ? `?${query}` : ''}`);
  },
  createTemplate: (payload) =>
    request('/api/templates', { method: 'POST', body: JSON.stringify(payload) }),
  updateTemplate: (id, payload) =>
    request(`/api/templates/${id}`, { method: 'PUT', body: JSON.stringify(payload) }),
  deleteTemplate: (id) => request(`/api/templates/${id}`, { method: 'DELETE' }),
  previewTemplate: (id, variables) =>
    request(`/api/templates/${id}/preview`, {
      method: 'POST',
      body: JSON.stringify({ variables }),
    }),

  getWhatsappStatus: () => request('/api/whatsapp/status'),
  syncWhatsappTemplates: () => request('/api/whatsapp/sync-templates', { method: 'POST' }),

  getCampaigns: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/campaigns${query ? `?${query}` : ''}`);
  },
  getCampaign: (id) => request(`/api/campaigns/${id}`),
  createCampaign: (payload) =>
    request('/api/campaigns', { method: 'POST', body: JSON.stringify(payload) }),
  sendCampaign: (id) => request(`/api/campaigns/${id}/send`, { method: 'POST' }),
  cancelCampaign: (id) => request(`/api/campaigns/${id}/cancel`, { method: 'POST' }),
  deleteCampaign: (id) => request(`/api/campaigns/${id}`, { method: 'DELETE' }),
  runScheduledCampaigns: () => request('/api/campaigns/run-scheduled', { method: 'POST' }),

  getWebhookLogs: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/webhooks/logs${query ? `?${query}` : ''}`);
  },

  getAnalyticsOverview: () => request('/api/analytics/overview'),
  getCampaignAnalytics: (id) => request(`/api/analytics/campaigns/${id}`),
  downloadCampaignReport: (id) =>
    request(`/api/analytics/campaigns/${id}/export`, { rawResponse: true }),
};
