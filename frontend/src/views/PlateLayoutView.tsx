import React, { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Download, Package } from 'lucide-react';
import type {
  AppTab,
  FilamentSpool,
  FitSettings,
  PlatePlan,
  PrinterBrandGroup,
  ProjectItem,
} from '../types';
import { downloadProject3mf, downloadProjectStlZip, packPlates } from '../api';
import { PlatePreview3D } from '../components/PlatePreview3D';

interface PlateLayoutViewProps {
  projectName: string;
  items: ProjectItem[];
  brands: PrinterBrandGroup[];
  selectedPrinterId: string;
  onSelectPrinterId: (id: string) => void;
  fitSettings: FitSettings;
  scalePercent: number;
  filaments: FilamentSpool[];
  colorOverrides: Record<string, string>;
  onNavigate: (tab: AppTab) => void;
  onToast: (msg: string) => void;
}

export const PlateLayoutView: React.FC<PlateLayoutViewProps> = ({
  projectName,
  items,
  brands,
  selectedPrinterId,
  onSelectPrinterId,
  fitSettings,
  scalePercent,
  filaments,
  colorOverrides,
  onNavigate,
  onToast,
}) => {
  const [sortByColor, setSortByColor] = useState(true);
  const [spacingMm, setSpacingMm] = useState(2.5);
  const [marginMm, setMarginMm] = useState(4.0);
  const [useCustomBed, setUseCustomBed] = useState(false);
  const [customW, setCustomW] = useState(220);
  const [customD, setCustomD] = useState(220);
  const [customName, setCustomName] = useState('Custom Printer');

  const [plan, setPlan] = useState<PlatePlan | null>(null);
  const [activePlateIdx, setActivePlateIdx] = useState(0);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState<string | null>(null);

  const printableItems = useMemo(
    () =>
      items
        .filter((i) => i.included && i.status !== 'unsupported' && i.resolved_part_id)
        .map((i) => ({
          part_id: i.resolved_part_id!,
          color_code: i.color_code,
          quantity: i.quantity,
        })),
    [items]
  );

  const buildPayload = () => ({
    printer_id: useCustomBed ? null : selectedPrinterId,
    custom_bed: useCustomBed
      ? { width: customW, depth: customD, name: customName, slicer: 'orca' as const }
      : null,
    items: printableItems,
    fit_settings: fitSettings,
    scale_percent: scalePercent,
    sort_by_color: sortByColor,
    spacing_mm: spacingMm,
    margin_mm: marginMm,
    filaments,
    color_overrides: colorOverrides,
    project_name: projectName.trim() || 'brickfit-project',
  });

  useEffect(() => {
    if (printableItems.length === 0) {
      setPlan(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    packPlates(buildPayload())
      .then((res) => {
        if (!cancelled) {
          setPlan(res);
          setActivePlateIdx((idx) => (idx >= res.plates.length ? 0 : idx));
        }
      })
      .catch((e) => {
        if (!cancelled) onToast(e instanceof Error ? e.message : 'Packing failed');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    printableItems,
    selectedPrinterId,
    useCustomBed,
    customW,
    customD,
    customName,
    sortByColor,
    spacingMm,
    marginMm,
    scalePercent,
    filaments,
    colorOverrides,
  ]);

  if (printableItems.length === 0) {
    return (
      <div className="card" style={{ padding: 48, textAlign: 'center' }}>
        <h2 style={{ marginBottom: 8 }}>No parts selected for plating</h2>
        <p className="muted" style={{ marginBottom: 18 }}>
          Import a parts list or pick pieces from the LDraw catalog first.
        </p>
        <div className="wrap-row" style={{ justifyContent: 'center' }}>
          <button type="button" className="btn btn-studs" onClick={() => onNavigate('start')}>
            Import parts list
          </button>
          <button type="button" className="btn btn-plain" onClick={() => onNavigate('catalog')}>
            Open Part Picker
          </button>
        </div>
      </div>
    );
  }

  const activePlate = plan?.plates[activePlateIdx] || null;
  const slicerLabel =
    plan?.printer.slicer === 'bambu' ? 'Bambu Studio .3mf' : 'OrcaSlicer .3mf';

  return (
    <div className="stack" style={{ gap: 18 }}>
      {/* Top Printer & Export Controls */}
      <div className="card" style={{ padding: 18 }}>
        <div className="flex-between" style={{ flexWrap: 'wrap', gap: 14 }}>
          <div className="stack-sm" style={{ gap: 6, flex: 1, minWidth: 260 }}>
            <label htmlFor="printer-select" className="xs muted" style={{ fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
              Printer bed (122 profiles · 17 brands)
            </label>
            <div className="flex-row" style={{ flexWrap: 'wrap', gap: 8 }}>
              <select
                id="printer-select"
                className="select"
                disabled={useCustomBed}
                value={selectedPrinterId}
                onChange={(e) => onSelectPrinterId(e.target.value)}
                style={{ maxWidth: 320, fontWeight: 700 }}
              >
                {brands.map((b) => (
                  <optgroup key={b.brand} label={b.brand}>
                    {b.printers.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.brand} {p.model} ({(p.area[2] - p.area[0]).toFixed(0)}×{(p.area[3] - p.area[1]).toFixed(0)} mm)
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
              <label className="flex-row small muted" style={{ cursor: 'pointer', gap: 6 }}>
                <input
                  type="checkbox"
                  checked={useCustomBed}
                  onChange={(e) => setUseCustomBed(e.target.checked)}
                />
                Custom bed
              </label>
              <span className="status-pill status-violet">{slicerLabel}</span>
            </div>
            {useCustomBed && (
              <div className="flex-row" style={{ gap: 8, marginTop: 4, flexWrap: 'wrap' }}>
                <input className="input" style={{ width: 170, padding: '6px 9px' }} value={customName} onChange={(e) => setCustomName(e.target.value)} placeholder="Printer name" />
                <input type="number" className="input mono" style={{ width: 90, padding: '6px 9px' }} value={customW} onChange={(e) => setCustomW(Number(e.target.value) || 200)} min={80} max={1000} />
                <span className="muted">×</span>
                <input type="number" className="input mono" style={{ width: 90, padding: '6px 9px' }} value={customD} onChange={(e) => setCustomD(Number(e.target.value) || 200)} min={80} max={1000} />
                <span className="xs muted">mm</span>
              </div>
            )}
          </div>

          <div className="wrap-row" style={{ gap: 10 }}>
            <button
              type="button"
              className="btn btn-studs btn-lg"
              disabled={exporting !== null || !plan || plan.plates.length === 0}
              onClick={async () => {
                setExporting('3mf');
                try {
                  await downloadProject3mf(buildPayload());
                  onToast(`Exported ${plan?.plates.length} plates as ${slicerLabel}`);
                } catch (e) {
                  onToast(e instanceof Error ? e.message : '3MF export failed');
                } finally {
                  setExporting(null);
                }
              }}
            >
              <Download size={18} />
              {exporting === '3mf' ? 'Building .3mf…' : `Export ${slicerLabel}`}
            </button>
            <button
              type="button"
              className="btn btn-plain"
              disabled={exporting !== null || !plan || plan.plates.length === 0}
              onClick={async () => {
                setExporting('zip');
                try {
                  await downloadProjectStlZip(buildPayload());
                  onToast('Downloaded organized STL ZIP archive');
                } catch (e) {
                  onToast(e instanceof Error ? e.message : 'ZIP export failed');
                } finally {
                  setExporting(null);
                }
              }}
            >
              <Package size={16} />
              {exporting === 'zip' ? 'Zipping…' : 'STL ZIP'}
            </button>
          </div>
        </div>

        {/* Packing Options Row */}
        <div
          className="wrap-row"
          style={{ marginTop: 14, paddingTop: 14, borderTop: '1px solid var(--line)', gap: 18 }}
        >
          <label className="flex-row small" style={{ cursor: 'pointer', fontWeight: 700, gap: 6 }}>
            <input
              type="checkbox"
              checked={sortByColor}
              onChange={(e) => setSortByColor(e.target.checked)}
            />
            One plate per color
          </label>
          <label className="flex-row small muted" style={{ gap: 8 }}>
            Spacing
            <input
              type="number"
              step={0.5}
              min={0.5}
              max={15}
              value={spacingMm}
              onChange={(e) => setSpacingMm(Math.max(0.5, Number(e.target.value) || 2.5))}
              className="input mono"
              style={{ width: 68, padding: '4px 7px' }}
            />
            mm
          </label>
          <label className="flex-row small muted" style={{ gap: 8 }}>
            Margin
            <input
              type="number"
              step={1}
              min={0}
              max={20}
              value={marginMm}
              onChange={(e) => setMarginMm(Math.max(0, Number(e.target.value) || 4.0))}
              className="input mono"
              style={{ width: 68, padding: '4px 7px' }}
            />
            mm
          </label>
          <span className="xs status-pill status-neutral tabular">Scale: {scalePercent}%</span>
          {loading && <span className="xs muted" style={{ fontWeight: 750 }}>Repacking plates…</span>}
        </div>
      </div>

      {/* Summary Metrics Strip */}
      {plan && (
        <div className="grid-4">
          <div className="card" style={{ padding: 14 }}>
            <div className="xs muted" style={{ fontWeight: 700 }}>Build plates</div>
            <div className="mono tabular" style={{ fontSize: '1.6rem', fontWeight: 900 }}>
              {plan.summary.plate_count} {plan.summary.plate_count === 1 ? 'plate' : 'plates'}
            </div>
          </div>
          <div className="card" style={{ padding: 14 }}>
            <div className="xs muted" style={{ fontWeight: 700 }}>Total pieces</div>
            <div className="mono tabular" style={{ fontSize: '1.6rem', fontWeight: 900 }}>
              {plan.summary.piece_count} pcs
            </div>
          </div>
          <div className="card" style={{ padding: 14 }}>
            <div className="xs muted" style={{ fontWeight: 700 }}>Estimated filament</div>
            <div className="mono tabular" style={{ fontSize: '1.6rem', fontWeight: 900 }}>
              {plan.summary.total_weight_g.toFixed(1)} g
            </div>
          </div>
          <div className="card" style={{ padding: 14 }}>
            <div className="xs muted" style={{ fontWeight: 700 }}>Estimated print time</div>
            <div className="mono tabular" style={{ fontSize: '1.6rem', fontWeight: 900 }}>
              {plan.summary.total_time_min >= 60
                ? `${Math.floor(plan.summary.total_time_min / 60)}h ${plan.summary.total_time_min % 60}m`
                : `${plan.summary.total_time_min} min`}
            </div>
          </div>
        </div>
      )}

      {plan && plan.oversized.length > 0 && (
        <div className="card" style={{ padding: 14, background: '#FDECEA', borderColor: '#F3B7AE', color: 'var(--error-deep)' }}>
          <div className="flex-row" style={{ gap: 8, fontWeight: 750 }}>
            <AlertTriangle size={18} />
            {plan.oversized.length} piece(s) exceeded this printer&apos;s bed area and were skipped.
          </div>
        </div>
      )}

      {/* Plate Selector Tabs + 2D/3D Preview */}
      {plan && plan.plates.length > 0 && (
        <div className="stack-sm">
          <div className="scroll-chips">
            {plan.plates.map((pl, idx) => (
              <button
                key={pl.plate_index}
                type="button"
                className={`tile-chip ${activePlateIdx === idx ? 'active' : ''}`}
                onClick={() => setActivePlateIdx(idx)}
              >
                <span className="swatch-dot" style={{ background: pl.color_hex, width: 12, height: 12 }} />
                <span>{pl.name}</span>
                <span className="xs" style={{ opacity: 0.72 }}>
                  ({pl.piece_count})
                </span>
              </button>
            ))}
          </div>

          <div className="split-studio" style={{ gridTemplateColumns: 'minmax(0, 1.5fr) minmax(0, 0.75fr)' }}>
            <PlatePreview3D plate={activePlate} area={plan.area} excludes={plan.exclude} />

            {/* Selected Plate Sidebar: Filament Spool Match + Parts Breakdown */}
            {activePlate && (
              <div className="card" style={{ padding: 16 }}>
                <div className="stack" style={{ gap: 14 }}>
                  <div>
                    <h3 style={{ marginBottom: 4 }}>{activePlate.name}</h3>
                    <div className="wrap-row xs">
                      <span className="status-pill status-neutral tabular">{activePlate.piece_count} pieces</span>
                      <span className="status-pill status-neutral tabular">{activePlate.weight_g.toFixed(1)} g PLA</span>
                      <span className={`status-pill ${activePlate.supports_needed ? 'status-similar' : 'status-printable'}`}>
                        {activePlate.supports_needed ? 'Supports recommended' : 'No supports'}
                      </span>
                    </div>
                  </div>

                  {activePlate.matched_spool?.spool && (
                    <div className="card-soft" style={{ padding: 12 }}>
                      <div className="xs muted" style={{ fontWeight: 800, textTransform: 'uppercase', marginBottom: 6 }}>
                        Load this spool
                      </div>
                      <div className="flex-row" style={{ gap: 10 }}>
                        <span
                          className="swatch-dot"
                          style={{ width: 28, height: 28, background: activePlate.matched_spool.spool.hex }}
                        />
                        <div>
                          <div style={{ fontWeight: 800, fontSize: '0.92rem' }}>
                            {activePlate.matched_spool.spool.brand} {activePlate.matched_spool.spool.name}
                          </div>
                          <div className="xs muted">
                            {activePlate.matched_spool.spool.material} · ΔE{' '}
                            {activePlate.matched_spool.delta_e} ({activePlate.matched_spool.quality})
                          </div>
                        </div>
                      </div>
                    </div>
                  )}

                  <div>
                    <div className="xs muted" style={{ fontWeight: 800, textTransform: 'uppercase', marginBottom: 6 }}>
                      Parts on this plate
                    </div>
                    <div className="stack-sm" style={{ maxHeight: 280, overflowY: 'auto' }}>
                      {Object.entries(
                        activePlate.placements.reduce<Record<string, { name: string; count: number }>>(
                          (acc, p) => {
                            if (!acc[p.part_id]) acc[p.part_id] = { name: p.name, count: 0 };
                            acc[p.part_id].count += 1;
                            return acc;
                          },
                          {}
                        )
                      ).map(([pid, info]) => (
                        <div
                          key={pid}
                          className="flex-between xs"
                          style={{ padding: '6px 8px', background: 'var(--soft)', borderRadius: 7 }}
                        >
                          <span>
                            <strong className="mono">{pid}</strong> {info.name}
                          </span>
                          <strong className="tabular">×{info.count}</strong>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
