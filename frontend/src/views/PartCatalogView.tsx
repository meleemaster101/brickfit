import React, { useEffect, useMemo, useState } from 'react';
import { Download, Plus, Search } from 'lucide-react';
import type {
  CatalogPart,
  DecodedMesh,
  FitSettings,
  LDrawColor,
} from '../types';
import {
  downloadPartStl,
  fetchCategories,
  fetchPartDetail,
  fetchPartMesh,
  searchParts,
} from '../api';
import { ThreePartViewer } from '../components/ThreePartViewer';

interface PartCatalogViewProps {
  colors: LDrawColor[];
  zoneColors: string[];
  fitSettings: FitSettings;
  scalePercent: number;
  onAddPart: (part: CatalogPart, color: LDrawColor, qty: number) => void;
  onToast: (msg: string) => void;
}

export const PartCatalogView: React.FC<PartCatalogViewProps> = ({
  colors,
  zoneColors,
  fitSettings,
  scalePercent,
  onAddPart,
  onToast,
}) => {
  const [query, setQuery] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  const [category, setCategory] = useState('');
  const [showAllCats, setShowAllCats] = useState(false);
  const [categories, setCategories] = useState<{ name: string; count: number }[]>([]);
  const [results, setResults] = useState<CatalogPart[]>([]);
  const [total, setTotal] = useState(0);
  const [loadingList, setLoadingList] = useState(false);

  const [selectedPartId, setSelectedPartId] = useState('3001');
  const [selectedPart, setSelectedPart] = useState<CatalogPart | null>(null);
  const [similarParts, setSimilarParts] = useState<CatalogPart[]>([]);
  const [mesh, setMesh] = useState<DecodedMesh | null>(null);
  const [loadingMesh, setLoadingMesh] = useState(false);
  const [meshErr, setMeshErr] = useState<string | null>(null);

  const [colorCode, setColorCode] = useState(4); // Red default
  const [addQty, setAddQty] = useState(2);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(query), 180);
    return () => clearTimeout(t);
  }, [query]);

  useEffect(() => {
    fetchCategories(true, false)
      .then(setCategories)
      .catch(() => {});
  }, []);

  useEffect(() => {
    let cancelled = false;
    setLoadingList(true);
    searchParts({ q: debouncedQ, category, printableOnly: true, limit: 48, offset: 0 })
      .then((res) => {
        if (!cancelled) {
          setResults(res.items);
          setTotal(res.total);
        }
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setLoadingList(false);
      });
    return () => {
      cancelled = true;
    };
  }, [debouncedQ, category]);

  useEffect(() => {
    let cancelled = false;
    fetchPartDetail(selectedPartId)
      .then((d) => {
        if (!cancelled) {
          setSelectedPart(d.part);
          setSimilarParts(d.similar);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [selectedPartId]);

  useEffect(() => {
    let cancelled = false;
    setLoadingMesh(true);
    setMeshErr(null);
    fetchPartMesh(selectedPartId, fitSettings, scalePercent)
      .then((m) => {
        if (!cancelled) setMesh(m);
      })
      .catch((e) => {
        if (!cancelled) setMeshErr(e instanceof Error ? e.message : 'Failed to load part mesh');
      })
      .finally(() => {
        if (!cancelled) setLoadingMesh(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedPartId, fitSettings, scalePercent]);

  const activeColor = useMemo(
    () => colors.find((c) => c.code === colorCode) || colors[0],
    [colors, colorCode]
  );

  const visibleCats = showAllCats ? categories : categories.slice(0, 12);
  const solidColors = useMemo(() => colors.filter((c) => c.material === 'solid').slice(0, 40), [colors]);

  return (
    <div className="stack" style={{ gap: 18 }}>
      {/* Search + Categories */}
      <div className="card" style={{ padding: 18 }}>
        <div className="flex-between" style={{ flexWrap: 'wrap', gap: 12, marginBottom: 12 }}>
          <div style={{ position: 'relative', flex: 1, minWidth: 240, maxWidth: 520 }}>
            <Search
              size={16}
              style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)', color: 'var(--muted)' }}
            />
            <input
              id="catalog-search-input"
              type="search"
              className="input"
              placeholder="Number or name, like 3001, 3700, slope, or axle…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              style={{ paddingLeft: 36 }}
            />
          </div>
          <span className="xs muted tabular">
            {total.toLocaleString()} printable official LDraw parts
          </span>
        </div>

        <div className="wrap-row" style={{ gap: 6 }}>
          <button
            type="button"
            className={`tile-chip ${category === '' ? 'active' : ''}`}
            onClick={() => setCategory('')}
          >
            All parts
          </button>
          {visibleCats.map((cat) => (
            <button
              key={cat.name}
              type="button"
              className={`tile-chip ${category === cat.name ? 'active' : ''}`}
              onClick={() => setCategory(cat.name)}
            >
              {cat.name} <span style={{ opacity: 0.65, fontSize: '0.75rem' }}>{cat.count}</span>
            </button>
          ))}
          {categories.length > 12 && (
            <button
              type="button"
              className="tile-chip"
              onClick={() => setShowAllCats((v) => !v)}
            >
              {showAllCats ? 'Show fewer' : `${categories.length - 12} more`}
            </button>
          )}
        </div>
      </div>

      {/* Split Studio: Part Grid (left) + Live 3D Part Studio (right) */}
      <div className="split-studio">
        <div className="stack-sm">
          {loadingList ? (
            <div className="card-soft" style={{ padding: 36, textAlign: 'center' }}>
              <span className="muted">Searching official LDraw library…</span>
            </div>
          ) : results.length === 0 ? (
            <div className="card-soft" style={{ padding: 36, textAlign: 'center' }}>
              <span className="muted">No matching printable parts found.</span>
            </div>
          ) : (
            <div className="grid-3">
              {results.map((part) => (
                <button
                  key={part.part_id}
                  type="button"
                  className={`part-card ${selectedPartId === part.part_id ? 'selected' : ''}`}
                  onClick={() => setSelectedPartId(part.part_id)}
                >
                  <div className="flex-between" style={{ width: '100%' }}>
                    <span className="mono xs" style={{ fontWeight: 850, color: 'var(--violet-deep)' }}>
                      {part.display_id}
                    </span>
                    <span className="xs muted">{part.category}</span>
                  </div>
                  <div style={{ fontWeight: 700, fontSize: '0.86rem', lineHeight: 1.25 }}>
                    {part.name}
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Sticky 3D Part Detail Studio */}
        <div className="card" style={{ padding: 18, position: 'sticky', top: 84 }}>
          <div className="stack" style={{ gap: 14 }}>
            <div className="flex-between" style={{ flexWrap: 'wrap', gap: 8 }}>
              <div>
                <div className="xs muted" style={{ fontWeight: 700 }}>
                  Parts › {selectedPart?.category || 'LDraw'}
                </div>
                <h2 style={{ fontSize: '1.35rem', marginTop: 2 }}>
                  <span className="mono">{selectedPart?.display_id || selectedPartId}</span>{' '}
                  {selectedPart?.name || ''}
                </h2>
              </div>
            </div>

            <ThreePartViewer
              mesh={mesh}
              loading={loadingMesh}
              error={meshErr}
              zoneColors={zoneColors}
              partColorHex={activeColor?.hex || '#C91A09'}
              height={340}
            />

            {/* Add to Project + Direct STL */}
            <div
              className="card-soft"
              style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 10 }}
            >
              <div className="flex-row" style={{ flexWrap: 'wrap', gap: 8 }}>
                <div className="flex-row" style={{ gap: 6, flex: 1, minWidth: 160 }}>
                  <span className="swatch-dot" style={{ background: activeColor?.hex }} />
                  <select
                    className="select"
                    value={colorCode}
                    onChange={(e) => setColorCode(Number(e.target.value))}
                    style={{ padding: '7px 10px', fontSize: '0.86rem' }}
                  >
                    {solidColors.map((c) => (
                      <option key={c.code} value={c.code}>
                        {c.name}
                      </option>
                    ))}
                  </select>
                </div>
                <input
                  type="number"
                  min={1}
                  max={200}
                  value={addQty}
                  onChange={(e) => setAddQty(Math.max(1, Number(e.target.value) || 1))}
                  className="input mono tabular"
                  style={{ width: 72, padding: '7px 9px', textAlign: 'center', fontWeight: 750 }}
                />
              </div>

              <div className="wrap-row" style={{ gap: 8 }}>
                <button
                  type="button"
                  className="btn btn-studs"
                  style={{ flex: 1 }}
                  disabled={!selectedPart || !activeColor}
                  onClick={() => {
                    if (selectedPart && activeColor) {
                      onAddPart(selectedPart, activeColor, addQty);
                      onToast(`Added ${addQty}× ${selectedPart.display_id} (${activeColor.name})`);
                    }
                  }}
                >
                  <Plus size={16} />
                  Add to project
                </button>
                <button
                  type="button"
                  className="btn btn-plain"
                  onClick={async () => {
                    try {
                      await downloadPartStl(selectedPartId, fitSettings, scalePercent);
                      onToast(`Downloaded ${selectedPartId}.stl`);
                    } catch {
                      onToast('STL export failed');
                    }
                  }}
                >
                  <Download size={16} />
                  Download STL
                </button>
              </div>
            </div>

            {/* Similar Parts */}
            {similarParts.length > 0 && (
              <div className="stack-sm">
                <span className="xs muted" style={{ fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  Similar parts
                </span>
                <div className="wrap-row" style={{ gap: 6 }}>
                  {similarParts.map((sp) => (
                    <button
                      key={sp.part_id}
                      type="button"
                      className="tile-chip xs"
                      onClick={() => setSelectedPartId(sp.part_id)}
                    >
                      <span className="mono" style={{ fontWeight: 800 }}>{sp.display_id}</span>
                      <span>{sp.name.slice(0, 22)}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
