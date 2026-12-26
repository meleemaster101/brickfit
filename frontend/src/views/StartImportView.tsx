import React, { useRef, useState } from 'react';
import {
  ArrowRight,
  Blocks,
  ClipboardPaste,
  FileUp,
  HelpCircle,
  History,
  Ruler,
  Trash2,
  Wrench,
} from 'lucide-react';
import type {
  AppTab,
  ImportSummary,
  ProjectItem,
  RecentProjectRecord,
  SampleProject,
} from '../types';
import { importPartsFile, importPartsText } from '../api';

interface StartImportViewProps {
  stats: { parts_count: number; printable_count: number; colors_count: number; printers_count: number };
  samples: SampleProject[];
  recentProjects: RecentProjectRecord[];
  onLoadProject: (name: string, filename: string, items: ProjectItem[], summary?: ImportSummary) => void;
  onDeleteRecent: (id: string) => void;
  onNavigate: (tab: AppTab) => void;
  onToast: (msg: string) => void;
}

export const StartImportView: React.FC<StartImportViewProps> = ({
  stats,
  samples,
  recentProjects,
  onLoadProject,
  onDeleteRecent,
  onNavigate,
  onToast,
}) => {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [showPaste, setShowPaste] = useState(false);
  const [pasteText, setPasteText] = useState('');
  const [includeSpares, setIncludeSpares] = useState(false);
  const [busy, setBusy] = useState(false);
  const [showHelp, setShowHelp] = useState(false);

  const handleFile = async (file: File) => {
    setBusy(true);
    try {
      const res = await importPartsFile(file, includeSpares);
      const baseName = file.name.replace(/\.[^.]+$/, '') || 'Imported Build';
      onLoadProject(baseName, res.filename, res.items, res.summary);
      onToast(`Imported ${res.summary.total_pieces} pieces from ${file.name}`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Failed to import file');
    } finally {
      setBusy(false);
    }
  };

  const handlePasteImport = async () => {
    if (!pasteText.trim()) return;
    setBusy(true);
    try {
      const res = await importPartsText(pasteText, 'pasted-list.txt', includeSpares);
      onLoadProject('Pasted Parts List', res.filename, res.items, res.summary);
      onToast(`Imported ${res.summary.total_pieces} pieces`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : 'Failed to parse pasted text');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="stack" style={{ gap: 28 }}>
      {/* Hero Banner */}
      <section
        style={{
          display: 'grid',
          gridTemplateColumns: 'minmax(0, 1.15fr) minmax(0, 0.85fr)',
          gap: 28,
          alignItems: 'center',
        }}
        className="split-studio"
      >
        <div className="stack" style={{ gap: 16 }}>
          <h1>Print bricks that clutch.</h1>
          <p className="muted" style={{ fontSize: '1.08rem', maxWidth: 560 }}>
            Import a parts list or pick from{' '}
            <strong style={{ color: 'var(--ink)' }}>
              {stats.printable_count.toLocaleString()} official LDraw parts
            </strong>
            . BrickFit adjusts every stud, tube, wall, axle, and pin hole by its own amount and exports
            ready-to-slice Bambu Studio or OrcaSlicer <code className="mono">.3mf</code> plates.
          </p>
          <div className="wrap-row" style={{ gap: 12, paddingTop: 4 }}>
            <button
              type="button"
              className="btn btn-studs btn-lg"
              onClick={() => fileInputRef.current?.click()}
            >
              <FileUp size={18} />
              Import a parts list
            </button>
            <button
              type="button"
              className="btn btn-plain btn-lg"
              onClick={() => onNavigate('fit')}
            >
              <Ruler size={18} />
              Calibrate printer (Fit Test)
            </button>
          </div>
          <div className="wrap-row xs muted" style={{ gap: 14 }}>
            <span>{stats.parts_count.toLocaleString()} LDraw files indexed</span>
            <span>·</span>
            <span>{stats.printers_count} printer beds</span>
            <span>·</span>
            <span>13 independent fit settings</span>
          </div>
        </div>

        {/* Animated Isometric Build Plates Illustration */}
        <div className="baseplate-sky" style={{ padding: 20 }}>
          <div
            className="card"
            style={{ padding: 18, borderRadius: 14, display: 'flex', flexDirection: 'column', gap: 12 }}
          >
            <div className="flex-between">
              <strong style={{ fontSize: '0.96rem' }}>From parts list to print in 3 steps</strong>
              <span className="status-pill status-printable">CC BY 4.0 LDraw</span>
            </div>
            <div className="stack-sm">
              <div className="flex-row" style={{ gap: 12 }}>
                <span className="stud-badge">1</span>
                <div>
                  <div style={{ fontWeight: 750, fontSize: '0.92rem' }}>Import a parts list</div>
                  <div className="xs muted">Rebrickable CSV, BrickLink XML, or LDraw .ldr/.mpd</div>
                </div>
              </div>
              <div className="flex-row" style={{ gap: 12 }}>
                <span className="stud-badge sky">2</span>
                <div>
                  <div style={{ fontWeight: 750, fontSize: '0.92rem' }}>Pick your printer &amp; tune fit</div>
                  <div className="xs muted">122 printer profiles · 13 per-surface offsets</div>
                </div>
              </div>
              <div className="flex-row" style={{ gap: 12 }}>
                <span className="stud-badge violet">3</span>
                <div>
                  <div style={{ fontWeight: 750, fontSize: '0.92rem' }}>Export ready-to-slice plates</div>
                  <div className="xs muted">One plate per color, spool matched via CIEDE2000</div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Drag-and-Drop Import Card */}
      <section className="card" style={{ padding: 22 }}>
        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,.xml,.ldr,.mpd,.txt"
          style={{ display: 'none' }}
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) handleFile(f);
            e.target.value = '';
          }}
        />
        <div
          className={`dropzone ${dragOver ? 'drag-over' : ''}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            const f = e.dataTransfer.files?.[0];
            if (f) handleFile(f);
          }}
          onClick={() => fileInputRef.current?.click()}
        >
          <FileUp size={32} style={{ color: 'var(--violet)', marginBottom: 8 }} />
          <h3 style={{ marginBottom: 4 }}>Drop a parts list or model file here</h3>
          <p className="small muted">
            Supports <strong>Rebrickable CSV</strong>, <strong>BrickLink XML</strong>,{' '}
            <strong>LDraw .ldr / .mpd</strong>, or plain text (<code className="mono">3001 x4 Red</code>)
          </p>
          {busy && <p className="small" style={{ marginTop: 8, fontWeight: 750 }}>Parsing &amp; classifying against LDraw…</p>}
        </div>

        <div className="flex-between" style={{ marginTop: 14, flexWrap: 'wrap', gap: 10 }}>
          <div className="wrap-row">
            <button
              type="button"
              className="btn btn-plain btn-sm"
              onClick={() => setShowPaste((v) => !v)}
            >
              <ClipboardPaste size={14} />
              {showPaste ? 'Hide paste box' : 'Paste list / text'}
            </button>
            <button
              type="button"
              className="btn btn-plain btn-sm"
              onClick={() => setShowHelp((v) => !v)}
            >
              <HelpCircle size={14} />
              Where do I get a parts list?
            </button>
          </div>
          <label className="flex-row small muted" style={{ cursor: 'pointer', gap: 6 }}>
            <input
              type="checkbox"
              checked={includeSpares}
              onChange={(e) => setIncludeSpares(e.target.checked)}
            />
            Include spare parts (CSV)
          </label>
        </div>

        {showPaste && (
          <div className="stack-sm" style={{ marginTop: 14 }}>
            <textarea
              className="textarea mono small"
              rows={5}
              placeholder={'3001 x4 Red\n3004, 6, Blue\n3700 2 Light Bluish Gray\n32062 2 Black'}
              value={pasteText}
              onChange={(e) => setPasteText(e.target.value)}
            />
            <div className="flex-row">
              <button
                type="button"
                className="btn btn-studs btn-sm"
                onClick={handlePasteImport}
                disabled={busy || !pasteText.trim()}
              >
                Parse &amp; import pasted list
              </button>
            </div>
          </div>
        )}

        {showHelp && (
          <div className="card-soft" style={{ marginTop: 14, padding: 14 }}>
            <div className="grid-3">
              <div>
                <div style={{ fontWeight: 750, marginBottom: 4 }}>Rebrickable CSV</div>
                <p className="xs muted">
                  Open any set or MOC inventory, choose <strong>Export Parts → Rebrickable CSV</strong>, then
                  drop the file here to print all supported pieces or pick only missing ones.
                </p>
              </div>
              <div>
                <div style={{ fontWeight: 750, marginBottom: 4 }}>BrickLink Studio (.ldr)</div>
                <p className="xs muted">
                  In Studio, select <strong>File → Export As → LDraw (.ldr)</strong>. Multi-part{' '}
                  <code className="mono">.mpd</code> models are traversed recursively.
                </p>
              </div>
              <div>
                <div style={{ fontWeight: 750, marginBottom: 4 }}>BrickLink XML</div>
                <p className="xs muted">
                  Download any Wanted List as XML and import it directly — BrickLink color IDs are
                  automatically mapped to LDraw colors.
                </p>
              </div>
            </div>
          </div>
        )}
      </section>

      {/* Built-in Sample Projects */}
      <section className="stack-sm">
        <div className="flex-between">
          <h2>Try a sample build</h2>
          <span className="xs muted">One click loads real LDraw parts &amp; classifications</span>
        </div>
        <div className="grid-3">
          {samples.map((s) => (
            <div
              key={s.id}
              className="card"
              style={{ padding: 18, display: 'flex', flexDirection: 'column', gap: 10 }}
            >
              <div className="flex-between">
                <span className="status-pill status-violet">{s.format.toUpperCase()}</span>
                <span className="xs muted tabular">{s.summary.total_pieces} pcs · {s.summary.unique_colors} colors</span>
              </div>
              <div>
                <h3 style={{ marginBottom: 4 }}>{s.name}</h3>
                <p className="small muted">{s.description}</p>
              </div>
              <div className="wrap-row xs">
                <span className="status-pill status-printable">{s.summary.printable_pieces} printable</span>
                {s.summary.similar_pieces > 0 && (
                  <span className="status-pill status-similar">{s.summary.similar_pieces} similar</span>
                )}
                {s.summary.unsupported_pieces > 0 && (
                  <span className="status-pill status-unsupported">{s.summary.unsupported_pieces} left out</span>
                )}
              </div>
              <div style={{ marginTop: 'auto', paddingTop: 6 }}>
                <button
                  type="button"
                  className="btn btn-plain btn-sm"
                  style={{ width: '100%' }}
                  onClick={() => {
                    onLoadProject(s.name, s.filename, s.items, s.summary);
                    onToast(`Loaded sample: ${s.name}`);
                  }}
                >
                  Open {s.filename}
                  <ArrowRight size={14} />
                </button>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Quick Action Cards */}
      <section className="grid-3">
        <button
          type="button"
          className="card"
          style={{ padding: 18, textAlign: 'left', cursor: 'pointer', display: 'flex', gap: 14, alignItems: 'flex-start' }}
          onClick={() => onNavigate('fit')}
        >
          <span className="stud-badge"><Ruler size={18} /></span>
          <div>
            <h3 style={{ marginBottom: 4 }}>Calibrate your printer</h3>
            <p className="small muted">Generate a 5-step numbered Fit Test brick strip at any print scale.</p>
          </div>
        </button>
        <button
          type="button"
          className="card"
          style={{ padding: 18, textAlign: 'left', cursor: 'pointer', display: 'flex', gap: 14, alignItems: 'flex-start' }}
          onClick={() => onNavigate('catalog')}
        >
          <span className="stud-badge sky"><Blocks size={18} /></span>
          <div>
            <h3 style={{ marginBottom: 4 }}>Browse LDraw part picker</h3>
            <p className="small muted">Search {stats.printable_count.toLocaleString()} printable official parts and inspect fit zones in 3D.</p>
          </div>
        </button>
        <button
          type="button"
          className="card"
          style={{ padding: 18, textAlign: 'left', cursor: 'pointer', display: 'flex', gap: 14, alignItems: 'flex-start' }}
          onClick={() => onNavigate('refit')}
        >
          <span className="stud-badge violet"><Wrench size={18} /></span>
          <div>
            <h3 style={{ marginBottom: 4 }}>Refit your own STLs</h3>
            <p className="small muted">Upload any brick STL to detect studs, walls, and holes and fix its clutch fit.</p>
          </div>
        </button>
      </section>

      {/* Recent Projects */}
      {recentProjects.length > 0 && (
        <section className="stack-sm">
          <div className="flex-row">
            <History size={18} />
            <h2>Recent imports</h2>
          </div>
          <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Project</th>
                    <th>File</th>
                    <th>Pieces</th>
                    <th>Saved</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {recentProjects.map((rp) => (
                    <tr key={rp.id}>
                      <td><strong>{rp.name}</strong></td>
                      <td className="mono xs muted">{rp.filename}</td>
                      <td className="tabular">{rp.pieceCount}</td>
                      <td className="xs muted">{new Date(rp.savedAt).toLocaleString()}</td>
                      <td style={{ textAlign: 'right' }}>
                        <div className="flex-row" style={{ justifyContent: 'flex-end', gap: 6 }}>
                          <button
                            type="button"
                            className="btn btn-plain btn-sm"
                            onClick={() => {
                              onLoadProject(rp.name, rp.filename, rp.items);
                              onToast(`Reopened ${rp.name}`);
                            }}
                          >
                            Reopen
                          </button>
                          <button
                            type="button"
                            className="btn btn-danger btn-sm"
                            onClick={() => onDeleteRecent(rp.id)}
                            title="Remove recent"
                            style={{ padding: '6px 8px' }}
                          >
                            <Trash2 size={14} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      )}
    </div>
  );
};
