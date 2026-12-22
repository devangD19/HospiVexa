import { useEffect, useState } from 'react';
import { api } from '../api/client';
import {
  assignableRolesFor,
  getRoleLabel,
  isAdminRole,
} from '../utils/roles';
import { IconAlert, IconCheckCircle } from './Icons';

export default function SettingsView({ admin, onSessionRevoked }) {
  const [waStatus, setWaStatus] = useState(null);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');

  const [team, setTeam] = useState([]);
  const [showInvite, setShowInvite] = useState(false);
  const [newFullName, setNewFullName] = useState('');
  const [newEmail, setNewEmail] = useState('');
  const [newMobile, setNewMobile] = useState('');
  const [newAccountPassword, setNewAccountPassword] = useState('');
  const [newRole, setNewRole] = useState('staff');
  const [editingMemberId, setEditingMemberId] = useState(null);
  const [editFullName, setEditFullName] = useState('');
  const [editMobile, setEditMobile] = useState('');

  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const canManageTeam = isAdminRole(admin?.role);
  const assignableRoles = assignableRolesFor(admin?.role);

  async function loadTeam() {
    if (!canManageTeam) return;
    try {
      const res = await api.getAdmins();
      setTeam(res.admins || []);
    } catch (err) {
      setError(err.message);
    }
  }

  useEffect(() => {
    api.getWhatsappStatus().then(setWaStatus).catch((err) => setError(err.message));
    loadTeam();
  }, [canManageTeam]);

  async function handlePasswordChange(e) {
    e.preventDefault();
    setError('');
    setNotice('');
    try {
      const res = await api.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword('');
      setNewPassword('');
      if (res.sessions_revoked && onSessionRevoked) {
        onSessionRevoked(res.message);
        return;
      }
      setNotice(res.message);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleCreateUser(e) {
    e.preventDefault();
    setError('');
    setNotice('');
    try {
      const res = await api.register({
        full_name: newFullName,
        email: newEmail,
        mobile_number: newMobile.trim() || undefined,
        password: newAccountPassword,
        role: newRole,
      });
      setNotice(`Account created for ${res.admin.email} (${getRoleLabel(res.admin.role)}).`);
      setNewFullName('');
      setNewEmail('');
      setNewMobile('');
      setNewAccountPassword('');
      setNewRole('staff');
      setShowInvite(false);
      loadTeam();
    } catch (err) {
      setError(err.message);
    }
  }

  function startEditMember(member) {
    setEditingMemberId(member.id);
    setEditFullName(member.full_name || '');
    setEditMobile(member.mobile_number || '');
  }

  async function handleSaveMemberDetails(member) {
    setError('');
    setNotice('');
    try {
      await api.updateAdmin(member.id, {
        full_name: editFullName.trim(),
        mobile_number: editMobile.trim(),
      });
      setNotice(`Updated details for ${member.email}.`);
      setEditingMemberId(null);
      loadTeam();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleRoleChange(member, nextRole) {
    setError('');
    setNotice('');
    try {
      await api.updateAdmin(member.id, { role: nextRole });
      setNotice(`Updated role for ${member.email} to ${getRoleLabel(nextRole)}.`);
      loadTeam();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleToggleActive(member) {
    const nextState = !member.is_active;
    const actionLabel = nextState ? 'reactivate' : 'deactivate';
    if (!window.confirm(`Are you sure you want to ${actionLabel} "${member.email}"?`)) {
      return;
    }
    setError('');
    setNotice('');
    try {
      await api.updateAdmin(member.id, { is_active: nextState });
      setNotice(`${member.email} ${nextState ? 'reactivated' : 'deactivated'}.`);
      loadTeam();
    } catch (err) {
      setError(err.message);
    }
  }

  function canEditMember(member) {
    if (member.id === admin?.id) return false;
    if (admin?.role === 'super_admin') return true;
    if (admin?.role === 'admin') {
      return member.role === 'campaign_manager' || member.role === 'staff';
    }
    return false;
  }

  const envRows = waStatus
    ? [
        ['WHATSAPP_PHONE_NUMBER_ID', waStatus.has_phone_number_id, 'Sender phone number ID from Meta Developer App'],
        ['WHATSAPP_BUSINESS_ACCOUNT_ID', waStatus.has_business_account_id, 'Required to sync approved templates from Meta'],
        ['WHATSAPP_ACCESS_TOKEN', waStatus.has_access_token, 'System user permanent token for Cloud API'],
        ['WHATSAPP_WEBHOOK_VERIFY_TOKEN', waStatus.has_webhook_verify_token, 'Shared token for GET /api/webhooks/whatsapp verification'],
        ['WHATSAPP_APP_SECRET', waStatus.has_app_secret, 'Required for fail-closed HMAC-SHA256 webhook verification'],
      ]
    : [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div className="page-intro">
        <div>
          <h2>Settings</h2>
          <p>Review WhatsApp Cloud API readiness, team roles, and your account security.</p>
        </div>
      </div>

      {error && (
        <div className="alert alert-error">
          <IconAlert size={16} />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="alert alert-success">
          <IconCheckCircle size={16} />
          <span>{notice}</span>
        </div>
      )}

      {canManageTeam && (
      <section className="card card-flush">
        <div className="card-header">
          <div>
            <h3 className="card-title">Meta WhatsApp Cloud API Readiness</h3>
            <p className="card-desc">
              Credentials stay strictly in <code>backend/.env</code> and are never exposed to the browser.
            </p>
          </div>
          {waStatus && (
            <span className={`badge ${waStatus.configured ? 'badge-sage' : 'badge-ochre'}`}>
              {waStatus.configured ? 'Configured' : 'Pending Setup'}
            </span>
          )}
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Environment Variable</th>
                <th>Status</th>
                <th>Purpose</th>
              </tr>
            </thead>
            <tbody>
              {!waStatus ? (
                <tr>
                  <td colSpan={3} className="table-empty">Loading integration status…</td>
                </tr>
              ) : (
                envRows.map(([name, isSet, purpose]) => (
                  <tr key={name}>
                    <td><code>{name}</code></td>
                    <td>
                      <span className={`badge ${isSet ? 'badge-sage' : 'badge-neutral'}`}>
                        {isSet ? 'Configured' : 'Missing'}
                      </span>
                    </td>
                    <td className="muted">{purpose}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
      )}

      {canManageTeam && (
        <section className="card card-flush">
          <div className="card-header">
            <div>
              <h3 className="card-title">Team &amp; Role Access ({team.length})</h3>
              <p className="card-desc">
                {admin?.role === 'super_admin'
                  ? 'Platform Admins can create and manage platform administrator accounts.'
                  : 'Hospital Admins can create and manage Campaign Manager and Hospital Staff accounts within this hospital.'}
              </p>
            </div>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => setShowInvite((open) => !open)}
            >
              {showInvite ? 'Cancel' : 'Add Staff Account'}
            </button>
          </div>

          {showInvite && (
            <form
              onSubmit={handleCreateUser}
              style={{
                padding: '16px 20px',
                background: 'var(--bg-subtle)',
                borderBottom: '1px solid var(--border-subtle)',
              }}
            >
              <div className="form-grid">
                <div className="field">
                  <label htmlFor="teamFullName">Full Name *</label>
                  <input
                    id="teamFullName"
                    className="input"
                    required
                    value={newFullName}
                    onChange={(e) => setNewFullName(e.target.value)}
                    placeholder="Priya Nair"
                  />
                </div>
                <div className="field">
                  <label htmlFor="teamEmail">Work Email *</label>
                  <input
                    id="teamEmail"
                    className="input"
                    type="email"
                    required
                    value={newEmail}
                    onChange={(e) => setNewEmail(e.target.value)}
                    placeholder="staff@hospital.org"
                  />
                </div>
                <div className="field">
                  <label htmlFor="teamMobile">Mobile Number (Optional)</label>
                  <input
                    id="teamMobile"
                    className="input"
                    value={newMobile}
                    onChange={(e) => setNewMobile(e.target.value)}
                    placeholder="+919876543210"
                  />
                </div>
                <div className="field">
                  <label htmlFor="teamPassword">Initial Password *</label>
                  <input
                    id="teamPassword"
                    className="input"
                    type="password"
                    required
                    minLength={8}
                    value={newAccountPassword}
                    onChange={(e) => setNewAccountPassword(e.target.value)}
                    placeholder="Minimum 8 characters"
                  />
                </div>
                <div className="field">
                  <label htmlFor="teamRole">Role *</label>
                  <select
                    id="teamRole"
                    className="select"
                    value={newRole}
                    onChange={(e) => setNewRole(e.target.value)}
                  >
                    {assignableRoles.map((r) => (
                      <option key={r} value={r}>
                        {getRoleLabel(r)}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <button type="submit" className="btn btn-primary btn-sm">
                Create Account
              </button>
            </form>
          )}

          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {team.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="table-empty">No user accounts loaded.</td>
                  </tr>
                ) : (
                  team.map((member) => {
                    const editable = canEditMember(member);
                    const isEditing = editingMemberId === member.id;
                    return (
                      <tr key={member.id}>
                        <td className="cell-primary">
                          {isEditing ? (
                            <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                              <input
                                className="input"
                                style={{ padding: '4px 8px', fontSize: 12.5 }}
                                value={editFullName}
                                onChange={(e) => setEditFullName(e.target.value)}
                                placeholder="Full name"
                              />
                              <input
                                className="input"
                                style={{ padding: '4px 8px', fontSize: 12 }}
                                value={editMobile}
                                onChange={(e) => setEditMobile(e.target.value)}
                                placeholder="Mobile number"
                              />
                            </div>
                          ) : (
                            <>
                              <div>
                                {member.full_name}
                                {member.id === admin?.id && (
                                  <span className="muted" style={{ fontWeight: 400, marginLeft: 6 }}>(You)</span>
                                )}
                              </div>
                              {member.mobile_number && (
                                <div className="cell-secondary">{member.mobile_number}</div>
                              )}
                            </>
                          )}
                        </td>
                        <td>{member.email}</td>
                        <td>
                          {editable ? (
                            <select
                              className="select"
                              style={{ maxWidth: 185, padding: '4px 8px', fontSize: 12.5 }}
                              value={member.role}
                              onChange={(e) => handleRoleChange(member, e.target.value)}
                            >
                              {assignableRoles.map((r) => (
                                <option key={r} value={r}>
                                  {getRoleLabel(r)}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <span className="badge badge-slate">
                              {member.role_label || getRoleLabel(member.role)}
                            </span>
                          )}
                        </td>
                        <td>
                          <span className={`badge ${member.is_active ? 'badge-sage' : 'badge-terracotta'}`}>
                            {member.is_active ? 'Active' : 'Deactivated'}
                          </span>
                        </td>
                        <td>
                          {editable ? (
                            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                              {isEditing ? (
                                <>
                                  <button type="button" className="btn btn-primary btn-sm" onClick={() => handleSaveMemberDetails(member)}>
                                    Save
                                  </button>
                                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditingMemberId(null)}>
                                    Cancel
                                  </button>
                                </>
                              ) : (
                                <button type="button" className="btn btn-secondary btn-sm" onClick={() => startEditMember(member)}>
                                  Edit
                                </button>
                              )}
                              <button
                                type="button"
                                className={member.is_active ? 'btn btn-danger btn-sm' : 'btn btn-secondary btn-sm'}
                                onClick={() => handleToggleActive(member)}
                              >
                                {member.is_active ? 'Deactivate' : 'Reactivate'}
                              </button>
                            </div>
                          ) : (
                            <span className="muted">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="card">
        <div className="card-header" style={{ marginBottom: 14 }}>
          <div>
            <h3 className="card-title">Your Account &amp; Password</h3>
            <p className="card-desc">
              Signed in as <strong>{admin.full_name}</strong> ({admin.email}) · Role:{' '}
              <span className="badge badge-slate">{admin.role_label || getRoleLabel(admin.role)}</span>
            </p>
          </div>
        </div>

        <form onSubmit={handlePasswordChange} style={{ maxWidth: 400 }}>
          <div className="field">
            <label htmlFor="currentPassword">Current Password</label>
            <input
              id="currentPassword"
              className="input"
              type="password"
              required
              autoComplete="current-password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="newPassword">New Password</label>
            <input
              id="newPassword"
              className="input"
              type="password"
              required
              minLength={8}
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
            />
            <span className="field-hint">
              Minimum 8 characters. Updating your password revokes all active sessions.
            </span>
          </div>
          <button type="submit" className="btn btn-primary">
            Update Password
          </button>
        </form>
      </section>
    </div>
  );
}
