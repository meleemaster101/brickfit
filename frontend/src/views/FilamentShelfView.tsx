import React, { useEffect, useMemo, useState } from 'react';
import { Plus, RotateCcw, Trash2 } from 'lucide-react';
import type { FilamentSpool, ProjectItem, SpoolMatch } from '../types';
import { matchFilamentsApi } from '../api';

interface FilamentShelfViewProps {
  filaments: FilamentSpool[];
  defaultFilaments: FilamentSpool[];
  onChangeFilaments: (next: FilamentSpool[]) => void;
  colorOverrides: Record<string, string>;
  onChangeOverrides: (next: Record<string, string>) => void;
  items: ProjectItem[];
  onToast: (msg: string) => void;
}

export const FilamentShelfView: React.FC<FilamentShelfViewProps> = ({
  filaments,
  defaultFilaments,
  onChangeFilaments,
  colorOverrides,
  onChangeOverrides,
  items,
  onToast,
}) => {
  const [brand, setBrand] = useState('Bambu Lab');
  const [name, setName] = useState('');
  const [material, setMaterial] = useState('PLA');
  const [hex, setHex] = useState('#5CC0F2');
  const [weightG, setWeightG] = useState(1000);
  const [matches, setMatches] = useState<SpoolMatch[]>([]);

  const projectColorCodes = useMemo(() => {
    const set = new Set<number>();
    for (const it of items) {
      if (it.included && it.status !== 'unsupported') set.add(it.color_code);
    }
    return Array.from(set).sort((a, b) => a - b);
  }, [items]);

  useEffect(() => {
    if (projectColorCodes.length === 0) {
      setMatches([]);
      return;
    }
    matchFilamentsApi(projectColorCodes, filaments, colorOverrides)
      .then(setMatches)
      .catch(() => {});
  }, [projectColorCodes, filaments, colorOverrides]);

  const addSpool = (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    const id = `custom-${Date.now()}`;
    onChangeFilaments([
      ...filaments,
      { id, brand: brand.trim() || 'Generic', name: name.trim(), material, hex: hex.toUpperCase(), weight_g: weightG },
    ]);
    setName('');
    onToast(`Added ${brand} ${name.trim()} to Filament Shelf`);
  };

  const removeSpool = (id: string) => {
    onChangeFilaments(filaments.filter((f) => f.id !== id));
  };

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="flex-between" style={{ flexWrap: 'wrap', gap: 12 }}>
        <div>
          <h1>Filament shelf</h1>
          <p className="muted small">
            Track every spool you own. BrickFit matches each project color using perceptual CIEDE2000 ΔE
            distance and labels every exported plate with the exact spool to load.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-plain btn-sm"
          onClick={() => {
            onChangeFilaments(defaultFilaments);
            onChangeOverrides({});
            onToast('Restored 16 default Bambu PLA spools');
          }}
        >
          <RotateCcw size={14} />
          Restore default spools
        </button>
      </div>

      {/* Add Spool Form */}
      <form className="card" style={{ padding: 18 }} onSubmit={addSpool}>
        <h3 style={{ marginBottom: 12 }}>Add a spool to your shelf</h3>
        <div className="flex-row" style={{ flexWrap: 'wrap', gap: 10 }}>
          <input
            className="input"
            style={{ width: 150 }}
            placeholder="Brand"
            value={brand}
            onChange={(e) => setBrand(e.target.value)}
          />
          <input
            className="input"
            style={{ flex: 1, minWidth: 160 }}
            placeholder="Color name (e.g. Sky Blue Matte)"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <select className="select" style={{ width: 100 }} value={material} onChange={(e) => setMaterial(e.target.value)}>
            <option value="PLA">PLA</option>
            <option value="PLA+">PLA+</option>
            <option value="PETG">PETG</option>
            <option value="ABS">ABS</option>
            <option value="ASA">ASA</option>
          </select>
          <input
            type="color"
            value={hex}
            onChange={(e) => setHex(e.target.value)}
            style={{ width: 46, height: 38, padding: 2, borderRadius: 8, border: '1.5px solid var(--line)', cursor: 'pointer', background: 'var(--paper)' }}
          />
          <input
            className="input mono"
            style={{ width: 96 }}
            value={hex.toUpperCase()}
            onChange={(e) => setHex(e.target.value)}
          />
          <input
            type="number"
            className="input mono"
            style={{ width: 90 }}
            value={weightG}
            min={50}
            max={5000}
            onChange={(e) => setWeightG(Number(e.target.value) || 1000)}
            title="Spool weight (g)"
          />
          <button type="submit" className="btn btn-studs btn-sm" disabled={!name.trim()}>
            <Plus size={15} />
            Add spool
          </button>
        </div>
      </form>

      {/* Project Color Mapping Table */}
      {matches.length > 0 && (
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <div style={{ padding: '14px 18px', borderBottom: '1px solid var(--line)' }}>
            <h3>Active project color-to-spool mapping</h3>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Project LEGO color</th>
                  <th>Matched spool</th>
                  <th>Match quality (ΔE)</th>
                  <th>Override spool</th>
                </tr>
              </thead>
              <tbody>
                {matches.map((m) => (
                  <tr key={m.color_code}>
                    <td>
                      <div className="flex-row" style={{ gap: 8 }}>
                        <span className="swatch-dot" style={{ width: 18, height: 18, background: m.color_hex }} />
                        <strong>{m.color_name}</strong>
                        <span className="xs mono muted">{m.color_hex}</span>
                      </div>
                    </td>
                    <td>
                      {m.spool ? (
                        <div className="flex-row" style={{ gap: 8 }}>
                          <span className="swatch-dot" style={{ width: 18, height: 18, background: m.spool.hex }} />
                          <span>
                            <strong>{m.spool.brand}</strong> {m.spool.name}{' '}
                            <span className="xs muted">({m.spool.material})</span>
                          </span>
                        </div>
                      ) : (
                        <span className="muted">No spools available</span>
                      )}
                    </td>
                    <td>
                      <span
                        className={`status-pill ${
                          m.quality === 'Exact' || m.quality === 'Manual'
                            ? 'status-printable'
                            : m.quality === 'Close'
                            ? 'status-similar'
                            : 'status-neutral'
                        }`}
                      >
                        {m.quality} {m.delta_e !== null ? `· ΔE ${m.delta_e}` : ''}
                      </span>
                    </td>
                    <td>
                      <select
                        className="select"
                        style={{ padding: '5px 8px', fontSize: '0.82rem', maxWidth: 220 }}
                        value={colorOverrides[String(m.color_code)] || ''}
                        onChange={(e) => {
                          const next = { ...colorOverrides };
                          if (!e.target.value) delete next[String(m.color_code)];
                          else next[String(m.color_code)] = e.target.value;
                          onChangeOverrides(next);
                        }}
                      >
                        <option value="">Auto-match closest</option>
                        {filaments.map((f) => (
                          <option key={f.id} value={f.id}>
                            {f.brand} {f.name} ({f.material})
                          </option>
                        ))}
                      </select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Visual Spool Rack */}
      <div className="stack-sm">
        <h3>Your spools ({filaments.length})</h3>
        <div className="grid-4">
          {filaments.map((sp) => (
            <div
              key={sp.id}
              className="card"
              style={{ padding: 14, display: 'flex', alignItems: 'center', gap: 12 }}
            >
              {/* Mini CSS Filament Spool Ring */}
              <div
                style={{
                  width: 44,
                  height: 44,
                  borderRadius: '50%',
                  background: `radial-gradient(circle, var(--ink) 0 8px, #525760 8.5px 10.5px, ${sp.hex} 11px 21px, #17191C22 21.5px)`,
                  border: '1.5px solid #17191C25',
                  flexShrink: 0,
                  boxShadow: '0 2px 0 #17191C18',
                }}
              />
              <div style={{ minWidth: 0, flex: 1 }}>
                <div style={{ fontWeight: 800, fontSize: '0.9rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {sp.name}
                </div>
                <div className="xs muted">
                  {sp.brand} · {sp.material} · {sp.weight_g} g
                </div>
                <div className="xs mono muted">{sp.hex}</div>
              </div>
              <button
                type="button"
                className="btn btn-danger btn-sm"
                style={{ padding: '6px 7px' }}
                onClick={() => removeSpool(sp.id)}
                title="Remove spool"
              >
                <Trash2 size={13} />
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
