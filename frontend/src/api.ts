import type {
  AdminUserRecord,
  AppConfig,
  AuditEntry,
  AuthStatus,
  AuthUser,
  CatalogPart,
  DecodedMesh,
  FilamentSpool,
  FitSettings,
  HealthStatus,
  ImportSummary,
  InviteRecord,
  MeshMeta,
  PlatePlan,
  PrinterBrandGroup,
  PrinterProfile,
  ProjectItem,
  RefitSample,
  SampleProject,
  SpoolMatch,
} from './types';

let activeCsrfToken: string | null = null;
let onUnauthorizedHandler: (() => void) | null = null;

export function setCsrfToken(token: string | null): void {
  activeCsrfToken = token;
}

export function setOnUnauthorized(handler: (() => void) | null): void {
  onUnauthorizedHandler = handler;
}

async function apiFetch(input: string, init: RequestInit = {}, isAuthFlow = false): Promise<Response> {
  const method = (init.method || 'GET').toUpperCase();
  const headers = new Headers(init.headers || {});
  if (method !== 'GET' && method !== 'HEAD' && activeCsrfToken) {
    headers.set('X-CSRF-Token', activeCsrfToken);
  }
  const resp = await fetch(input, {
    ...init,
    credentials: 'same-origin',
    headers,
  });
  if (resp.status === 401 && !isAuthFlow && onUnauthorizedHandler) {
    activeCsrfToken = null;
    onUnauthorizedHandler();
  }
  return resp;
}

async function extractError(resp: Response, fallback: string): Promise<string> {
  try {
    const data = await resp.json();
    if (data && typeof data.detail === 'string') return data.detail;
  } catch {
    // ignore JSON error
  }
  return fallback;
}

function decodeBkft(buf: ArrayBuffer, metaHeader: string | null): DecodedMesh {
  const view = new DataView(buf);
  const magic =
    String.fromCharCode(view.getUint8(0)) +
    String.fromCharCode(view.getUint8(1)) +
    String.fromCharCode(view.getUint8(2)) +
    String.fromCharCode(view.getUint8(3));
  if (magic !== 'BKFT') {
    throw new Error(`Invalid mesh buffer header: ${magic}`);
  }
  const nVerts = view.getUint32(4, true);
  const nFaces = view.getUint32(8, true);
  let offset = 16;
  const positions = new Float32Array(buf, offset, nVerts * 3);
  offset += nVerts * 3 * 4;
  const indices = new Uint32Array(buf, offset, nFaces * 3);
  offset += nFaces * 3 * 4;
  const faceZones = new Uint8Array(buf, offset, nFaces);
  const meta: MeshMeta = metaHeader
    ? JSON.parse(metaHeader)
    : {
        name: 'Part',
        category: '',
        dimensions_mm: [0, 0, 0],
        estimated_weight_g: 0,
        estimated_time_min: 0,
        orientation_note: 'Studs up, no supports',
        supports_needed: false,
        active_zones: [],
        triangle_count: nFaces,
        vertex_count: nVerts,
        is_watertight: true,
        scale_percent: 100,
      };
  return { positions, indices, faceZones, meta };
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function filenameFromDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const m = header.match(/filename="([^"]+)"/i) || header.match(/filename=([^;]+)/i);
  return m ? m[1].trim() : fallback;
}

// ---------------- Health & Auth APIs ----------------

export async function fetchHealth(): Promise<HealthStatus> {
  const r = await apiFetch('/api/health', {}, true);
  if (!r.ok) throw new Error('Health check failed');
  return r.json();
}

export async function fetchAuthStatus(): Promise<AuthStatus> {
  const r = await apiFetch('/api/auth/status', {}, true);
  if (!r.ok) throw new Error('Failed to check auth status');
  const d: AuthStatus = await r.json();
  setCsrfToken(d.csrf_token);
  return d;
}

export async function setupStart(payload: {
  setup_token?: string;
  username: string;
  password: string;
}): Promise<{ challenge_token: string; totp_secret: string; qr_svg_data_url: string }> {
  const r = await apiFetch(
    '/api/auth/setup/start',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    true
  );
  if (!r.ok) throw new Error(await extractError(r, 'Setup failed'));
  return r.json();
}

export async function setupComplete(payload: {
  challenge_token: string;
  totp_code: string;
}): Promise<{ user: AuthUser; csrf_token: string; recovery_codes: string[] }> {
  const r = await apiFetch(
    '/api/auth/setup/complete',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    true
  );
  if (!r.ok) throw new Error(await extractError(r, 'Invalid authenticator code'));
  const d = await r.json();
  setCsrfToken(d.csrf_token);
  return d;
}

