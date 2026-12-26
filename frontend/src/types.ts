export interface FitSettingSpec {
  zone_id: number;
  key: string;
  name: string;
  group: string;
  default: number;
  min: number;
  max: number;
  step: number;
  pos_label: string;
  neg_label: string;
  help: string;
  mode: 'diameter' | 'per_side' | 'hole_diameter';
}

export type FitSettings = Record<string, number>;

export interface FitPreset {
  id: string;
  name: string;
  description: string;
  settings: FitSettings;
  isCustom?: boolean;
}

export interface LDrawColor {
  code: number;
  name: string;
  raw_name?: string;
  hex: string;
  edge?: string;
  alpha: number;
  material: string;
}

export interface PrinterProfile {
  id: string;
  brand: string;
  model: string;
  slicer: 'bambu' | 'orca';
  area: [number, number, number, number];
  exclude: [number, number, number, number][];
}

export interface PrinterBrandGroup {
  brand: string;
  printers: PrinterProfile[];
}

export interface FilamentSpool {
  id: string;
  brand: string;
  name: string;
  material: string;
  hex: string;
  weight_g: number;
}

export interface SpoolMatch {
  color_code: number;
  color_name: string;
  color_hex: string;
  spool: FilamentSpool | null;
  delta_e: number | null;
  quality: string;
  manual_override: boolean;
}

export interface ActiveZone {
  zone_id: number;
  key: string;
  name: string;
  color: string;
  delta_mm: number;
  description: string;
}

export interface FitTestSample {
  sample_number: number;
  label: string;
  offset_mm: number;
  studs_mm: number;
  underside_tubes_mm: number;
  pin_holes_mm: number;
  axle_holes_mm: number;
}

export interface MeshMeta {
  part_id?: string;
  refit_id?: string;
  filename?: string;
  name: string;
  category: string;
  dimensions_mm: [number, number, number];
  dimensions_exact_mm?: [number, number, number];
  raw_dimensions_mm?: [number, number, number];
  estimated_weight_g: number;
  estimated_time_min: number;
  orientation_note: string;
  supports_needed: boolean;
  active_zones: ActiveZone[];
  triangle_count: number;
  vertex_count: number;
  is_watertight: boolean;
  scale_percent: number;
  samples?: FitTestSample[];
  mode?: 'quick' | 'full';
}

export interface DecodedMesh {
  positions: Float32Array;
  indices: Uint32Array;
  faceZones: Uint8Array;
  meta: MeshMeta;
}

export interface CatalogPart {
  part_id: string;
  display_id: string;
  name: string;
  category: string;
  keywords?: string;
  is_patterned: number;
  base_part_id: string | null;
  is_printable: number;
  non_printable_reason?: string | null;
  popularity_rank?: number;
}

export interface ProjectItem {
  id: string;
  original_part_id: string;
  resolved_part_id: string | null;
  name: string;
  category: string;
  status: 'printable' | 'similar' | 'unsupported';
  reason: string | null;
  included: boolean;
  color_code: number;
  color_name: string;
  color_hex: string;
  quantity: number;
}

export interface ImportSummary {
  total_lines: number;
  total_pieces: number;
  printable_pieces: number;
  similar_pieces: number;
  unsupported_pieces: number;
  printable_lines: number;
  similar_lines: number;
  unsupported_lines: number;
  unique_colors: number;
}

export interface SampleProject {
  id: string;
  name: string;
  filename: string;
  format: string;
  description: string;
  summary: ImportSummary;
  items: ProjectItem[];
}

export interface PlatePlacement {
  part_id: string;
  name: string;
  color_code: number;
  color_name: string;
  color_hex: string;
  x: number;
  y: number;
  cx: number;
  cy: number;
  width: number;
  depth: number;
  height: number;
  rotated: boolean;
  weight_g: number;
  time_min: number;
  supports_needed: boolean;
  orientation_note: string;
}

export interface PackedPlate {
  plate_index: number;
  name: string;
  color_code: number;
  color_name: string;
  color_hex: string;
  colors_used: { code: number; name: string; hex: string }[];
  matched_spool: SpoolMatch | null;
  piece_count: number;
  weight_g: number;
  time_min: number;
  supports_needed: boolean;
  placements: PlatePlacement[];
}

export interface PlatePlan {
  printer: PrinterProfile;
  area: [number, number, number, number];
  exclude: [number, number, number, number][];
  sort_by_color: boolean;
  spacing_mm: number;
  margin_mm: number;
  plates: PackedPlate[];
  oversized: { part_id: string; name: string; width_mm: number; depth_mm: number; reason: string }[];
  summary: {
    plate_count: number;
    piece_count: number;
    unique_colors: number;
    total_weight_g: number;
    total_time_min: number;
  };
  filament_matches: SpoolMatch[];
}

export interface AppConfig {
  zone_colors: string[];
  fit_settings_schema: FitSettingSpec[];
  default_fit_settings: FitSettings;
  fit_presets: FitPreset[];
  colors: LDrawColor[];
  default_filaments: FilamentSpool[];
  stats: {
    ready: boolean;
    parts_count: number;
    printable_count: number;
    colors_count: number;
    printers_count: number;
  };
}

export interface RecentProjectRecord {
  id: string;
  name: string;
  filename: string;
  savedAt: string;
  pieceCount: number;
  items: ProjectItem[];
}

export interface RefitSample {
  id: string;
  name: string;
  part_id: string;
  description: string;
}

export interface AuthUser {
  id: number;
  username: string;
  role: 'admin' | 'user';
}

export interface AuthStatus {
  authenticated: boolean;
  needs_setup: boolean;
  setup_token_required: boolean;
  user: AuthUser | null;
  csrf_token: string | null;
}

export interface HealthStatus {
  status: string;
  ldraw_ready: boolean;
  ldraw_status: 'ready' | 'downloading' | 'extracting' | 'indexing' | 'missing' | 'error';
  download_pct: number;
}

export interface AdminUserRecord {
  id: number;
  username: string;
  role: 'admin' | 'user';
  is_active: boolean;
  totp_enabled: boolean;
  locked: boolean;
  created_at: number;
  last_login_at: number | null;
  active_sessions: number;
  recovery_codes_left: number;
}

export interface InviteRecord {
  id: number;
  role: 'admin' | 'user';
  label: string;
  status: 'active' | 'used' | 'revoked' | 'expired';
  created_by: string;
  created_at: number;
  expires_at: number;
  used_by: string | null;
  used_at: number | null;
  revoked_at: number | null;
}

export interface AuditEntry {
  id: number;
  ts: number;
  event: string;
  actor_username: string;
  target: string;
  ip_address: string;
  detail: string;
}

export type AppTab = 'start' | 'project' | 'catalog' | 'fit' | 'plates' | 'filaments' | 'refit' | 'admin';
