import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Blocks,
  Download,
  FolderOpen,
  Layers,
  Palette,
  Ruler,
  Shield,
  SlidersHorizontal,
  UserCircle2,
  Wrench,
} from 'lucide-react';
import type {
  AppConfig,
  AppTab,
  AuthStatus,
  AuthUser,
  CatalogPart,
  FilamentSpool,
  FitPreset,
  FitSettings,
  HealthStatus,
  ImportSummary,
  LDrawColor,
  PrinterBrandGroup,
  ProjectItem,
  RecentProjectRecord,
  SampleProject,
} from './types';
import {
  fetchAuthStatus,
  fetchConfig,
  fetchHealth,
  fetchPrinters,
  fetchSamples,
  setCsrfToken,
  setOnUnauthorized,
} from './api';
import { StartImportView } from './views/StartImportView';
import { ProjectPartsView } from './views/ProjectPartsView';
import { PartCatalogView } from './views/PartCatalogView';
import { FitCalibrationView } from './views/FitCalibrationView';
import { PlateLayoutView } from './views/PlateLayoutView';
import { FilamentShelfView } from './views/FilamentShelfView';
import { RefitStlView } from './views/RefitStlView';
import { AuthGateView } from './views/AuthGateView';
import { AdminUsersView } from './views/AdminUsersView';
import { AccountModal } from './components/AccountModal';

const LS_FIT = 'brickfit_fit_v1';
const LS_PRESETS = 'brickfit_custom_presets_v1';
const LS_PRINTER = 'brickfit_printer_v1';
const LS_SCALE = 'brickfit_scale_v1';
const LS_FILAMENTS = 'brickfit_filaments_v1';
const LS_OVERRIDES = 'brickfit_color_overrides_v1';
const LS_RECENT = 'brickfit_recent_projects_v1';

function loadJson<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

