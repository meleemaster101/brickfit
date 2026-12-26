import React, { useEffect, useMemo, useState } from 'react';
import { Download, RotateCcw, Save, Trash2 } from 'lucide-react';
import type {
  DecodedMesh,
  FitPreset,
  FitSettingSpec,
  FitSettings,
} from '../types';
import { downloadFitTest, fetchFitTestMesh, fetchPartMesh } from '../api';
import { FitSimulatorSVG } from '../components/FitSimulatorSVG';
import { ThreePartViewer } from '../components/ThreePartViewer';

interface FitCalibrationViewProps {
  schema: FitSettingSpec[];
  defaults: FitSettings;
  presets: FitPreset[];
  customPresets: FitPreset[];
  onSaveCustomPreset: (name: string) => void;
  onDeleteCustomPreset: (id: string) => void;
  fitSettings: FitSettings;
  onChangeFitSettings: (next: FitSettings) => void;
  scalePercent: number;
  onChangeScalePercent: (scale: number) => void;
  zoneColors: string[];
  selectedPrinterId: string;
  onToast: (msg: string) => void;
}

const PREVIEW_TARGETS = [
  { id: 'fit-quick', label: 'Fit Test (Quick 5-Step)', kind: 'fit', mode: 'quick' as const },
  { id: 'fit-full', label: 'Fit Test (Full 13-Zone)', kind: 'fit', mode: 'full' as const },
  { id: '3001', label: '3001 Brick 2×4', kind: 'part' },
  { id: '3700', label: '3700 Technic 1×2', kind: 'part' },
  { id: '32062', label: '32062 Axle 2', kind: 'part' },
  { id: '2780', label: '2780 Pin', kind: 'part' },
  { id: '2555', label: '2555 Tile w/ Clip', kind: 'part' },
  { id: '14417', label: '14417 Ball Joint', kind: 'part' },
  { id: '30383', label: '30383 Hinge', kind: 'part' },
];

const SAMPLE_OFFSETS = [-0.05, -0.025, 0.0, 0.025, 0.05];

