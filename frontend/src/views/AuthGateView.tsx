import React, { useEffect, useState } from 'react';
import {
  ArrowLeft,
  Check,
  Copy,
  Download,
  KeyRound,
  Lock,
  ShieldCheck,
  Ticket,
} from 'lucide-react';
import type { AuthStatus, AuthUser } from '../types';
import {
  inspectInvite,
  loginPassword,
  loginTotp,
  registerComplete,
  registerStart,
  setupComplete,
  setupStart,
  triggerBlobDownload,
} from '../api';

interface AuthGateViewProps {
  authStatus: AuthStatus;
  onAuthenticated: (user: AuthUser) => void;
  onToast: (msg: string) => void;
}

type Mode = 'login' | 'setup' | 'invite';

export const AuthGateView: React.FC<AuthGateViewProps> = ({
  authStatus,
  onAuthenticated,
  onToast,
}) => {
  const initialInvite = new URLSearchParams(window.location.search).get('invite') || '';
  const [mode, setMode] = useState<Mode>(() => {
    if (authStatus.needs_setup) return 'setup';
    if (initialInvite) return 'invite';
    return 'login';
  });

  // Shared UI state
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Login state
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [loginChallenge, setLoginChallenge] = useState<string | null>(null);
  const [totpCode, setTotpCode] = useState('');
  const [useRecovery, setUseRecovery] = useState(false);

  // Setup & Invite state
  const [setupToken, setSetupToken] = useState('');
  const [inviteToken, setInviteToken] = useState(initialInvite);
  const [inviteInfo, setInviteInfo] = useState<{ role: string; label: string; expires_at: number } | null>(null);
  const [enrollChallenge, setEnrollChallenge] = useState<string | null>(null);
  const [totpSecret, setTotpSecret] = useState<string>('');
  const [qrDataUrl, setQrDataUrl] = useState<string>('');

  // Recovery codes confirmation vault
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [pendingUser, setPendingUser] = useState<AuthUser | null>(null);
  const [savedConfirmed, setSavedConfirmed] = useState(false);

  useEffect(() => {
    if (mode === 'invite' && inviteToken.trim().length >= 8 && !enrollChallenge && !recoveryCodes) {
      inspectInvite(inviteToken.trim())
        .then((info) => {
          setInviteInfo(info);
          setError(null);
        })
        .catch((e) => {
          setInviteInfo(null);
          setError(e instanceof Error ? e.message : 'Invalid invite token');
        });
    }
  }, [mode, inviteToken, enrollChallenge, recoveryCodes]);

  const clearInviteParam = () => {
    if (window.location.search.includes('invite=')) {
      const url = new URL(window.location.href);
      url.searchParams.delete('invite');
      window.history.replaceState({}, '', url.pathname + url.search);
    }
  };

  const copyText = (text: string, label: string) => {
    navigator.clipboard?.writeText(text).then(
      () => onToast(`Copied ${label}`),
      () => onToast(`Could not copy ${label}`)
    );
  };

  const downloadRecoveryTxt = () => {
    if (!recoveryCodes) return;
    const body = [
      'BrickFit Recovery Codes',
      '=======================',
      `User: ${pendingUser?.username || username}`,
      `Saved: ${new Date().toISOString()}`,
      '',
      'Each code can be used ONCE if you lose your authenticator app:',
      '',
      ...recoveryCodes.map((c, i) => `${String(i + 1).padStart(2, ' ')}. ${c}`),
      '',
    ].join('\n');
    triggerBlobDownload(new Blob([body], { type: 'text/plain' }), 'brickfit-recovery-codes.txt');
    onToast('Downloaded brickfit-recovery-codes.txt');
  };

  const pwOkLen = password.length >= 12;
  const pwClasses = [
    /[a-z]/.test(password),
    /[A-Z]/.test(password),
    /\d/.test(password),
    /[^a-zA-Z0-9]/.test(password),
  ].filter(Boolean).length;
  const pwOkMix = pwClasses >= 2 || password.length >= 16;

  // ---------------- Handlers ----------------

  const handleLoginStep1 = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await loginPassword(username, password);
      setLoginChallenge(res.challenge_token);
      setTotpCode('');
      setUseRecovery(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign-in failed');
    } finally {
      setBusy(false);
    }
  };

  const handleLoginStep2 = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!loginChallenge) return;
    setError(null);
    setBusy(true);
    try {
      const res = await loginTotp(loginChallenge, totpCode, useRecovery);
      if (res.remaining_recovery_codes !== null && res.remaining_recovery_codes <= 3) {
        onToast(`Warning: only ${res.remaining_recovery_codes} recovery codes remaining.`);
      }
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Verification failed');
    } finally {
      setBusy(false);
    }
  };

  const handleSetupStart = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await setupStart({
        setup_token: authStatus.setup_token_required ? setupToken : undefined,
        username,
        password,
      });
      setEnrollChallenge(res.challenge_token);
      setTotpSecret(res.totp_secret);
      setQrDataUrl(res.qr_svg_data_url);
      setTotpCode('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Setup failed');
    } finally {
      setBusy(false);
    }
  };

  const handleInviteStart = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res = await registerStart({
        invite_token: inviteToken.trim(),
        username,
        password,
      });
      setEnrollChallenge(res.challenge_token);
      setTotpSecret(res.totp_secret);
      setQrDataUrl(res.qr_svg_data_url);
      setTotpCode('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invite registration failed');
    } finally {
      setBusy(false);
    }
  };

  const handleEnrollComplete = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!enrollChallenge) return;
    setError(null);
    setBusy(true);
    try {
      const res =
        mode === 'setup'
          ? await setupComplete({ challenge_token: enrollChallenge, totp_code: totpCode })
          : await registerComplete({ challenge_token: enrollChallenge, totp_code: totpCode });
      clearInviteParam();
      setPendingUser(res.user);
      setRecoveryCodes(res.recovery_codes);
      setSavedConfirmed(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invalid authenticator code');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '28px 16px',
      }}
    >
      <div className="baseplate-sky" style={{ width: '100%', maxWidth: 480, padding: 18 }}>
        <div className="card" style={{ padding: 28, borderRadius: 16 }}>
          {/* Brand Header */}
          <div className="flex-row" style={{ gap: 12, marginBottom: 20 }}>
            <svg width="38" height="38" viewBox="0 0 34 34" aria-hidden="true">
              <rect width="34" height="34" rx="8" fill="#1C2026" />
              <rect x="8.5" y="7.5" width="6.5" height="5" rx="1.2" fill="#2EE6A6" />
              <rect x="19" y="7.5" width="6.5" height="5" rx="1.2" fill="#2EE6A6" />
              <rect x="5" y="12" width="24" height="12.5" rx="2.5" fill="#2EE6A6" />
              <rect x="5" y="21.5" width="24" height="3" rx="1.2" fill="#0B6B4A" opacity="0.5" />
              <path d="M9 27.5v2M17 26.8v2.7M25 27.5v2M9 28.5h16" stroke="#F4F3F0" strokeWidth="1.3" strokeLinecap="round" opacity="0.82" />
            </svg>
            <div>
              <div className="brand-wordmark" style={{ fontSize: '1.35rem', lineHeight: 1 }}>
                BRICKFIT
              </div>
              <div className="xs muted" style={{ fontWeight: 650, marginTop: 2 }}>
                Invite-only · Argon2id + TOTP 2FA
              </div>
            </div>
          </div>

          {error && (
            <div
              role="alert"
              style={{
                background: '#FDECEA',
                color: 'var(--error-deep)',
                border: '1px solid #F3B7AE',
                padding: '9px 12px',
                borderRadius: 9,
                fontSize: '0.86rem',
                fontWeight: 650,
                marginBottom: 14,
              }}
            >
              {error}
            </div>
          )}

          {/* Recovery Codes Vault (Final step after Setup / Invite) */}
          {recoveryCodes && pendingUser ? (
            <div className="stack" style={{ gap: 14 }}>
              <div className="flex-row" style={{ gap: 8 }}>
                <ShieldCheck size={20} color="#0B6B4A" />
                <h2>Save your recovery codes</h2>
              </div>
              <p className="small muted">
                These 10 single-use codes are the <strong>only</strong> way to recover{' '}
                <strong>{pendingUser.username}</strong> if you lose your authenticator app. Store them in a
                password manager now — they will not be shown again.
              </p>
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(2, minmax(0, 1fr))',
                  gap: 8,
                  background: 'var(--soft)',
                  border: '1px solid var(--line)',
                  borderRadius: 10,
                  padding: 12,
                }}
              >
                {recoveryCodes.map((c) => (
                  <code key={c} className="mono" style={{ fontSize: '0.86rem', fontWeight: 800, textAlign: 'center' }}>
                    {c}
                  </code>
                ))}
              </div>
              <div className="flex-row" style={{ gap: 8 }}>
                <button
                  type="button"
                  className="btn btn-plain btn-sm"
                  style={{ flex: 1 }}
                  onClick={() => copyText(recoveryCodes.join('\n'), 'all recovery codes')}
                >
                  <Copy size={14} />
                  Copy all
                </button>
                <button
                  type="button"
                  className="btn btn-plain btn-sm"
                  style={{ flex: 1 }}
                  onClick={downloadRecoveryTxt}
                >
                  <Download size={14} />
                  Download .txt
                </button>
              </div>
              <label className="flex-row small" style={{ cursor: 'pointer', gap: 8, fontWeight: 650 }}>
                <input
                  type="checkbox"
                  checked={savedConfirmed}
                  onChange={(e) => setSavedConfirmed(e.target.checked)}
                />
                I have safely stored these recovery codes.
              </label>
              <button
                type="button"
                className="btn btn-studs btn-lg"
                disabled={!savedConfirmed}
                onClick={() => onAuthenticated(pendingUser)}
              >
                <Check size={18} />
                Enter BrickFit
              </button>
            </div>
          ) : enrollChallenge ? (
            /* TOTP QR Enrollment Step 2 (for Admin Setup or Invite Registration) */
            <form className="stack" style={{ gap: 14 }} onSubmit={handleEnrollComplete}>
              <div className="flex-between">
                <h2>Set up 2FA</h2>
                <button
                  type="button"
                  className="btn btn-plain btn-sm"
                  onClick={() => {
                    setEnrollChallenge(null);
                    setError(null);
                  }}
                >
                  <ArrowLeft size={14} />
                  Back
                </button>
              </div>
              <p className="small muted">
                Scan this QR code with Bitwarden, 1Password, Authy, or Google Authenticator, then enter the
                6-digit code to finish creating your account.
              </p>
              <div style={{ display: 'flex', justifyContent: 'center', background: '#fff', border: '1px solid var(--line)', borderRadius: 12, padding: 12 }}>
                <img
                  src={qrDataUrl}
                  alt="TOTP authenticator QR code"
                  style={{ width: 184, height: 184, display: 'block' }}
                />
              </div>
              <div className="card-soft" style={{ padding: '8px 12px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <div style={{ minWidth: 0 }}>
                  <div className="xs muted" style={{ fontWeight: 700 }}>Manual setup key</div>
                  <code className="mono xs" style={{ fontWeight: 800, wordBreak: 'break-all' }}>{totpSecret}</code>
                </div>
                <button
                  type="button"
                  className="btn btn-plain btn-sm"
                  onClick={() => copyText(totpSecret, 'setup key')}
                >
                  <Copy size={13} />
                </button>
              </div>
              <div className="stack-sm" style={{ gap: 6 }}>
                <label htmlFor="enroll-totp" className="small" style={{ fontWeight: 750 }}>
                  6-digit authenticator code
                </label>
                <input
                  id="enroll-totp"
                  className="input mono"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  maxLength={8}
                  placeholder="000000"
                  value={totpCode}
                  onChange={(e) => setTotpCode(e.target.value)}
                  style={{ fontSize: '1.25rem', letterSpacing: '0.2em', textAlign: 'center', fontWeight: 800 }}
                  required
                />
              </div>
              <button type="submit" className="btn btn-studs btn-lg" disabled={busy || totpCode.trim().length < 6}>
                <ShieldCheck size={18} />
                {busy ? 'Verifying…' : 'Verify & finish setup'}
              </button>
            </form>
          ) : mode === 'setup' ? (
            /* First-Run Admin Setup Step 1 */
            <form className="stack" style={{ gap: 14 }} onSubmit={handleSetupStart}>
              <div>
                <h2>First-run admin setup</h2>
                <p className="small muted" style={{ marginTop: 4 }}>
                  Create the administrator account for this BrickFit server. Mandatory 2FA (TOTP) is
                  configured on the next step.
                </p>
              </div>
              {authStatus.setup_token_required && (
                <div className="stack-sm" style={{ gap: 5 }}>
                  <label htmlFor="setup-token" className="small" style={{ fontWeight: 750 }}>
                    Setup token (<code className="mono xs">BRICKFIT_SETUP_TOKEN</code>)
                  </label>
                  <input
                    id="setup-token"
                    type="password"
                    className="input mono"
                    value={setupToken}
                    onChange={(e) => setSetupToken(e.target.value)}
                    placeholder="Paste setup token from server .env"
                    required
                  />
                </div>
              )}
              <div className="stack-sm" style={{ gap: 5 }}>
                <label htmlFor="setup-username" className="small" style={{ fontWeight: 750 }}>Admin username</label>
                <input
                  id="setup-username"
                  className="input"
                  autoComplete="username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="admin"
                  required
                />
              </div>
              <div className="stack-sm" style={{ gap: 5 }}>
                <label htmlFor="setup-password" className="small" style={{ fontWeight: 750 }}>Strong password</label>
                <input
                  id="setup-password"
                  type="password"
                  className="input"
                  autoComplete="new-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="At least 12 characters"
                  required
                />
                <div className="wrap-row xs" style={{ gap: 8, marginTop: 2 }}>
                  <span className={`status-pill ${pwOkLen ? 'status-printable' : 'status-neutral'}`}>
                    {pwOkLen ? '✓' : '·'} 12+ chars
                  </span>
                  <span className={`status-pill ${pwOkMix ? 'status-printable' : 'status-neutral'}`}>
                    {pwOkMix ? '✓' : '·'} Mixed types or 16+ passphrase
                  </span>
                </div>
              </div>
              <button type="submit" className="btn btn-studs btn-lg" disabled={busy || !pwOkLen || !pwOkMix}>
                <KeyRound size={18} />
                {busy ? 'Preparing 2FA…' : 'Continue to 2FA setup'}
              </button>
            </form>
          ) : mode === 'invite' ? (
            /* Invite-Only Registration Step 1 */
            <form className="stack" style={{ gap: 14 }} onSubmit={handleInviteStart}>
              <div className="flex-between">
                <h2>Accept invite</h2>
                <button
                  type="button"
                  className="btn btn-plain btn-sm"
                  onClick={() => {
                    setMode('login');
                    setError(null);
                  }}
                >
                  Sign in instead
                </button>
              </div>
              <div className="stack-sm" style={{ gap: 5 }}>
                <label htmlFor="invite-token" className="small" style={{ fontWeight: 750 }}>Invite token</label>
                <input
                  id="invite-token"
                  className="input mono"
                  value={inviteToken}
                  onChange={(e) => setInviteToken(e.target.value)}
                  placeholder="Paste invite token"
                  required
                />
                {inviteInfo && (
                  <div className="wrap-row xs" style={{ marginTop: 2 }}>
                    <span className="status-pill status-printable">Valid invite · Role: {inviteInfo.role}</span>
                    {inviteInfo.label && <span className="status-pill status-neutral">{inviteInfo.label}</span>}
                  </div>
                )}
              </div>
              <div className="stack-sm" style={{ gap: 5 }}>
                <label htmlFor="reg-username" className="small" style={{ fontWeight: 750 }}>Choose username</label>
                <input
                  id="reg-username"
                  className="input"
                  autoComplete="username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="alex"
                  required
                />
              </div>
              <div className="stack-sm" style={{ gap: 5 }}>
                <label htmlFor="reg-password" className="small" style={{ fontWeight: 750 }}>Create password</label>
                <input
                  id="reg-password"
                  type="password"
                  className="input"
                  autoComplete="new-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="At least 12 characters"
                  required
                />
                <div className="wrap-row xs" style={{ gap: 8, marginTop: 2 }}>
                  <span className={`status-pill ${pwOkLen ? 'status-printable' : 'status-neutral'}`}>
                    {pwOkLen ? '✓' : '·'} 12+ chars
                  </span>
                  <span className={`status-pill ${pwOkMix ? 'status-printable' : 'status-neutral'}`}>
                    {pwOkMix ? '✓' : '·'} Mixed types or 16+ passphrase
                  </span>
                </div>
              </div>
              <button
                type="submit"
                className="btn btn-studs btn-lg"
                disabled={busy || !inviteInfo || !pwOkLen || !pwOkMix}
              >
                <Ticket size={18} />
                {busy ? 'Preparing 2FA…' : 'Continue to 2FA setup'}
              </button>
            </form>
          ) : loginChallenge ? (
            /* 2-Step Sign In — Step 2 (TOTP or Recovery Code) */
            <form className="stack" style={{ gap: 14 }} onSubmit={handleLoginStep2}>
              <div className="flex-between">
                <h2>Verify identity</h2>
                <button
                  type="button"
                  className="btn btn-plain btn-sm"
                  onClick={() => {
                    setLoginChallenge(null);
                    setError(null);
                  }}
                >
                  <ArrowLeft size={14} />
                  Back
                </button>
              </div>
              <p className="small muted">
                {useRecovery
                  ? 'Enter one of your unused 12-character recovery codes.'
                  : `Enter the 6-digit code from your authenticator app for ${username}.`}
              </p>
              <input
                id="login-totp"
                className="input mono"
                autoComplete="one-time-code"
                autoFocus
                placeholder={useRecovery ? 'XXXX-XXXX-XXXX' : '000000'}
                value={totpCode}
                onChange={(e) => setTotpCode(e.target.value)}
                style={{ fontSize: '1.2rem', letterSpacing: useRecovery ? '0.08em' : '0.2em', textAlign: 'center', fontWeight: 800 }}
                required
              />
              <button type="submit" className="btn btn-studs btn-lg" disabled={busy || totpCode.trim().length < 6}>
                <ShieldCheck size={18} />
                {busy ? 'Verifying…' : 'Sign in'}
              </button>
              <button
                type="button"
                className="btn btn-plain btn-sm"
                onClick={() => {
                  setUseRecovery((r) => !r);
                  setTotpCode('');
                  setError(null);
                }}
              >
                {useRecovery ? 'Use authenticator app code instead' : 'Use a recovery code instead'}
              </button>
            </form>
          ) : (
            /* 2-Step Sign In — Step 1 */
            <form className="stack" style={{ gap: 14 }} onSubmit={handleLoginStep1}>
              <div>
                <h2>Sign in</h2>
                <p className="small muted" style={{ marginTop: 4 }}>
                  Private BrickFit workspace. Accounts are invite-only and protected by 2FA.
                </p>
              </div>
              <div className="stack-sm" style={{ gap: 5 }}>
                <label htmlFor="login-username" className="small" style={{ fontWeight: 750 }}>Username</label>
                <input
                  id="login-username"
                  className="input"
                  autoComplete="username"
                  autoFocus
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  required
                />
              </div>
              <div className="stack-sm" style={{ gap: 5 }}>
                <label htmlFor="login-password" className="small" style={{ fontWeight: 750 }}>Password</label>
                <input
                  id="login-password"
                  type="password"
                  className="input"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </div>
              <button type="submit" className="btn btn-studs btn-lg" disabled={busy}>
                <Lock size={18} />
                {busy ? 'Checking…' : 'Continue'}
              </button>
              <button
                type="button"
                className="btn btn-plain btn-sm"
                onClick={() => {
                  setMode('invite');
                  setError(null);
                }}
              >
                <Ticket size={14} />
                I have an invite link / token
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
};
