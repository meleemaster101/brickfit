import React, { useEffect, useState } from 'react';
import {
  Ban,
  Copy,
  LogOut,
  Plus,
  RefreshCw,
  Shield,
  Trash2,
  UserCheck,
  UserX,
} from 'lucide-react';
import type { AdminUserRecord, AuditEntry, InviteRecord } from '../types';
import {
  createInvite,
  deleteUser,
  fetchAdminOverview,
  retryLdrawDownload,
  revokeInvite,
  revokeUserSessions,
  toggleUserActive,
} from '../api';

interface AdminUsersViewProps {
  currentUserId: number;
  onToast: (msg: string) => void;
}

export const AdminUsersView: React.FC<AdminUsersViewProps> = ({ currentUserId, onToast }) => {
  const [users, setUsers] = useState<AdminUserRecord[]>([]);
  const [invites, setInvites] = useState<InviteRecord[]>([]);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [ldrawState, setLdrawState] = useState<{ ldraw_status?: string; download_pct?: number; ldraw_error?: string | null; parts_count: number }>({ parts_count: 0 });
  const [loading, setLoading] = useState(true);

  const [role, setRole] = useState<'user' | 'admin'>('user');
  const [label, setLabel] = useState('');
  const [hours, setHours] = useState(24);
  const [newInviteToken, setNewInviteToken] = useState<string | null>(null);

  const refresh = async () => {
    setLoading(true);
    try {
      const d = await fetchAdminOverview();
      setUsers(d.users);
      setInvites(d.invites);
      setAudit(d.audit_log);
      setLdrawState(d.ldraw);
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Failed to load admin panel');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleCreateInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await createInvite({ role, label, expires_hours: hours });
      setNewInviteToken(res.invite_token);
      setLabel('');
      onToast(`Created ${role} invite`);
      await refresh();
    } catch (err) {
      onToast(err instanceof Error ? err.message : 'Failed to create invite');
    }
  };

  const fullInviteUrl = newInviteToken ? `${window.location.origin}/?invite=${newInviteToken}` : '';

  const copy = (text: string, msg: string) => {
    navigator.clipboard?.writeText(text).then(
      () => onToast(msg),
      () => onToast('Copy failed')
    );
  };

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="flex-between" style={{ flexWrap: 'wrap', gap: 12 }}>
        <div>
          <div className="flex-row" style={{ gap: 8 }}>
            <Shield size={24} color="#4F46E5" />
            <h1>Users &amp; Invites</h1>
          </div>
          <p className="muted small">
            Invite-only access control with mandatory TOTP 2FA, session revocation, and security audit logging.
          </p>
        </div>
        <button type="button" className="btn btn-plain btn-sm" onClick={refresh} disabled={loading}>
          <RefreshCw size={14} />
          Refresh
        </button>
      </div>

      {/* LDraw Library Status Alert if not ready */}
      {ldrawState.ldraw_status && ldrawState.ldraw_status !== 'ready' && (
        <div className="card" style={{ padding: 14, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
          <div>
            <strong>LDraw Library status: {ldrawState.ldraw_status}</strong> ({ldrawState.download_pct ?? 0}%)
            {ldrawState.ldraw_error && <div className="xs" style={{ color: 'var(--error)' }}>{ldrawState.ldraw_error}</div>}
          </div>
          {ldrawState.ldraw_status === 'error' && (
            <button
              type="button"
              className="btn btn-studs btn-sm"
              onClick={async () => {
                await retryLdrawDownload();
                onToast('Retrying LDraw library download…');
                await refresh();
              }}
            >
              Retry download
            </button>
          )}
        </div>
      )}

      {/* Create Invite */}
      <form className="card" style={{ padding: 18 }} onSubmit={handleCreateInvite}>
        <h3 style={{ marginBottom: 12 }}>Create single-use invite link</h3>
        <div className="flex-row" style={{ flexWrap: 'wrap', gap: 10 }}>
          <input
            className="input"
            style={{ flex: 1, minWidth: 200 }}
            placeholder="Note / recipient (e.g. Alex laptop)"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
          <select className="select" style={{ width: 120 }} value={role} onChange={(e) => setRole(e.target.value as 'user' | 'admin')}>
            <option value="user">User</option>
            <option value="admin">Admin</option>
          </select>
          <select className="select" style={{ width: 135 }} value={hours} onChange={(e) => setHours(Number(e.target.value))}>
            <option value={6}>6 hours</option>
            <option value={24}>24 hours</option>
            <option value={72}>3 days</option>
            <option value={168}>7 days</option>
          </select>
          <button type="submit" className="btn btn-studs btn-sm">
            <Plus size={15} />
            Generate invite
          </button>
        </div>

        {newInviteToken && (
          <div className="card-soft" style={{ marginTop: 14, padding: 12 }}>
            <div className="xs" style={{ fontWeight: 800, color: 'var(--brand-deep)', marginBottom: 6 }}>
              Shown once — send this private link to your invitee:
            </div>
            <div className="flex-row" style={{ gap: 8, flexWrap: 'wrap' }}>
              <code className="mono xs" style={{ flex: 1, minWidth: 220, background: '#fff', padding: '7px 10px', borderRadius: 7, border: '1px solid var(--line)', wordBreak: 'break-all' }}>
                {fullInviteUrl}
              </code>
              <button type="button" className="btn btn-plain btn-sm" onClick={() => copy(fullInviteUrl, 'invite link')}>
                <Copy size={13} />
                Copy link
              </button>
              <button type="button" className="btn btn-plain btn-sm" onClick={() => copy(newInviteToken, 'invite token')}>
                Token only
              </button>
            </div>
          </div>
        )}
      </form>

      {/* Users Table */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div style={{ padding: '14px 18px', borderBottom: '1px solid var(--line)' }}>
          <h3>Users ({users.length})</h3>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Username</th>
                <th>Role</th>
                <th>Status</th>
                <th>Sessions</th>
                <th>Recovery left</th>
                <th>Last login</th>
                <th style={{ textAlign: 'right' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id}>
                  <td><strong>{u.username}</strong> {u.id === currentUserId && <span className="xs muted">(you)</span>}</td>
                  <td><span className={`status-pill ${u.role === 'admin' ? 'status-violet' : 'status-neutral'}`}>{u.role}</span></td>
                  <td>
                    {u.locked ? (
                      <span className="status-pill status-unsupported">Locked</span>
                    ) : u.is_active ? (
                      <span className="status-pill status-printable">Active · 2FA</span>
                    ) : (
                      <span className="status-pill status-unsupported">Disabled</span>
                    )}
                  </td>
                  <td className="tabular">{u.active_sessions}</td>
                  <td className="tabular">{u.recovery_codes_left}/10</td>
                  <td className="xs muted">{u.last_login_at ? new Date(u.last_login_at * 1000).toLocaleString() : 'Never'}</td>
                  <td style={{ textAlign: 'right' }}>
                    <div className="flex-row" style={{ justifyContent: 'flex-end', gap: 6 }}>
                      <button
                        type="button"
                        className="btn btn-plain btn-sm"
                        title={u.is_active ? 'Disable & revoke sessions' : 'Enable user'}
                        onClick={async () => {
                          try {
                            await toggleUserActive(u.id);
                            onToast(`${u.is_active ? 'Disabled' : 'Enabled'} ${u.username}`);
                            await refresh();
                          } catch (e) {
                            onToast(e instanceof Error ? e.message : 'Action failed');
                          }
                        }}
                      >
                        {u.is_active ? <UserX size={13} /> : <UserCheck size={13} />}
                      </button>
                      <button
                        type="button"
                        className="btn btn-plain btn-sm"
                        title="Sign out all devices"
                        onClick={async () => {
                          try {
                            const n = await revokeUserSessions(u.id);
                            onToast(`Revoked ${n} session(s) for ${u.username}`);
                            await refresh();
                          } catch (e) {
                            onToast(e instanceof Error ? e.message : 'Action failed');
                          }
                        }}
                      >
                        <LogOut size={13} />
                      </button>
                      {u.id !== currentUserId && (
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          title="Delete user"
                          onClick={async () => {
                            try {
                              await deleteUser(u.id);
                              onToast(`Deleted ${u.username}`);
                              await refresh();
                            } catch (e) {
                              onToast(e instanceof Error ? e.message : 'Delete failed');
                            }
                          }}
                        >
                          <Trash2 size={13} />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Invites Table */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div style={{ padding: '14px 18px', borderBottom: '1px solid var(--line)' }}>
          <h3>Invites ({invites.length})</h3>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Label</th>
                <th>Role</th>
                <th>Status</th>
                <th>Expires</th>
                <th>Used by</th>
                <th style={{ textAlign: 'right' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {invites.length === 0 ? (
                <tr><td colSpan={6} className="muted small" style={{ textAlign: 'center', padding: 18 }}>No invites generated yet.</td></tr>
              ) : (
                invites.map((inv) => (
                  <tr key={inv.id}>
                    <td>{inv.label || <span className="muted">—</span>}</td>
                    <td><span className={`status-pill ${inv.role === 'admin' ? 'status-violet' : 'status-neutral'}`}>{inv.role}</span></td>
                    <td>
                      <span className={`status-pill ${inv.status === 'active' ? 'status-printable' : inv.status === 'used' ? 'status-similar' : 'status-unsupported'}`}>
                        {inv.status}
                      </span>
                    </td>
                    <td className="xs muted">{new Date(inv.expires_at * 1000).toLocaleString()}</td>
                    <td className="small">{inv.used_by || '—'}</td>
                    <td style={{ textAlign: 'right' }}>
                      {inv.status === 'active' && (
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          onClick={async () => {
                            await revokeInvite(inv.id);
                            onToast('Invite revoked');
                            await refresh();
                          }}
                        >
                          <Ban size={13} />
                          Revoke
                        </button>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Security Audit Log */}
      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        <div style={{ padding: '14px 18px', borderBottom: '1px solid var(--line)' }}>
          <h3>Security audit log</h3>
        </div>
        <div className="table-wrap" style={{ maxHeight: 320, overflowY: 'auto' }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Time</th>
                <th>Event</th>
                <th>Actor</th>
                <th>Target</th>
                <th>IP</th>
                <th>Detail</th>
              </tr>
            </thead>
            <tbody>
              {audit.map((a) => (
                <tr key={a.id}>
                  <td className="xs muted mono" style={{ whiteSpace: 'nowrap' }}>
                    {new Date(a.ts * 1000).toLocaleString()}
                  </td>
                  <td><code className="xs mono" style={{ fontWeight: 700 }}>{a.event}</code></td>
                  <td className="small">{a.actor_username || '—'}</td>
                  <td className="small">{a.target || '—'}</td>
                  <td className="xs mono muted">{a.ip_address || '—'}</td>
                  <td className="xs muted">{a.detail || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
