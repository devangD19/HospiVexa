const API_BASE = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');
const TOKEN_KEY = 'hwc_admin_token';

let unauthorizedHandler = null;

export function setUnauthorizedHandler(fn) {
  unauthorizedHandler = fn;
}

export function getStoredToken() {
  return localStorage.getItem(TOKEN_KEY) || sessionStorage.getItem(TOKEN_KEY) || '';
}

export function setStoredToken(token, rememberMe = true) {
  if (token) {
    if (rememberMe) {
      sessionStorage.removeItem(TOKEN_KEY);
      localStorage.setItem(TOKEN_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_KEY);
      sessionStorage.setItem(TOKEN_KEY, token);
    }
  } else {
    localStorage.removeItem(TOKEN_KEY);
    sessionStorage.removeItem(TOKEN_KEY);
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
  requestPasswordResetOtp: (email) =>
    request('/api/auth/forgot-password/request-otp', {
      method: 'POST',
      body: JSON.stringify({ email }),
    }),
  verifyPasswordResetOtp: (email, otp) =>
    request('/api/auth/forgot-password/verify-otp', {
      method: 'POST',
      body: JSON.stringify({ email, otp }),
    }),
  resetPasswordWithOtp: (payload) =>
    request('/api/auth/forgot-password/reset-password', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  resetPassword: (payload) =>
    request('/api/auth/reset-password', { method: 'POST', body: JSON.stringify(payload) }),
  getDevEmailPreviews: () => request('/api/auth/dev/email-previews'),
  deleteDevEmailPreview: (id) =>
    request(`/api/auth/dev/email-previews/${id}`, { method: 'DELETE' }),
  clearDevEmailPreviews: () =>
    request('/api/auth/dev/email-previews', { method: 'DELETE' }),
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
  getHospitalDocuments: () => request('/api/hospitals/documents'),
  uploadHospitalDocument: (documentType, file) => {
    const fd = new FormData();
    fd.append('document_type', documentType);
    fd.append('file', file);
    return request('/api/hospitals/documents', { method: 'POST', body: fd });
  },
  replaceHospitalDocument: (docId, documentType, file) => {
    const fd = new FormData();
    if (documentType) fd.append('document_type', documentType);
    fd.append('file', file);
    return request(`/api/hospitals/documents/${docId}`, { method: 'PUT', body: fd });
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
  getPlatformWhatsappHealth: () => request('/api/platform/whatsapp-health'),
  getPlatformAnalytics: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/platform/analytics${query ? `?${query}` : ''}`);
  },
  getPlatformAuditLogs: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/platform/audit-logs${query ? `?${query}` : ''}`);
  },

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
  getPatientTags: () => request('/api/patients/tags'),
  exportPatientsCsv: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/patients/export-csv${query ? `?${query}` : ''}`, { rawResponse: true });
  },
  importPatientsCsv: (file, duplicateMode = 'skip', columnMapping = null) => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('duplicate_mode', duplicateMode);
    if (columnMapping) {
      formData.append('column_mapping', JSON.stringify(columnMapping));
    }
    return request('/api/patients/import-csv', { method: 'POST', body: formData });
  },
  downloadCsvTemplate: () => request('/api/patients/csv-template', { rawResponse: true }),

  // Patient Segments
  getSegments: () => request('/api/segments'),
  previewSegment: (filterRules) =>
    request('/api/segments/preview', {
      method: 'POST',
      body: JSON.stringify({ filter_rules: filterRules }),
    }),
  createSegment: (payload) =>
    request('/api/segments', { method: 'POST', body: JSON.stringify(payload) }),
  updateSegment: (id, payload) =>
    request(`/api/segments/${id}`, { method: 'PUT', body: JSON.stringify(payload) }),
  deleteSegment: (id) => request(`/api/segments/${id}`, { method: 'DELETE' }),

  getTemplateCategories: () => request('/api/templates/categories'),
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
  duplicateTemplate: (id) =>
    request(`/api/templates/${id}/duplicate`, { method: 'POST' }),
  archiveTemplate: (id) =>
    request(`/api/templates/${id}/archive`, { method: 'POST' }),
  restoreTemplate: (id) =>
    request(`/api/templates/${id}/restore`, { method: 'POST' }),
  submitTemplateToMeta: (id) =>
    request(`/api/templates/${id}/submit-to-meta`, { method: 'POST' }),
  deleteTemplate: (id) => request(`/api/templates/${id}`, { method: 'DELETE' }),
  previewTemplate: (id, variables) =>
    request(`/api/templates/${id}/preview`, {
      method: 'POST',
      body: JSON.stringify({ variables }),
    }),

  // Central Platform Template Library (Platform Admin)
  getPlatformTemplateLibrary: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/platform/template-library${query ? `?${query}` : ''}`);
  },
  createPlatformTemplate: (payload) =>
    request('/api/platform/template-library', { method: 'POST', body: JSON.stringify(payload) }),
  updatePlatformTemplate: (id, payload) =>
    request(`/api/platform/template-library/${id}`, { method: 'PUT', body: JSON.stringify(payload) }),
  publishPlatformTemplate: (id, isPublished) =>
    request(`/api/platform/template-library/${id}/publish`, {
      method: 'PATCH',
      body: JSON.stringify({ is_published: isPublished }),
    }),
  archivePlatformTemplate: (id) =>
    request(`/api/platform/template-library/${id}/archive`, { method: 'POST' }),
  restorePlatformTemplate: (id) =>
    request(`/api/platform/template-library/${id}/restore`, { method: 'POST' }),

  // Hospital Template Library Browse & Copy
  getSharedTemplateLibrary: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/template-library${query ? `?${query}` : ''}`);
  },
  copySharedTemplate: (id, customName = '') =>
    request(`/api/template-library/${id}/copy`, {
      method: 'POST',
      body: JSON.stringify(customName ? { name: customName } : {}),
    }),

  getWhatsappStatus: () => request('/api/whatsapp/status'),
  getWhatsappConfig: () => request('/api/whatsapp/config'),
  saveWhatsappConfig: (payload) =>
    request('/api/whatsapp/config', { method: 'PUT', body: JSON.stringify(payload) }),
  deleteWhatsappConfig: () => request('/api/whatsapp/config', { method: 'DELETE' }),
  validateWhatsappConfig: () => request('/api/whatsapp/config/validate', { method: 'POST' }),
  sendWhatsappTestMessage: (payload) =>
    request('/api/whatsapp/config/test-message', { method: 'POST', body: JSON.stringify(payload) }),
  syncWhatsappTemplates: () => request('/api/whatsapp/sync-templates', { method: 'POST' }),

  getCampaigns: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/campaigns${query ? `?${query}` : ''}`);
  },
  getCampaign: (id) => request(`/api/campaigns/${id}`),
  previewCampaignAudience: (payload) =>
    request('/api/campaigns/preview-audience', { method: 'POST', body: JSON.stringify(payload) }),
  createCampaign: (payload) =>
    request('/api/campaigns', { method: 'POST', body: JSON.stringify(payload) }),
  updateCampaign: (id, payload) =>
    request(`/api/campaigns/${id}`, { method: 'PUT', body: JSON.stringify(payload) }),
  duplicateCampaign: (id) => request(`/api/campaigns/${id}/duplicate`, { method: 'POST' }),
  previewCampaign: (id) => request(`/api/campaigns/${id}/preview`),
  approveCampaign: (id) => request(`/api/campaigns/${id}/approve`, { method: 'POST' }),
  sendCampaign: (id) => request(`/api/campaigns/${id}/send`, { method: 'POST' }),
  pauseCampaign: (id) => request(`/api/campaigns/${id}/pause`, { method: 'POST' }),
  resumeCampaign: (id) => request(`/api/campaigns/${id}/resume`, { method: 'POST' }),
  cancelCampaign: (id) => request(`/api/campaigns/${id}/cancel`, { method: 'POST' }),
  retryCampaignFailed: (id, recipientIds = null) =>
    request(`/api/campaigns/${id}/retry-failed`, {
      method: 'POST',
      body: JSON.stringify(recipientIds ? { recipient_ids: recipientIds } : {}),
    }),
  archiveCampaign: (id) => request(`/api/campaigns/${id}/archive`, { method: 'POST' }),
  restoreCampaign: (id) => request(`/api/campaigns/${id}/restore`, { method: 'POST' }),
  deleteCampaign: (id) => request(`/api/campaigns/${id}`, { method: 'DELETE' }),
  runScheduledCampaigns: () => request('/api/campaigns/run-scheduled', { method: 'POST' }),

  getWebhookLogs: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/webhooks/logs${query ? `?${query}` : ''}`);
  },

  getAnalyticsOverview: (params = {}) => {
    const query = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)
    ).toString();
    return request(`/api/analytics/overview${query ? `?${query}` : ''}`);
  },
  getCampaignAnalytics: (id) => request(`/api/analytics/campaigns/${id}`),
  downloadCampaignReport: (id) =>
    request(`/api/analytics/campaigns/${id}/export`, { rawResponse: true }),

  // HospiBot RAG Assistant
  getHospiBotStatus: () => request('/api/hospibot/status'),
  sendHospiBotMessage: (message, conversationId = null) =>
    request('/api/hospibot/chat', {
      method: 'POST',
      body: JSON.stringify(
        conversationId ? { message, conversation_id: conversationId } : { message }
      ),
    }),
  getHospiBotConversations: () => request('/api/hospibot/conversations'),
  getHospiBotConversation: (id) => request(`/api/hospibot/conversations/${id}`),
  deleteHospiBotConversation: (id) =>
    request(`/api/hospibot/conversations/${id}`, { method: 'DELETE' }),
  getHospiBotKnowledge: () => request('/api/hospibot/knowledge'),
  addHospiBotKnowledge: (payload) =>
    request('/api/hospibot/knowledge', { method: 'POST', body: JSON.stringify(payload) }),
  deleteHospiBotKnowledge: (id) =>
    request(`/api/hospibot/knowledge/${id}`, { method: 'DELETE' }),
};
