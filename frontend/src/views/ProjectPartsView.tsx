import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRight,
  CheckSquare,
  Download,
  Eye,
  Minus,
  Plus,
  Square,
  Trash2,
  X,
} from 'lucide-react';
import type {
  AppTab,
  DecodedMesh,
  FitSettings,
  LDrawColor,
  ProjectItem,
} from '../types';
import { downloadPartStl, fetchPartMesh } from '../api';
import { ThreePartViewer } from '../components/ThreePartViewer';

interface ProjectPartsViewProps {
  projectName: string;
  onRenameProject: (name: string) => void;
  items: ProjectItem[];
  onChangeItems: (items: ProjectItem[]) => void;
  colors: LDrawColor[];
  zoneColors: string[];
  fitSettings: FitSettings;
  scalePercent: number;
  onNavigate: (tab: AppTab) => void;
  onToast: (msg: string) => void;
}

export const ProjectPartsView: React.FC<ProjectPartsViewProps> = ({
  projectName,
  onRenameProject,
  items,
  onChangeItems,
  colors,
  zoneColors,
  fitSettings,
  scalePercent,
  onNavigate,
  onToast,
}) => {
  const [pickMode, setPickMode] = useState<'all' | 'pick'>('all');
  const [statusFilter, setStatusFilter] = useState<'all' | 'printable' | 'similar' | 'unsupported'>('all');
  const [search, setSearch] = useState('');
  const [includeSimilarGlobal, setIncludeSimilarGlobal] = useState(true);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const draggingRef = useRef(false);

  // Slide-over 3D Inspector Modal
  const [inspectItem, setInspectItem] = useState<ProjectItem | null>(null);
  const [inspectMesh, setInspectMesh] = useState<DecodedMesh | null>(null);
  const [inspectLoading, setInspectLoading] = useState(false);

  useEffect(() => {
    const endDrag = () => {
      draggingRef.current = false;
    };
    window.addEventListener('pointerup', endDrag);
    return () => window.removeEventListener('pointerup', endDrag);
  }, []);

  useEffect(() => {
    if (!inspectItem || !inspectItem.resolved_part_id) {
      setInspectMesh(null);
      return;
    }
    let cancelled = false;
    setInspectLoading(true);
    fetchPartMesh(inspectItem.resolved_part_id, fitSettings, scalePercent)
      .then((m) => {
        if (!cancelled) setInspectMesh(m);
      })
      .catch(() => {
        if (!cancelled) setInspectMesh(null);
      })
      .finally(() => {
        if (!cancelled) setInspectLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [inspectItem, fitSettings, scalePercent]);

  const summary = useMemo(() => {
    let printable = 0;
    let similar = 0;
    let unsupported = 0;
    let active = 0;
    for (const i of items) {
      if (i.status === 'printable') printable += i.quantity;
      else if (i.status === 'similar') similar += i.quantity;
      else unsupported += i.quantity;
      if (i.included && i.status !== 'unsupported') active += i.quantity;
    }
    return { printable, similar, unsupported, active, total: printable + similar + unsupported };
  }, [items]);

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items.filter((i) => {
      if (statusFilter !== 'all' && i.status !== statusFilter) return false;
      if (!q) return true;
      return (
        i.original_part_id.toLowerCase().includes(q) ||
        (i.resolved_part_id || '').toLowerCase().includes(q) ||
        i.name.toLowerCase().includes(q) ||
        i.color_name.toLowerCase().includes(q)
      );
    });
  }, [items, statusFilter, search]);

  const toggleAllSimilar = (checked: boolean) => {
    setIncludeSimilarGlobal(checked);
    onChangeItems(
      items.map((it) => (it.status === 'similar' ? { ...it, included: checked } : it))
    );
  };

  const updateItem = (id: string, patch: Partial<ProjectItem>) => {
    onChangeItems(items.map((it) => (it.id === id ? { ...it, ...patch } : it)));
  };

  const removeItem = (id: string) => {
    onChangeItems(items.filter((it) => it.id !== id));
  };

  const addPickSingle = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const applyPickToProject = () => {
    onChangeItems(
      items.map((it) =>
        it.status === 'unsupported'
          ? { ...it, included: false }
          : { ...it, included: selectedIds.has(it.id) }
      )
    );
    onToast(`Selected ${selectedIds.size} part entries for printing`);
  };

  const quickSolidColors = useMemo(
    () => colors.filter((c) => c.material === 'solid').slice(0, 48),
    [colors]
  );

  if (items.length === 0) {
    return (
      <div className="card" style={{ padding: 48, textAlign: 'center' }}>
        <h2 style={{ marginBottom: 8 }}>No parts in your project yet</h2>
        <p className="muted" style={{ marginBottom: 18 }}>
          Import a CSV / XML / LDR file or add parts directly from the official LDraw Part Picker.
        </p>
        <div className="wrap-row" style={{ justifyContent: 'center' }}>
          <button type="button" className="btn btn-studs" onClick={() => onNavigate('start')}>
            Import parts list
          </button>
          <button type="button" className="btn btn-plain" onClick={() => onNavigate('catalog')}>
            Browse LDraw catalog
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="stack" style={{ gap: 18 }}>
      {/* Project Header & Status Bar */}
      <div className="card" style={{ padding: 18 }}>
        <div className="flex-between" style={{ flexWrap: 'wrap', gap: 14 }}>
          <div className="flex-row" style={{ flex: 1, minWidth: 220 }}>
            <input
              type="text"
              className="input"
              value={projectName}
              onChange={(e) => onRenameProject(e.target.value)}
              style={{ fontWeight: 800, fontSize: '1.1rem', maxWidth: 340, background: 'transparent', borderColor: 'transparent', padding: '4px 6px' }}
              title="Click to rename project"
            />
          </div>
          <div className="wrap-row" style={{ gap: 8 }}>
            <span className="status-pill status-printable tabular">
              {summary.printable} printable
            </span>
            <span className="status-pill status-similar tabular">
              {summary.similar} similar
            </span>
            <span className="status-pill status-unsupported tabular">
              {summary.unsupported} left out
            </span>
            <button
              type="button"
              className="btn btn-studs btn-sm"
              onClick={() => onNavigate('plates')}
            >
              Pack {summary.active} pcs onto plates
              <ArrowRight size={14} />
            </button>
          </div>
        </div>

        {/* Print all vs Pick only some + Similar toggle */}
        <div className="flex-between" style={{ marginTop: 14, paddingTop: 14, borderTop: '1px solid var(--line)', flexWrap: 'wrap', gap: 12 }}>
          <div className="wrap-row">
            <div className="segmented">
              <button
                type="button"
                className={pickMode === 'all' ? 'active' : ''}
                onClick={() => setPickMode('all')}
              >
                Print all supported
              </button>
              <button
                type="button"
                className={pickMode === 'pick' ? 'active' : ''}
                onClick={() => {
                  setPickMode('pick');
                  const pre = new Set(items.filter((i) => i.included && i.status !== 'unsupported').map((i) => i.id));
                  setSelectedIds(pre);
                }}
              >
                Pick only some
              </button>
            </div>
            <label className="flex-row small" style={{ cursor: 'pointer', gap: 6 }}>
              <input
                type="checkbox"
                checked={includeSimilarGlobal}
                onChange={(e) => toggleAllSimilar(e.target.checked)}
              />
              Include similar parts
            </label>
          </div>

          <div className="wrap-row">
            <input
              type="search"
              className="input"
              placeholder="Filter part #, name, or color…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ width: 220, padding: '6px 10px', fontSize: '0.86rem' }}
            />
            <div className="segmented">
              {(['all', 'printable', 'similar', 'unsupported'] as const).map((st) => (
                <button
                  key={st}
                  type="button"
                  className={statusFilter === st ? 'active' : ''}
                  onClick={() => setStatusFilter(st)}
                >
                  {st[0].toUpperCase() + st.slice(1)}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Interactive Drag-Select Grid when "Pick only some" is active */}
      {pickMode === 'pick' ? (
        <div className="stack-sm">
          <div className="flex-between">
            <p className="small muted">
              <strong>One click</strong> toggles a part entry. <strong>Click and drag</strong> across several cards to select all of each.
            </p>
            <div className="flex-row">
              <span className="xs muted tabular">{selectedIds.size} selected</span>
              <button type="button" className="btn btn-plain btn-sm" onClick={() => setSelectedIds(new Set())}>
                Clear
              </button>
              <button type="button" className="btn btn-studs btn-sm" onClick={applyPickToProject}>
                Apply selection
              </button>
            </div>
          </div>
          <div className="grid-4" style={{ userSelect: 'none' }}>
            {visible
              .filter((i) => i.status !== 'unsupported')
              .map((it) => {
                const isSel = selectedIds.has(it.id);
                return (
                  <div
                    key={it.id}
                    className={`part-card ${isSel ? 'selected' : ''}`}
                    onPointerDown={() => {
                      draggingRef.current = true;
                      addPickSingle(it.id);
                    }}
                    onPointerEnter={() => {
                      if (draggingRef.current) {
                        setSelectedIds((prev) => new Set(prev).add(it.id));
                      }
                    }}
                  >
                    <div className="flex-between">
                      <span className="mono xs" style={{ fontWeight: 800 }}>
                        {it.resolved_part_id || it.original_part_id}
                      </span>
                      {isSel ? <CheckSquare size={16} color="#6C4BE8" /> : <Square size={16} color="#9BA1A8" />}
                    </div>
                    <div style={{ fontWeight: 700, fontSize: '0.86rem', lineHeight: 1.25 }}>{it.name}</div>
                    <div className="flex-between xs muted" style={{ marginTop: 'auto' }}>
                      <span className="flex-row" style={{ gap: 5 }}>
                        <span className="swatch-dot" style={{ background: it.color_hex, width: 11, height: 11 }} />
                        {it.color_name}
                      </span>
                      <strong className="tabular" style={{ color: 'var(--ink)' }}>×{it.quantity}</strong>
                    </div>
                  </div>
                );
              })}
          </div>
        </div>
      ) : (
        /* Detailed Table Mode */
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th style={{ width: 42 }}>Print</th>
                  <th>Part</th>
                  <th>Status</th>
                  <th>Color</th>
                  <th>Qty</th>
                  <th style={{ textAlign: 'right' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((it) => (
                  <tr key={it.id} style={{ opacity: it.status === 'unsupported' ? 0.62 : it.included ? 1 : 0.65 }}>
                    <td>
                      <input
                        type="checkbox"
                        disabled={it.status === 'unsupported'}
                        checked={it.included && it.status !== 'unsupported'}
                        onChange={(e) => updateItem(it.id, { included: e.target.checked })}
                      />
                    </td>
                    <td>
                      <div style={{ fontWeight: 750 }}>
                        <span className="mono">{it.original_part_id}</span>{' '}
                        {it.resolved_part_id && it.resolved_part_id !== it.original_part_id.toLowerCase() && (
                          <span className="xs muted mono">→ {it.resolved_part_id}</span>
                        )}
                      </div>
                      <div className="xs muted">{it.name}</div>
                    </td>
                    <td>
                      {it.status === 'printable' && <span className="status-pill status-printable">Printable</span>}
                      {it.status === 'similar' && (
                        <div>
                          <span className="status-pill status-similar">Similar part</span>
                          {it.reason && <div className="xs muted" style={{ marginTop: 2 }}>{it.reason}</div>}
                        </div>
                      )}
                      {it.status === 'unsupported' && (
                        <div>
                          <span className="status-pill status-unsupported">Left out</span>
                          {it.reason && <div className="xs muted" style={{ marginTop: 2 }}>{it.reason}</div>}
                        </div>
                      )}
                    </td>
                    <td>
                      <div className="flex-row" style={{ gap: 6 }}>
                        <span className="swatch-dot" style={{ background: it.color_hex }} />
                        <select
                          className="select"
                          style={{ padding: '4px 8px', fontSize: '0.8rem', width: 145 }}
                          value={it.color_code}
                          onChange={(e) => {
                            const code = Number(e.target.value);
                            const found = colors.find((c) => c.code === code);
                            if (found) {
                              updateItem(it.id, {
                                color_code: found.code,
                                color_name: found.name,
                                color_hex: found.hex,
                              });
                            }
                          }}
                        >
                          {!quickSolidColors.some((c) => c.code === it.color_code) && (
                            <option value={it.color_code}>{it.color_name}</option>
                          )}
                          {quickSolidColors.map((c) => (
                            <option key={c.code} value={c.code}>
                              {c.name}
                            </option>
                          ))}
                        </select>
                      </div>
                    </td>
                    <td>
                      <div className="flex-row" style={{ gap: 4 }}>
                        <button
                          type="button"
                          className="btn btn-plain btn-sm"
                          style={{ padding: '4px 6px' }}
                          onClick={() => updateItem(it.id, { quantity: Math.max(1, it.quantity - 1) })}
                        >
                          <Minus size={12} />
                        </button>
                        <span className="mono tabular" style={{ minWidth: 26, textAlign: 'center', fontWeight: 750 }}>
                          {it.quantity}
                        </span>
                        <button
                          type="button"
                          className="btn btn-plain btn-sm"
                          style={{ padding: '4px 6px' }}
                          onClick={() => updateItem(it.id, { quantity: it.quantity + 1 })}
                        >
                          <Plus size={12} />
                        </button>
                      </div>
                    </td>
                    <td style={{ textAlign: 'right' }}>
                      <div className="flex-row" style={{ justifyContent: 'flex-end', gap: 6 }}>
                        {it.resolved_part_id && it.status !== 'unsupported' && (
                          <button
                            type="button"
                            className="btn btn-plain btn-sm"
                            onClick={() => setInspectItem(it)}
                          >
                            <Eye size={13} />
                            3D
                          </button>
                        )}
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          style={{ padding: '6px 8px' }}
                          onClick={() => removeItem(it.id)}
                          title="Remove from project"
                        >
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* 3D Part Inspector Modal */}
      {inspectItem && inspectItem.resolved_part_id && (
        <div className="modal-backdrop" onClick={() => setInspectItem(null)}>
          <div className="modal-panel" onClick={(e) => e.stopPropagation()}>
            <div className="flex-between" style={{ marginBottom: 14 }}>
              <div>
                <h2 className="mono" style={{ fontSize: '1.3rem' }}>
                  {inspectItem.resolved_part_id} {inspectItem.name}
                </h2>
                <span className="xs muted">{inspectItem.category} · {inspectItem.color_name}</span>
              </div>
              <div className="flex-row">
                <button
                  type="button"
                  className="btn btn-studs btn-sm"
                  onClick={async () => {
                    try {
                      await downloadPartStl(inspectItem.resolved_part_id!, fitSettings, scalePercent);
                      onToast(`Downloaded ${inspectItem.resolved_part_id}.stl`);
                    } catch {
                      onToast('STL export failed');
                    }
                  }}
                >
                  <Download size={14} />
                  Download STL
                </button>
                <button
                  type="button"
                  className="btn btn-plain btn-sm"
                  onClick={() => setInspectItem(null)}
                >
                  <X size={16} />
                </button>
              </div>
            </div>
            <ThreePartViewer
              mesh={inspectMesh}
              loading={inspectLoading}
              zoneColors={zoneColors}
              partColorHex={inspectItem.color_hex}
              height={360}
            />
          </div>
        </div>
      )}
    </div>
  );
};
