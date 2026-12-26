import React, { useEffect, useRef, useState } from 'react';
import { Download, Upload } from 'lucide-react';
import type {
  DecodedMesh,
  FitSettingSpec,
  FitSettings,
  RefitSample,
} from '../types';
import {
  downloadRefitStl,
  fetchRefitMesh,
  fetchRefitSamples,
  uploadRefitStl,
} from '../api';
import { ThreePartViewer } from '../components/ThreePartViewer';

interface RefitStlViewProps {
  schema: FitSettingSpec[];
  fitSettings: FitSettings;
  onChangeFitSettings: (next: FitSettings) => void;
  scalePercent: number;
  zoneColors: string[];
  onToast: (msg: string) => void;
}

export const RefitStlView: React.FC<RefitStlViewProps> = ({
  schema,
  fitSettings,
  onChangeFitSettings,
  scalePercent,
  zoneColors,
  onToast,
}) => {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [samples, setSamples] = useState<RefitSample[]>([]);
  const [refitId, setRefitId] = useState<string | null>(null);
  const [rawDims, setRawDims] = useState<[number, number, number] | null>(null);
  const [mesh, setMesh] = useState<DecodedMesh | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    fetchRefitSamples()
      .then(setSamples)
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!refitId) return;
    let cancelled = false;
    setLoading(true);
    fetchRefitMesh(refitId, fitSettings, scalePercent)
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
  }, [refitId, fitSettings, scalePercent]);

  const handleUpload = async (file?: File, sampleId?: string) => {
    setLoading(true);
    try {
      const res = await uploadRefitStl(file, sampleId);
      setRefitId(res.refit_id);
      if (res.meta.raw_dimensions_mm) {
        setRawDims(res.meta.raw_dimensions_mm);
      } else {
        setRawDims(res.meta.dimensions_mm);
      }
      onToast(`Detected ${res.meta.active_zones.length} fit zones in ${res.meta.filename}`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Failed to parse STL');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div>
        <h1>Refit your own brick STLs</h1>
        <p className="muted small">
          Already have brick STL files that print too loose or too tight? Upload any STL and BrickFit will
          geometrically detect its studs, walls, underside tubes, and holes — then shift every zone cleanly.
        </p>
      </div>

      {/* Upload + Built-in Uncompensated Samples */}
      <div className="grid-2">
        <div className="card" style={{ padding: 18 }}>
          <input
            ref={fileRef}
            type="file"
            accept=".stl"
            style={{ display: 'none' }}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) handleUpload(f);
              e.target.value = '';
            }}
          />
          <div className="dropzone" onClick={() => fileRef.current?.click()} style={{ padding: '26px 18px' }}>
            <Upload size={28} style={{ color: 'var(--violet)', marginBottom: 6 }} />
            <h3 style={{ marginBottom: 4 }}>Upload an .stl brick file</h3>
            <p className="xs muted">Binary or ASCII STL. Runs locally in memory.</p>
          </div>
        </div>

        <div className="card" style={{ padding: 18 }}>
          <h3 style={{ marginBottom: 10 }}>Or try an uncompensated sample STL</h3>
          <div className="stack-sm">
            {samples.map((s) => (
              <button
                key={s.id}
                type="button"
                className="btn btn-plain btn-sm"
                style={{ justifyContent: 'space-between', textAlign: 'left', padding: '10px 12px' }}
                onClick={() => handleUpload(undefined, s.id)}
              >
                <span>
                  <strong style={{ display: 'block' }}>{s.name}</strong>
                  <span className="xs muted" style={{ fontWeight: 500 }}>{s.description}</span>
                </span>
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Interactive Refit Studio */}
      {refitId && (
        <div className="split-fit">
          <div className="stack" style={{ gap: 12 }}>
            <div className="card" style={{ padding: 16 }}>
              <div className="flex-between" style={{ marginBottom: 12, flexWrap: 'wrap', gap: 8 }}>
                <div>
                  <h3>{mesh?.meta.filename || 'Uploaded STL'}</h3>
                  {rawDims && mesh && (() => {
                    const exact = mesh.meta.dimensions_exact_mm ?? mesh.meta.dimensions_mm;
                    return (
                      <div className="xs mono muted">
                        Raw: {rawDims[0].toFixed(2)} × {rawDims[1].toFixed(2)} × {rawDims[2].toFixed(2)} mm →{' '}
                        <strong style={{ color: 'var(--ink)' }}>
                          Refitted: {exact[0].toFixed(2)} × {exact[1].toFixed(2)} × {exact[2].toFixed(2)} mm
                        </strong>
                      </div>
                    );
                  })()}
                </div>
                <button
                  type="button"
                  className="btn btn-studs btn-sm"
                  onClick={() =>
                    downloadRefitStl(refitId, fitSettings, scalePercent)
                      .then(() => onToast('Downloaded refitted STL'))
                      .catch(() => onToast('Refit export failed'))
                  }
                >
                  <Download size={14} />
                  Download refitted .stl
                </button>
              </div>
              <ThreePartViewer
                mesh={mesh}
                loading={loading}
                zoneColors={zoneColors}
                height={380}
                defaultMode="zones"
              />
            </div>
          </div>

          <div className="card" style={{ padding: 16 }}>
            <h3 style={{ marginBottom: 12 }}>Adjust detected fit zones</h3>
            <div className="stack" style={{ gap: 12 }}>
              {schema.slice(0, 8).map((spec) => {
                const val = fitSettings[spec.key] ?? spec.default;
                const zColor = zoneColors[spec.zone_id];
                const isDetected = mesh?.meta.active_zones.some((a) => a.zone_id === spec.zone_id);
                return (
                  <div key={spec.key} style={{ opacity: isDetected ? 1 : 0.45 }}>
                    <div className="flex-between">
                      <span className="flex-row" style={{ gap: 6 }}>
                        <span style={{ width: 11, height: 11, borderRadius: 3, background: zColor }} />
                        <strong className="small">{spec.name}</strong>
                        {isDetected && <span className="status-pill status-printable" style={{ padding: '1px 6px', fontSize: '0.68rem' }}>Detected</span>}
                      </span>
                      <span className="mono tabular xs" style={{ fontWeight: 800 }}>
                        {val >= 0 ? '+' : ''}
                        {val.toFixed(3)} mm
                      </span>
                    </div>
                    <input
                      type="range"
                      min={spec.min}
                      max={spec.max}
                      step={spec.step}
                      value={val}
                      onChange={(e) =>
                        onChangeFitSettings({ ...fitSettings, [spec.key]: parseFloat(e.target.value) })
                      }
                      className="stud-slider"
                      style={{ ['--slider-color' as string]: zColor }}
                    />
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