export async function loginPassword(
  username: string,
  password: string
): Promise<{ challenge_token: string; username: string }> {
  const r = await apiFetch(
    '/api/auth/login',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }),
    },
    true
  );
  if (!r.ok) throw new Error(await extractError(r, 'Invalid username or password'));
  return r.json();
}

export async function loginTotp(
  challengeToken: string,
  code: string,
  useRecovery = false
): Promise<{ user: AuthUser; csrf_token: string; remaining_recovery_codes: number | null }> {
  const r = await apiFetch(
    '/api/auth/login/totp',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ challenge_token: challengeToken, code, use_recovery: useRecovery }),
    },
    true
  );
  if (!r.ok) throw new Error(await extractError(r, 'Verification failed'));
  const d = await r.json();
  setCsrfToken(d.csrf_token);
  return d;
}

export async function inspectInvite(
  token: string
): Promise<{ valid: boolean; role: 'admin' | 'user'; label: string; expires_at: number }> {
  const r = await apiFetch(`/api/auth/invite/${encodeURIComponent(token)}`, {}, true);
  if (!r.ok) throw new Error(await extractError(r, 'Invalid invite link'));
  return r.json();
}

export async function registerStart(payload: {
  invite_token: string;
  username: string;
  password: string;
}): Promise<{ challenge_token: string; totp_secret: string; qr_svg_data_url: string; role: string }> {
  const r = await apiFetch(
    '/api/auth/register/start',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    true
  );
  if (!r.ok) throw new Error(await extractError(r, 'Registration failed'));
  return r.json();
}

export async function registerComplete(payload: {
  challenge_token: string;
  totp_code: string;
}): Promise<{ user: AuthUser; csrf_token: string; recovery_codes: string[] }> {
  const r = await apiFetch(
    '/api/auth/register/complete',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    true
  );
  if (!r.ok) throw new Error(await extractError(r, 'Invalid authenticator code'));
  const d = await r.json();
  setCsrfToken(d.csrf_token);
  return d;
}

export async function logout(): Promise<void> {
  await apiFetch('/api/auth/logout', { method: 'POST' }, true);
  setCsrfToken(null);
}

export async function logoutAll(): Promise<void> {
  await apiFetch('/api/auth/logout-all', { method: 'POST' }, true);
  setCsrfToken(null);
}

export async function changePassword(payload: {
  current_password: string;
  totp_code: string;
  new_password: string;
}): Promise<void> {
  const r = await apiFetch(
    '/api/auth/change-password',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    true
  );
  if (!r.ok) throw new Error(await extractError(r, 'Password change failed'));
  const d = await r.json();
  if (d.csrf_token) setCsrfToken(d.csrf_token);
}

export async function regenerateRecoveryCodes(payload: {
  password: string;
  totp_code: string;
}): Promise<string[]> {
  const r = await apiFetch(
    '/api/auth/recovery-codes/regenerate',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
    true
  );
  if (!r.ok) throw new Error(await extractError(r, 'Failed to regenerate recovery codes'));
  const d = await r.json();
  return d.recovery_codes;
}

// ---------------- Admin APIs ----------------

export async function fetchAdminOverview(): Promise<{
  users: AdminUserRecord[];
  invites: InviteRecord[];
  audit_log: AuditEntry[];
  ldraw: AppConfig['stats'];
}> {
  const r = await apiFetch('/api/admin/overview');
  if (!r.ok) throw new Error(await extractError(r, 'Failed to load admin overview'));
  return r.json();
}

export async function createInvite(payload: {
  role: 'user' | 'admin';
  label: string;
  expires_hours: number;
}): Promise<{ invite: InviteRecord; invite_token: string }> {
  const r = await apiFetch('/api/admin/invites', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await extractError(r, 'Failed to create invite'));
  return r.json();
}

export async function revokeInvite(inviteId: number): Promise<void> {
  const r = await apiFetch(`/api/admin/invites/${inviteId}`, { method: 'DELETE' });
  if (!r.ok) throw new Error(await extractError(r, 'Failed to revoke invite'));
}

export async function toggleUserActive(userId: number): Promise<void> {
  const r = await apiFetch(`/api/admin/users/${userId}/toggle-active`, { method: 'POST' });
  if (!r.ok) throw new Error(await extractError(r, 'Failed to update user status'));
}

export async function revokeUserSessions(userId: number): Promise<number> {
  const r = await apiFetch(`/api/admin/users/${userId}/revoke-sessions`, { method: 'POST' });
  if (!r.ok) throw new Error(await extractError(r, 'Failed to revoke sessions'));
  const d = await r.json();
  return d.revoked;
}