export const App: React.FC = () => {
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [currentUser, setCurrentUser] = useState<AuthUser | null>(null);
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [showAccountModal, setShowAccountModal] = useState(false);

  const [config, setConfig] = useState<AppConfig | null>(null);
  const [brands, setBrands] = useState<PrinterBrandGroup[]>([]);
  const [samples, setSamples] = useState<SampleProject[]>([]);
  const [bootError, setBootError] = useState<string | null>(null);

  const [tab, setTab] = useState<AppTab>('start');
  const [projectName, setProjectName] = useState('Retro Mini Spaceship');
  const [items, setItems] = useState<ProjectItem[]>([]);
  const [recentProjects, setRecentProjects] = useState<RecentProjectRecord[]>(() =>
    loadJson<RecentProjectRecord[]>(LS_RECENT, [])
  );

  const [fitSettings, setFitSettings] = useState<FitSettings>(() =>
    loadJson<FitSettings>(LS_FIT, {})
  );
  const [customPresets, setCustomPresets] = useState<FitPreset[]>(() =>
    loadJson<FitPreset[]>(LS_PRESETS, [])
  );
  const [selectedPrinterId, setSelectedPrinterId] = useState<string>(() =>
    localStorage.getItem(LS_PRINTER) || 'bambu-p1s'
  );
  const [scalePercent, setScalePercent] = useState<number>(() =>
    Number(localStorage.getItem(LS_SCALE)) || 100
  );
  const [filaments, setFilaments] = useState<FilamentSpool[]>(() =>
    loadJson<FilamentSpool[]>(LS_FILAMENTS, [])
  );
  const [colorOverrides, setColorOverrides] = useState<Record<string, string>>(() =>
    loadJson<Record<string, string>>(LS_OVERRIDES, {})
  );

  const [toast, setToast] = useState<string | null>(null);
  const showToast = useCallback((msg: string) => setToast(msg), []);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 3400);
    return () => clearTimeout(t);
  }, [toast]);

  const refreshAuth = useCallback(async () => {
    try {
      const st = await fetchAuthStatus();
      setAuthStatus(st);
      setCurrentUser(st.authenticated ? st.user : null);
      setBootError(null);
    } catch (e) {
      setBootError(e instanceof Error ? e.message : 'Failed to connect to BrickFit backend');
    }
  }, []);

  // Register global 401 handler so expired/revoked sessions drop back to Sign In
  useEffect(() => {
    setOnUnauthorized(() => {
      setCurrentUser(null);
      setConfig(null);
      setCsrfToken(null);
      refreshAuth();
    });
    refreshAuth();
    return () => setOnUnauthorized(null);
  }, [refreshAuth]);

  // Once signed in, poll /api/health until LDraw library finishes auto-downloading/indexing
  useEffect(() => {
    if (!currentUser) return;
    let cancelled = false;
    let timer: number | undefined;

    const loadWorkspace = async () => {
      try {
        const h = await fetchHealth();
        if (cancelled) return;
        setHealth(h);
        if (!h.ldraw_ready && (h.ldraw_status === 'downloading' || h.ldraw_status === 'extracting' || h.ldraw_status === 'indexing')) {
          timer = window.setTimeout(loadWorkspace, 1800);
          return;
        }
        const cfg = await fetchConfig();
        const pr = await fetchPrinters();
        let sm: SampleProject[] = [];
        if (h.ldraw_ready) {
          sm = await fetchSamples().catch(() => []);
        }
        if (cancelled) return;
        setConfig(cfg);
        setBrands(pr.brands);
        setSamples(sm);
        setFitSettings((prev) =>
          Object.keys(prev).length >= 13 ? prev : { ...cfg.default_fit_settings }
        );
        setFilaments((prev) => (prev.length > 0 ? prev : cfg.default_filaments));
      } catch (e) {
        if (!cancelled) {
          setBootError(e instanceof Error ? e.message : 'Failed to load workspace');
        }
      }
    };

    loadWorkspace();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [currentUser]);

  // Persist user preferences locally
  useEffect(() => {
    if (Object.keys(fitSettings).length > 0) {
      localStorage.setItem(LS_FIT, JSON.stringify(fitSettings));
    }
  }, [fitSettings]);
  useEffect(() => {
    localStorage.setItem(LS_PRESETS, JSON.stringify(customPresets));
  }, [customPresets]);
  useEffect(() => {
    localStorage.setItem(LS_PRINTER, selectedPrinterId);
  }, [selectedPrinterId]);
  useEffect(() => {
    localStorage.setItem(LS_SCALE, String(scalePercent));
  }, [scalePercent]);
  useEffect(() => {
    if (filaments.length > 0) localStorage.setItem(LS_FILAMENTS, JSON.stringify(filaments));
  }, [filaments]);
  useEffect(() => {
    localStorage.setItem(LS_OVERRIDES, JSON.stringify(colorOverrides));
  }, [colorOverrides]);
  useEffect(() => {
    localStorage.setItem(LS_RECENT, JSON.stringify(recentProjects.slice(0, 8)));
  }, [recentProjects]);

  const activePieceCount = useMemo(
    () =>
      items.reduce(
        (sum, i) => sum + (i.included && i.status !== 'unsupported' ? i.quantity : 0),
        0
      ),
    [items]
  );

  const handleLoadProject = (
    name: string,
    filename: string,
    loadedItems: ProjectItem[],
    _summary?: ImportSummary
  ) => {
    setProjectName(name);
    setItems(loadedItems);
    const totalPcs = loadedItems.reduce((s, i) => s + i.quantity, 0);
    setRecentProjects((prev) => {
      const rec: RecentProjectRecord = {
        id: `${Date.now()}`,
        name,
        filename,
        savedAt: new Date().toISOString(),
        pieceCount: totalPcs,
        items: loadedItems,
      };
      return [rec, ...prev.filter((p) => p.filename !== filename || p.name !== name)].slice(0, 8);
    });
    setTab('project');
  };

  const handleAddCatalogPart = (part: CatalogPart, color: LDrawColor, qty: number) => {
    setItems((prev) => {
      const id = `${part.part_id.toLowerCase()}_c${color.code}`;
      const existing = prev.find((it) => it.id === id);
      if (existing) {
        return prev.map((it) =>
          it.id === id ? { ...it, quantity: it.quantity + qty, included: true } : it
        );
      }
      return [
        ...prev,
        {
          id,
          original_part_id: part.display_id,
          resolved_part_id: part.part_id,
          name: part.name,
          category: part.category,
          status: 'printable',
          reason: null,
          included: true,
          color_code: color.code,
          color_name: color.name,
          color_hex: color.hex,
          quantity: qty,
        },
      ];
    });
  };

  const handleSaveCustomPreset = (name: string) => {
    const preset: FitPreset = {
      id: `custom-${Date.now()}`,
      name,
      description: 'Saved locally',
      settings: { ...fitSettings },
      isCustom: true,
    };
    setCustomPresets((prev) => [...prev, preset]);
    showToast(`Saved fit preset "${name}"`);
  };

  const handleSignedOut = () => {
    setCurrentUser(null);
    setConfig(null);
    setShowAccountModal(false);
    setTab('start');
    refreshAuth();
    showToast('Signed out');
  };

  if (bootError) {
    return (
      <div className="wrap" style={{ paddingTop: 64, textAlign: 'center' }}>
        <div className="card" style={{ padding: 36, maxWidth: 520, margin: '0 auto' }}>
          <h2 style={{ marginBottom: 10 }}>Backend unavailable</h2>
          <p className="muted small">{bootError}</p>
        </div>
      </div>
    );
  }

  if (!authStatus) {
    return (
      <div className="wrap" style={{ paddingTop: 96, textAlign: 'center' }}>
        <div className="stud-badge" style={{ margin: '0 auto 14px' }}>
          <Blocks size={20} />
        </div>
        <h2>Connecting to BrickFit…</h2>
      </div>
    );
  }

  if (!currentUser) {
    return (
      <>
        <AuthGateView
          authStatus={authStatus}
          onAuthenticated={(user) => {
            setCurrentUser(user);
            setAuthStatus((prev) =>
              prev ? { ...prev, authenticated: true, needs_setup: false, user } : prev
            );
          }}
          onToast={showToast}
        />
        {toast && (
          <div className="toast" role="status">
            <span style={{ width: 9, height: 9, borderRadius: '50%', background: 'var(--brand)', display: 'inline-block' }} />
            {toast}
          </div>
        )}
      </>
    );
  }

  if (health && !health.ldraw_ready && (health.ldraw_status === 'downloading' || health.ldraw_status === 'extracting' || health.ldraw_status === 'indexing')) {
    return (
      <div className="wrap" style={{ paddingTop: 96, maxWidth: 520 }}>
        <div className="card" style={{ padding: 32, textAlign: 'center' }}>
          <div className="stud-badge" style={{ margin: '0 auto 14px' }}>
            <Blocks size={20} />
          </div>
          <h2 style={{ marginBottom: 8 }}>Preparing LDraw Parts Library</h2>
          <p className="small muted" style={{ marginBottom: 18 }}>
            {health.ldraw_status === 'downloading' && `Downloading official LDraw complete.zip (CC BY 4.0)… ${health.download_pct}%`}
            {health.ldraw_status === 'extracting' && 'Extracting 25,000+ part files safely…'}
            {health.ldraw_status === 'indexing' && 'Building SQLite search index…'}
          </p>
          <div style={{ width: '100%', height: 10, borderRadius: 999, background: 'var(--soft)', overflow: 'hidden', border: '1px solid var(--line)' }}>
            <div
              style={{
                width: `${health.ldraw_status === 'downloading' ? health.download_pct : 100}%`,
                height: '100%',
                background: 'var(--brand)',
                transition: 'width 0.3s ease',
              }}
            />
          </div>
          <p className="xs muted" style={{ marginTop: 12 }}>
            This happens only once on first container boot — saved permanently in your Docker volume.
          </p>
        </div>
      </div>
    );
  }

  if (!config) {
    return (
      <div className="wrap" style={{ paddingTop: 96, textAlign: 'center' }}>
        <div className="stud-badge" style={{ margin: '0 auto 14px' }}>
          <Blocks size={20} />
        </div>
        <h2>Loading BrickFit workspace…</h2>
      </div>
    );
  }

  const navItems: { id: AppTab; label: string; icon: React.ReactNode; badge?: number }[] = [
    { id: 'start', label: 'Start', icon: <FolderOpen size={15} /> },
    { id: 'project', label: 'Project', icon: <Layers size={15} />, badge: activePieceCount || undefined },
    { id: 'catalog', label: 'Part Picker', icon: <Blocks size={15} /> },
    { id: 'fit', label: 'Fit & Calibration', icon: <SlidersHorizontal size={15} /> },
    { id: 'plates', label: 'Plates & Export', icon: <Download size={15} /> },
    { id: 'filaments', label: 'Filament Shelf', icon: <Palette size={15} />, badge: filaments.length },
    { id: 'refit', label: 'Refit STL', icon: <Wrench size={15} /> },
  ];
  if (currentUser.role === 'admin') {
    navItems.push({ id: 'admin', label: 'Users', icon: <Shield size={15} /> });
  }

  return (
    <div>
      {/* Sticky BrickFit Header */}
      <header className="app-header">
        <div className="wrap header-inner">
          <button
            type="button"
            className="brand-mark"
            onClick={() => setTab('start')}
            aria-label="BrickFit Home"
          >
            <svg width="34" height="34" viewBox="0 0 34 34" aria-hidden="true">
              <rect width="34" height="34" rx="8" fill="#1C2026" />
              <g className="brand-stud-1">
                <rect x="8.5" y="7.5" width="6.5" height="5" rx="1.2" fill="#2EE6A6" />
              </g>
              <g className="brand-stud-2">
                <rect x="19" y="7.5" width="6.5" height="5" rx="1.2" fill="#2EE6A6" />
              </g>
              <rect x="5" y="12" width="24" height="12.5" rx="2.5" fill="#2EE6A6" />
              <rect x="5" y="21.5" width="24" height="3" rx="1.2" fill="#0B6B4A" opacity="0.5" />
              <path d="M9 27.5v2M17 26.8v2.7M25 27.5v2M9 28.5h16" stroke="#F4F3F0" strokeWidth="1.3" strokeLinecap="round" opacity="0.82" />
            </svg>
            <span className="brand-wordmark">BRICKFIT</span>
          </button>

          <nav className="tab-nav" aria-label="Primary workspace navigation">
            {navItems.map((n) => (
              <button
                key={n.id}
                type="button"
                id={`nav-${n.id}`}
                className={`tab-btn ${tab === n.id ? 'active' : ''}`}
                onClick={() => setTab(n.id)}
              >
                {n.icon}
                <span>{n.label}</span>
                {n.badge !== undefined && <span className="tab-pill tabular">{n.badge}</span>}
              </button>
            ))}
          </nav>

          <div className="flex-row" style={{ gap: 8 }}>
            <button
              type="button"
              id="account-menu-btn"
              className="btn btn-plain btn-sm"
              onClick={() => setShowAccountModal(true)}
              title="Account security & sign out"
            >
              <UserCircle2 size={15} />
              <span>{currentUser.username}</span>
            </button>
            <div className="header-cta-desktop">
              {activePieceCount > 0 ? (
                <button
                  type="button"
                  className="btn btn-studs btn-sm"
                  onClick={() => setTab('plates')}
                >
                  <Download size={14} />
                  Export .3mf
                </button>
              ) : (
                <button
                  type="button"
                  className="btn btn-studs btn-sm"
                  onClick={() => setTab('fit')}
                >
                  <Ruler size={14} />
                  Fit Test
                </button>
              )}
            </div>
          </div>
        </div>
      </header>

      {/* Main Workspace */}
      <main className="wrap app-main">
        {tab === 'start' && (
          <StartImportView
            stats={config.stats}
            samples={samples}
            recentProjects={recentProjects}
            onLoadProject={handleLoadProject}
            onDeleteRecent={(id) => setRecentProjects((prev) => prev.filter((r) => r.id !== id))}
            onNavigate={setTab}
            onToast={showToast}
          />
        )}
        {tab === 'project' && (
          <ProjectPartsView
            projectName={projectName}
            onRenameProject={setProjectName}
            items={items}
            onChangeItems={setItems}
            colors={config.colors}
            zoneColors={config.zone_colors}
            fitSettings={fitSettings}
            scalePercent={scalePercent}
            onNavigate={setTab}
            onToast={showToast}
          />
        )}
        {tab === 'catalog' && (
          <PartCatalogView
            colors={config.colors}
            zoneColors={config.zone_colors}
            fitSettings={fitSettings}
            scalePercent={scalePercent}
            onAddPart={handleAddCatalogPart}
            onToast={showToast}
          />
        )}
        {tab === 'fit' && (
          <FitCalibrationView
            schema={config.fit_settings_schema}
            defaults={config.default_fit_settings}
            presets={config.fit_presets}
            customPresets={customPresets}
            onSaveCustomPreset={handleSaveCustomPreset}
            onDeleteCustomPreset={(id) => setCustomPresets((p) => p.filter((x) => x.id !== id))}
            fitSettings={fitSettings}
            onChangeFitSettings={setFitSettings}
            scalePercent={scalePercent}
            onChangeScalePercent={setScalePercent}
            zoneColors={config.zone_colors}
            selectedPrinterId={selectedPrinterId}
            onToast={showToast}
          />
        )}
        {tab === 'plates' && (
          <PlateLayoutView
            projectName={projectName}
            items={items}
            brands={brands}
            selectedPrinterId={selectedPrinterId}
            onSelectPrinterId={setSelectedPrinterId}
            fitSettings={fitSettings}
            scalePercent={scalePercent}
            filaments={filaments}
            colorOverrides={colorOverrides}
            onNavigate={setTab}
            onToast={showToast}
          />
        )}
        {tab === 'filaments' && (
          <FilamentShelfView
            filaments={filaments}
            defaultFilaments={config.default_filaments}
            onChangeFilaments={setFilaments}
            colorOverrides={colorOverrides}
            onChangeOverrides={setColorOverrides}
            items={items}
            onToast={showToast}
          />
        )}
        {tab === 'refit' && (
          <RefitStlView
            schema={config.fit_settings_schema}
            fitSettings={fitSettings}
            onChangeFitSettings={setFitSettings}
            scalePercent={scalePercent}
            zoneColors={config.zone_colors}
            onToast={showToast}
          />
        )}
        {tab === 'admin' && currentUser.role === 'admin' && (
          <AdminUsersView currentUserId={currentUser.id} onToast={showToast} />
        )}
      </main>

      {/* Dark-Brick Stud Footer */}
      <footer className="app-footer">
        <div className="wrap footer-inner">
          <div>
            <strong>BRICKFIT</strong> · Precision 3D-printed brick studio · {config.stats.parts_count.toLocaleString()} LDraw parts ·{' '}
            {config.stats.printers_count} printers
          </div>
          <div style={{ color: '#9DA5B0', fontSize: '0.8rem' }}>
            Part geometry from the LDraw Parts Library (CC BY 4.0). Independent software; LEGO® is a trademark of the LEGO Group, which does not sponsor, authorize, or endorse this app.
          </div>
        </div>
      </footer>

      {showAccountModal && (
        <AccountModal
          user={currentUser}
          onClose={() => setShowAccountModal(false)}
          onSignedOut={handleSignedOut}
          onToast={showToast}
        />
      )}

      {toast && (
        <div className="toast" role="status">
          <span
            style={{
              width: 9,
              height: 9,
              borderRadius: '50%',
              background: 'var(--brand)',
              display: 'inline-block',
            }}
          />
          {toast}
        </div>
      )}
    </div>
  );
};
export default App;
