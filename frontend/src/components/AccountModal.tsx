import React, { useState } from 'react';
import { Copy, KeyRound, LogOut, ShieldCheck, X } from 'lucide-react';
import type { AuthUser } from '../types';
import { changePassword, logout, logoutAll, regenerateRecoveryCodes } from '../api';

interface AccountModalProps {
  user: AuthUser;
  onClose: () => void;
  onSignedOut: () => void;
  onToast: (msg: string) => void;
}

export const AccountModal: React.FC<AccountModalProps> = ({
  user,
  onClose,
  onSignedOut,
  onToast,
}) => {
  const [section, setSection] = useState<'overview' | 'password' | 'recovery'>('overview');
  const [curPw, setCurPw] = useState('');
  const [newPw, setNewPw] = useState('');
  const [totp, setTotp] = useState('');
  const [codes, setCodes] = useState<string[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handlePasswordChange = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await changePassword({ current_password: curPw, totp_code: totp, new_password: newPw });
      onToast('Password updated and other sessions revoked');
      setCurPw('');
      setNewPw('');
      setTotp('');
      setSection('overview');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to change password');
    } finally {
      setBusy(false);
    }
  };

  const handleRegen = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const next = await regenerateRecoveryCodes({ password: curPw, totp_code: totp });
      setCodes(next);
      setCurPw('');
      setTotp('');
      onToast('Generated 10 fresh recovery codes');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to regenerate codes');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-panel" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
        <div className="flex-between" style={{ marginBottom: 16 }}>
          <div className="flex-row" style={{ gap: 10 }}>
            <ShieldCheck size={20} color="#0B6B4A" />
            <div>
              <h2 style={{ fontSize: '1.2rem' }}>{user.username}</h2>
              <span className="xs muted">Role: {user.role} · TOTP 2FA enabled</span>
            </div>
          </div>
          <button type="button" className="btn btn-plain btn-sm" onClick={onClose}>
            <X size={15} />
          </button>
        </div>

        <div className="segmented" style={{ marginBottom: 16 }}>
          <button type="button" className={section === 'overview' ? 'active' : ''} onClick={() => { setSection('overview'); setError(null); }}>
            Sessions
          </button>
          <button type="button" className={section === 'password' ? 'active' : ''} onClick={() => { setSection('password'); setError(null); }}>
            Password
          </button>
          <button type="button" className={section === 'recovery' ? 'active' : ''} onClick={() => { setSection('recovery'); setError(null); }}>
            Recovery codes
          </button>
        </div>

        {error && (
          <div style={{ background: '#FDECEA', color: 'var(--error-deep)', border: '1px solid #F3B7AE', padding: '8px 11px', borderRadius: 8, fontSize: '0.84rem', marginBottom: 12 }}>
            {error}
          </div>
        )}

        {section === 'overview' && (
          <div className="stack" style={{ gap: 10 }}>
            <button
              type="button"
              className="btn btn-plain"
              onClick={async () => {
                await logout();
                onSignedOut();
              }}
            >
              <LogOut size={16} />
              Sign out this device
            </button>
            <button
              type="button"
              className="btn btn-danger"
              onClick={async () => {
                await logoutAll();
                onSignedOut();
              }}
            >
              <LogOut size={16} />
              Sign out all devices
            </button>
          </div>
        )}

        {section === 'password' && (
          <form className="stack" style={{ gap: 12 }} onSubmit={handlePasswordChange}>
            <input type="password" className="input" placeholder="Current password" value={curPw} onChange={(e) => setCurPw(e.target.value)} required />
            <input type="password" className="input" placeholder="New password (12+ chars)" value={newPw} onChange={(e) => setNewPw(e.target.value)} required />
            <input className="input mono" placeholder="6-digit authenticator code" value={totp} onChange={(e) => setTotp(e.target.value)} required />
            <button type="submit" className="btn btn-studs" disabled={busy}>
              <KeyRound size={15} />
              {busy ? 'Updating…' : 'Update password'}
            </button>
          </form>
        )}

        {section === 'recovery' && (
          codes ? (
            <div className="stack" style={{ gap: 12 }}>
              <p className="small muted">Old recovery codes are now invalid. Save these 10 new codes:</p>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 8, background: 'var(--soft)', padding: 12, borderRadius: 10, border: '1px solid var(--line)' }}>
                {codes.map((c) => <code key={c} className="mono" style={{ textAlign: 'center', fontWeight: 800 }}>{c}</code>)}
              </div>
              <button type="button" className="btn btn-plain btn-sm" onClick={() => { navigator.clipboard?.writeText(codes.join('\n')); onToast('Copied recovery codes'); }}>
                <Copy size={14} /> Copy all
              </button>
            </div>
          ) : (
            <form className="stack" style={{ gap: 12 }} onSubmit={handleRegen}>
              <p className="xs muted">Confirm your password and authenticator code to invalidate old codes and issue 10 new ones.</p>
              <input type="password" className="input" placeholder="Current password" value={curPw} onChange={(e) => setCurPw(e.target.value)} required />
              <input className="input mono" placeholder="6-digit authenticator code" value={totp} onChange={(e) => setTotp(e.target.value)} required />
              <button type="submit" className="btn btn-studs" disabled={busy}>
                {busy ? 'Generating…' : 'Regenerate 10 codes'}
              </button>
            </form>
          )
        )}
      </div>
    </div>
  );
};