export async function deleteUser(userId: number): Promise<void> {
  const r = await apiFetch(`/api/admin/users/${userId}`, { method: 'DELETE' });
  if (!r.ok) throw new Error(await extractError(r, 'Failed to delete user'));
}

export async function retryLdrawDownload(): Promise<void> {
  const r = await apiFetch('/api/admin/ldraw/retry', { method: 'POST' });
  if (!r.ok) throw new Error(await extractError(r, 'Failed to retry LDraw download'));
}

// ---------------- BrickFit App APIs ----------------

export async function fetchConfig(): Promise<AppConfig> {
  const r = await apiFetch('/api/config');
  if (!r.ok) throw new Error(await extractError(r, 'Failed to load config'));
  return r.json();
}

export async function fetchPrinters(): Promise<{
  count: number;
  printers: PrinterProfile[];
  brands: PrinterBrandGroup[];
}> {
  const r = await apiFetch('/api/printers');
  if (!r.ok) throw new Error('Failed to load printers');
  return r.json();
}

export async function fetchCategories(
  printableOnly = true,
  includePatterned = false
): Promise<{ name: string; count: number }[]> {
  const r = await apiFetch(
    `/api/parts/categories?printable_only=${printableOnly}&include_patterned=${includePatterned}`
  );
  if (!r.ok) throw new Error('Failed to load categories');
  const d = await r.json();
  return d.categories;
}

export async function searchParts(params: {
  q?: string;
  category?: string;
  printableOnly?: boolean;
  includePatterned?: boolean;
  limit?: number;
  offset?: number;
}): Promise<{ items: CatalogPart[]; total: number; limit: number; offset: number }> {
  const qs = new URLSearchParams();
  if (params.q) qs.set('q', params.q);
  if (params.category) qs.set('category', params.category);
  qs.set('printable_only', String(params.printableOnly ?? true));
  qs.set('include_patterned', String(params.includePatterned ?? false));
  qs.set('limit', String(params.limit ?? 48));
  qs.set('offset', String(params.offset ?? 0));
  const r = await apiFetch(`/api/parts?${qs.toString()}`);
  if (!r.ok) throw new Error('Failed to search parts');
  return r.json();
}

export async function fetchPartDetail(partId: string): Promise<{
  part: CatalogPart;
  similar: CatalogPart[];
}> {
  const r = await apiFetch(`/api/parts/${encodeURIComponent(partId)}`);
  if (!r.ok) throw new Error(`Part ${partId} not found`);
  return r.json();
}

export async function fetchPartMesh(
  partId: string,
  fitSettings: FitSettings,
  scalePercent = 100
): Promise<DecodedMesh> {
  const r = await apiFetch(`/api/parts/${encodeURIComponent(partId)}/mesh`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ fit_settings: fitSettings, scale_percent: scalePercent }),
  });
  if (!r.ok) {
    throw new Error(await extractError(r, `Failed to load mesh for ${partId}`));
  }
  const buf = await r.arrayBuffer();
  return decodeBkft(buf, r.headers.get('X-BrickFit-Meta'));
}

export async function downloadPartStl(
  partId: string,
  fitSettings: FitSettings,
  scalePercent = 100
): Promise<void> {
  const r = await apiFetch(`/api/parts/${encodeURIComponent(partId)}/export/stl`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ fit_settings: fitSettings, scale_percent: scalePercent }),
  });
  if (!r.ok) throw new Error(await extractError(r, 'STL export failed'));
  const blob = await r.blob();
  triggerBlobDownload(blob, filenameFromDisposition(r.headers.get('Content-Disposition'), `brickfit-${partId}.stl`));
}

export async function fetchSamples(): Promise<SampleProject[]> {
  const r = await apiFetch('/api/samples');
  if (!r.ok) throw new Error('Failed to load samples');
  const d = await r.json();
  return d.samples;
}

export async function importPartsFile(
  file: File,
  includeSpares = false
): Promise<{ filename: string; format: string; items: ProjectItem[]; summary: ImportSummary }> {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('include_spares', String(includeSpares));
  const r = await apiFetch('/api/import', { method: 'POST', body: fd });
  if (!r.ok) throw new Error(await extractError(r, 'Import failed'));
  return r.json();
}

export async function importPartsText(
  content: string,
  filename = 'pasted.txt',
  includeSpares = false
): Promise<{ filename: string; format: string; items: ProjectItem[]; summary: ImportSummary }> {
  const r = await apiFetch('/api/import/text', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content, filename, include_spares: includeSpares }),
  });
  if (!r.ok) throw new Error(await extractError(r, 'Import failed'));
  return r.json();
}