export const FitCalibrationView: React.FC<FitCalibrationViewProps> = ({
  schema,
  defaults,
  presets,
  customPresets,
  onSaveCustomPreset,
  onDeleteCustomPreset,
  fitSettings,
  onChangeFitSettings,
  scalePercent,
  onChangeScalePercent,
  zoneColors,
  selectedPrinterId,
  onToast,
}) => {
  const [previewId, setPreviewId] = useState('3001');
  const [mesh, setMesh] = useState<DecodedMesh | null>(null);
  const [loading, setLoading] = useState(false);
  const [presetName, setPresetName] = useState('');
  const [bestSample, setBestSample] = useState<number>(3);
  const [debouncedFit, setDebouncedFit] = useState(fitSettings);
  const [debouncedScale, setDebouncedScale] = useState(scalePercent);

  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedFit(fitSettings);
      setDebouncedScale(scalePercent);
    }, 90);
    return () => clearTimeout(t);
  }, [fitSettings, scalePercent]);

  useEffect(() => {
    const target = PREVIEW_TARGETS.find((t) => t.id === previewId) || PREVIEW_TARGETS[0];
    let cancelled = false;
    setLoading(true);
    const promise =
      target.kind === 'fit'
        ? fetchFitTestMesh(target.mode!, debouncedFit, Math.min(500, debouncedScale))
        : fetchPartMesh(target.id, debouncedFit, debouncedScale);

    promise
      .then((m) => {
        if (!cancelled) setMesh(m);
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [previewId, debouncedFit, debouncedScale]);

  const grouped = useMemo(() => {
    const map = new Map<string, FitSettingSpec[]>();
    for (const s of schema) {
      if (!map.has(s.group)) map.set(s.group, []);
      map.get(s.group)!.push(s);
    }
    return Array.from(map.entries());
  }, [schema]);

  const updateKey = (key: string, val: number) => {
    onChangeFitSettings({ ...fitSettings, [key]: Math.round(val * 1000) / 1000 });
  };

  const applyTestSample = (sampleNum: number) => {
    const off = SAMPLE_OFFSETS[sampleNum - 1] ?? 0;
    setBestSample(sampleNum);
    onChangeFitSettings({
      ...fitSettings,
      studs: Math.round((fitSettings.studs + off) * 1000) / 1000,
      underside_tubes: Math.round((fitSettings.underside_tubes + off) * 1000) / 1000,
      pin_holes: Math.round((fitSettings.pin_holes + off * 2) * 1000) / 1000,
      axle_holes: Math.round((fitSettings.axle_holes + off * 2) * 1000) / 1000,
    });
    onToast(
      `Applied Fit Test #${sampleNum} (${off >= 0 ? '+' : ''}${off.toFixed(3)} mm offset) to studs, tubes & holes`
    );
  };

  const fitMode = previewId === 'fit-full' ? 'full' : 'quick';

  return (
    <div className="split-fit">
      {/* Left Column: Simulator + Presets + Scale + 13 Fit Sliders */}
      <div className="stack" style={{ gap: 18 }}>
        <div className="stack-sm">
          <h1>Why printed bricks don&apos;t clutch</h1>
          <p className="muted small">
            A stud grips within about 0.1 mm. Printers miss in different directions: studs print thin while
            outer walls print fat and holes print small. Adjust each of the 13 surfaces independently below.
          </p>
        </div>

        <FitSimulatorSVG
          studDeltaMm={fitSettings.studs ?? 0.085}
          onChangeStudDelta={(v) => updateKey('studs', v)}
        />

        {/* Presets & Print Scale */}
        <div className="card" style={{ padding: 16 }}>
          <div className="stack-sm" style={{ gap: 12 }}>
            <div className="flex-between" style={{ flexWrap: 'wrap', gap: 8 }}>
              <h3>Fit presets &amp; scale</h3>
              <button
                type="button"
                className="btn btn-plain btn-sm"
                onClick={() => {
                  onChangeFitSettings({ ...defaults });
                  onChangeScalePercent(100);
                  onToast('Reset to Bambu PLA defaults (100%)');
                }}
              >
                <RotateCcw size={13} />
                Reset defaults
              </button>
            </div>

            <div className="wrap-row" style={{ gap: 6 }}>
              {presets.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  className="tile-chip xs"
                  title={p.description}
                  onClick={() => {
                    onChangeFitSettings({ ...p.settings });
                    onToast(`Loaded preset: ${p.name}`);
                  }}
                >
                  {p.name}
                </button>
              ))}
              {customPresets.map((p) => (
                <span key={p.id} className="flex-row" style={{ gap: 2 }}>
                  <button
                    type="button"
                    className="tile-chip xs"
                    onClick={() => {
                      onChangeFitSettings({ ...p.settings });
                      onToast(`Loaded preset: ${p.name}`);
                    }}
                  >
                    {p.name}
                  </button>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    style={{ padding: '4px 6px' }}
                    onClick={() => onDeleteCustomPreset(p.id)}
                    title="Delete saved preset"
                  >
                    <Trash2 size={12} />
                  </button>
                </span>
              ))}
            </div>

            <div className="flex-row" style={{ gap: 8 }}>
              <input
                type="text"
                className="input"
                placeholder="Save current 13 numbers as preset (e.g. Elegoo Matte PLA)…"
                value={presetName}
                onChange={(e) => setPresetName(e.target.value)}
                style={{ padding: '7px 10px', fontSize: '0.85rem' }}
              />
              <button
                type="button"
                className="btn btn-plain btn-sm"
                disabled={!presetName.trim()}
                onClick={() => {
                  onSaveCustomPreset(presetName.trim());
                  setPresetName('');
                }}
              >
                <Save size={14} />
                Save
              </button>
            </div>

            <div style={{ paddingTop: 6, borderTop: '1px solid var(--line)' }}>
              <div className="flex-between">
                <label htmlFor="print-scale-slider" style={{ fontWeight: 750, fontSize: '0.88rem' }}>
                  Print scale
                </label>
                <span className="mono tabular" style={{ fontWeight: 850 }}>
                  {scalePercent}%
                </span>
              </div>
              <input
                id="print-scale-slider"
                type="range"
                min={100}
                max={1000}
                step={25}
                value={scalePercent}
                onChange={(e) => onChangeScalePercent(Number(e.target.value))}
                className="stud-slider"
                style={{ ['--slider-color' as string]: '#5CC0F2' }}
              />
              <div className="flex-between xs muted">
                <span>100% (genuine brick size)</span>
                <span>1000% (giant display brick)</span>
              </div>
            </div>
          </div>
        </div>

        {/* All 13 Fit Setting Sliders */}
        {grouped.map(([groupName, specs]) => (
          <div key={groupName} className="card" style={{ padding: 16 }}>
            <h3 style={{ marginBottom: 12 }}>{groupName}</h3>
            <div className="stack" style={{ gap: 14 }}>
              {specs.map((spec) => {
                const val = fitSettings[spec.key] ?? spec.default;
                const zColor = zoneColors[spec.zone_id] || '#2EE6A6';
                const word = val >= 0 ? spec.pos_label : spec.neg_label;
                return (
                  <div key={spec.key}>
                    <div className="flex-between" style={{ gap: 8 }}>
                      <div className="flex-row" style={{ gap: 8 }}>
                        <span
                          style={{
                            width: 13,
                            height: 13,
                            borderRadius: 4,
                            background: zColor,
                            border: '1px solid #17191C22',
                            flexShrink: 0,
                          }}
                        />
                        <label htmlFor={`fit-${spec.key}`} style={{ fontWeight: 750, fontSize: '0.9rem' }}>
                          {spec.name}
                        </label>
                      </div>
                      <span className="mono tabular small" style={{ fontWeight: 800 }}>
                        {val >= 0 ? '+' : ''}
                        {val.toFixed(3)} mm{' '}
                        <span className="muted" style={{ fontWeight: 500 }}>
                          ({word})
                        </span>
                      </span>
                    </div>
                    <input
                      id={`fit-${spec.key}`}
                      type="range"
                      min={spec.min}
                      max={spec.max}
                      step={spec.step}
                      value={val}
                      onChange={(e) => updateKey(spec.key, parseFloat(e.target.value))}
                      className="stud-slider"
                      style={{ ['--slider-color' as string]: zColor }}
                    />
                    <p className="xs muted">{spec.help}</p>
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>

      {/* Right Column: Sticky Live 3D Preview + Fit Test Calibration Card */}
      <div className="stack" style={{ position: 'sticky', top: 84, gap: 16 }}>
        <div className="card" style={{ padding: 16 }}>
          <div className="flex-between" style={{ marginBottom: 10, flexWrap: 'wrap', gap: 8 }}>
            <h3>Live 3D zone preview</h3>
            <div className="wrap-row" style={{ gap: 5 }}>
              {PREVIEW_TARGETS.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  className={`tile-chip xs ${previewId === t.id ? 'active' : ''}`}
                  onClick={() => setPreviewId(t.id)}
                  style={{ padding: '4px 9px 6px', fontSize: '0.74rem' }}
                >
                  {t.label}
                </button>
              ))}
            </div>
          </div>
          <ThreePartViewer
            mesh={mesh}
            loading={loading}
            zoneColors={zoneColors}
            height={360}
            defaultMode="zones"
          />
        </div>

        {/* Fit Test Download & Sample Picker */}
        <div className="baseplate-sky" style={{ padding: 16 }}>
          <div className="card" style={{ padding: 16 }}>
            <div className="flex-between" style={{ flexWrap: 'wrap', gap: 8, marginBottom: 6 }}>
              <h3>Print the Fit Test (~1 hour)</h3>
              <span className="status-pill status-printable">Free · Any scale</span>
            </div>
            <p className="small muted" style={{ marginBottom: 12 }}>
              Prints 5 numbered stepped bricks (<code className="mono">1..5</code> pips on front). Press each
              onto a genuine brick, pick the best clutch, and apply it below.
            </p>
            <div className="wrap-row" style={{ gap: 8, marginBottom: 14 }}>
              <button
                type="button"
                className="btn btn-studs btn-sm"
                onClick={() => {
                  setPreviewId('fit-quick');
                  downloadFitTest({
                    mode: fitMode,
                    fitSettings,
                    scalePercent: Math.min(500, scalePercent),
                    format: '3mf',
                    printerId: selectedPrinterId,
                  })
                    .then(() => onToast(`Downloaded Fit Test (${fitMode}).3mf`))
                    .catch(() => onToast('Fit test export failed'));
                }}
              >
                <Download size={14} />
                Download Fit Test .3mf
              </button>
              <button
                type="button"
                className="btn btn-plain btn-sm"
                onClick={() =>
                  downloadFitTest({
                    mode: fitMode,
                    fitSettings,
                    scalePercent: Math.min(500, scalePercent),
                    format: 'stl',
                    printerId: selectedPrinterId,
                  })
                    .then(() => onToast(`Downloaded Fit Test (${fitMode}).stl`))
                    .catch(() => onToast('Fit test STL export failed'))
                }
              >
                <Download size={14} />
                Download .stl
              </button>
            </div>

            <div style={{ paddingTop: 12, borderTop: '1px solid var(--line)' }}>
              <div className="xs" style={{ fontWeight: 800, marginBottom: 6 }}>
                Which numbered brick clutched best?
              </div>
              <div className="wrap-row" style={{ gap: 6 }}>
                {[1, 2, 3, 4, 5].map((n) => {
                  const off = SAMPLE_OFFSETS[n - 1];
                  return (
                    <button
                      key={n}
                      type="button"
                      className={`tile-chip ${bestSample === n ? 'active' : ''}`}
                      onClick={() => applyTestSample(n)}
                    >
                      <strong>#{n}</strong>
                      <span className="mono xs">
                        {off >= 0 ? '+' : ''}
                        {off.toFixed(3)}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
