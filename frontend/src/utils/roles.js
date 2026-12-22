export const ROLE_LABELS = {
  super_admin: 'Platform Admin',
  admin: 'Hospital Admin',
  campaign_manager: 'Campaign Manager',
  staff: 'Hospital Staff',
};

export function getRoleLabel(role) {
  return ROLE_LABELS[role] || role || 'Hospital Staff';
}

export function isPlatformAdmin(user) {
  return Boolean(user && user.role === 'super_admin' && !user.hospital_id);
}

export function isVerifiedHospitalUser(user) {
  return Boolean(
    user &&
      user.hospital_id &&
      user.email_verified &&
      user.hospital_is_active !== false &&
      user.hospital_verification_status !== 'suspended' &&
      user.hospital_verification_status !== 'rejected'
  );
}

export function isAdminRole(role) {
  return role === 'super_admin' || role === 'admin';
}

export function canEditPatients(role) {
  return role === 'admin' || role === 'campaign_manager' || role === 'staff';
}

export function canImportPatients(role) {
  return role === 'admin' || role === 'campaign_manager';
}

export function canManageOptIn(role) {
  return role === 'admin' || role === 'staff';
}

export function canViewTemplates(role) {
  return role === 'admin' || role === 'campaign_manager';
}

export function canEditTemplates(role) {
  return role === 'admin' || role === 'campaign_manager';
}

export function canViewCampaigns(role) {
  return role === 'admin' || role === 'campaign_manager';
}

export function canManageCampaigns(role) {
  return role === 'admin' || role === 'campaign_manager';
}

export function canViewAnalytics(role) {
  return role === 'admin' || role === 'campaign_manager';
}

export function canViewLogs(role) {
  return role === 'admin' || role === 'campaign_manager';
}

export function canConfigureWhatsapp(role) {
  return role === 'admin';
}

export function canManageHospitalProfile(role) {
  return role === 'admin';
}

export function canApproveTemplates(role) {
  return role === 'admin';
}

export function canDeleteRecords(role) {
  return role === 'admin';
}

export function assignableRolesFor(actorRole) {
  if (actorRole === 'super_admin') {
    return ['super_admin'];
  }
  if (actorRole === 'admin') {
    return ['campaign_manager', 'staff'];
  }
  return [];
}
