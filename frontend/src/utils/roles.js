export const ROLE_LABELS = {
  super_admin: 'Super Admin',
  admin: 'Hospital Admin',
  campaign_manager: 'Campaign Manager',
  staff: 'Viewer / Staff',
};

export function getRoleLabel(role) {
  return ROLE_LABELS[role] || role || 'Viewer / Staff';
}

export function isAdminRole(role) {
  return role === 'super_admin' || role === 'admin';
}

export function canEditPatients(role) {
  return role === 'super_admin' || role === 'admin' || role === 'campaign_manager';
}

export function canEditTemplates(role) {
  return role === 'super_admin' || role === 'admin' || role === 'campaign_manager';
}

export function canManageCampaigns(role) {
  return role === 'super_admin' || role === 'admin' || role === 'campaign_manager';
}

export function canManageOptIn(role) {
  return isAdminRole(role);
}

export function canApproveTemplates(role) {
  return isAdminRole(role);
}

export function canDeleteRecords(role) {
  return isAdminRole(role);
}

export function assignableRolesFor(actorRole) {
  if (actorRole === 'super_admin') {
    return ['super_admin', 'admin', 'campaign_manager', 'staff'];
  }
  if (actorRole === 'admin') {
    return ['campaign_manager', 'staff'];
  }
  return [];
}