export async function fetchFitTestMesh(
  mode: 'quick' | 'full',
  fitSettings: FitSettings,
  scalePercent = 100
): Promise<DecodedMesh> {
  const r = await apiFetch('/api/fit-test/mesh', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode, fit_settings: fitSettings, scale_percent: scalePercent }),
  });
  if (!r.ok) throw new Error('Failed to generate Fit Test');
  const buf = await r.arrayBuffer();
  return decodeBkft(buf, r.headers.get('X-BrickFit-Meta'));
}

export async function downloadFitTest(params: {
  mode: 'quick' | 'full';
  fitSettings: FitSettings;
  scalePercent: number;
  format: '3mf' | 'stl';
  printerId: string;
}): Promise<void> {
  const r = await apiFetch('/api/fit-test/export', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      mode: params.mode,
      fit_settings: params.fitSettings,
      scale_percent: params.scalePercent,
      format: params.format,
      printer_id: params.printerId,
    }),
  });
  if (!r.ok) throw new Error(await extractError(r, 'Fit test export failed'));
  const blob = await r.blob();
  triggerBlobDownload(
    blob,
    filenameFromDisposition(
      r.headers.get('Content-Disposition'),
      `brickfit-fit-test-${params.mode}.${params.format}`
    )
  );
}

export interface PackPayload {
  printer_id: string | null;
  custom_bed?: { width: number; depth: number; name: string; slicer: 'bambu' | 'orca' } | null;
  items: { part_id: string; color_code: number; quantity: number }[];
  fit_settings: FitSettings;
  scale_percent: number;
  sort_by_color: boolean;
  spacing_mm: number;
  margin_mm: number;
  filaments: FilamentSpool[];
  color_overrides: Record<string, string>;
  project_name: string;
}

export async function packPlates(payload: PackPayload): Promise<PlatePlan> {
  const r = await apiFetch('/api/plates/pack', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await extractError(r, 'Failed to pack plates'));
  return r.json();
}

export async function downloadProject3mf(payload: PackPayload): Promise<void> {
  const r = await apiFetch('/api/export/3mf', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await extractError(r, '3MF export failed'));
  const blob = await r.blob();
  triggerBlobDownload(blob, filenameFromDisposition(r.headers.get('Content-Disposition'), `${payload.project_name}.3mf`));
}

export async function downloadProjectStlZip(payload: PackPayload): Promise<void> {
  const r = await apiFetch('/api/export/stl-zip', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!r.ok) throw new Error(await extractError(r, 'STL ZIP export failed'));
  const blob = await r.blob();
  triggerBlobDownload(blob, filenameFromDisposition(r.headers.get('Content-Disposition'), `${payload.project_name}-stls.zip`));
}

export async function matchFilamentsApi(
  colorCodes: number[],
  filaments: FilamentSpool[],
  overrides: Record<string, string>
): Promise<SpoolMatch[]> {
  const r = await apiFetch('/api/filaments/match', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ color_codes: colorCodes, filaments, overrides }),
  });
  if (!r.ok) throw new Error('Filament matching failed');
  const d = await r.json();
  return d.matches;
}

export async function fetchRefitSamples(): Promise<RefitSample[]> {
  const r = await apiFetch('/api/refit/samples');
  if (!r.ok) throw new Error('Failed to load Refit samples');
  const d = await r.json();
  return d.samples;
}

export async function uploadRefitStl(file?: File, sampleId?: string): Promise<{ refit_id: string; meta: MeshMeta }> {
  const fd = new FormData();
  if (file) fd.append('file', file);
  if (sampleId) fd.append('sample_id', sampleId);
  const r = await apiFetch('/api/refit/upload', { method: 'POST', body: fd });
  if (!r.ok) throw new Error(await extractError(r, 'STL upload failed'));
  return r.json();
}

export async function fetchRefitMesh(
  refitId: string,
  fitSettings: FitSettings,
  scalePercent = 100
): Promise<DecodedMesh> {
  const r = await apiFetch(`/api/refit/${encodeURIComponent(refitId)}/mesh`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ fit_settings: fitSettings, scale_percent: scalePercent }),
  });
  if (!r.ok) throw new Error('Failed to refit mesh');
  const buf = await r.arrayBuffer();
  return decodeBkft(buf, r.headers.get('X-BrickFit-Meta'));
}

export async function downloadRefitStl(
  refitId: string,
  fitSettings: FitSettings,
  scalePercent = 100
): Promise<void> {
  const r = await apiFetch(`/api/refit/${encodeURIComponent(refitId)}/export`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ fit_settings: fitSettings, scale_percent: scalePercent }),
  });
  if (!r.ok) throw new Error(await extractError(r, 'Refit STL export failed'));
  const blob = await r.blob();
  triggerBlobDownload(blob, filenameFromDisposition(r.headers.get('Content-Disposition'), 'refit.stl'));
}
