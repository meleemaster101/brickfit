import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { Box, Layers } from 'lucide-react';
import type { PackedPlate, PlatePlacement } from '../types';

interface PlatePreviewProps {
  plate: PackedPlate | null;
  area: [number, number, number, number];
  excludes: [number, number, number, number][];
}

export const PlatePreview3D: React.FC<PlatePreviewProps> = ({ plate, area, excludes }) => {
  const [viewMode, setViewMode] = useState<'2d' | '3d'>('2d');
  const [hovered, setHovered] = useState<PlatePlacement | null>(null);
  const mount3dRef = useRef<HTMLDivElement | null>(null);

  const [x0, y0, x1, y1] = area;
  const bedW = Math.max(10, x1 - x0);
  const bedH = Math.max(10, y1 - y0);

  // Build Three.js 3D plate view when viewMode === '3d'
  useEffect(() => {
    if (viewMode !== '3d' || !mount3dRef.current || !plate) return;
    const el = mount3dRef.current;
    const w = el.clientWidth || 560;
    const h = 420;

    const scene = new THREE.Scene();
    const cam = new THREE.PerspectiveCamera(36, w / h, 0.5, 3000);
    cam.up.set(0, 0, 1);
    const maxDim = Math.max(bedW, bedH);
    const cx = (x0 + x1) * 0.5;
    const cy = (y0 + y1) * 0.5;
    cam.position.set(cx + maxDim * 0.58, cy - maxDim * 0.85, maxDim * 0.72);

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(w, h);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    el.appendChild(renderer.domElement);

    scene.add(new THREE.HemisphereLight(0xffffff, 0x808890, 0.85));
    const dir = new THREE.DirectionalLight(0xffffff, 0.85);
    dir.position.set(cx + 120, cy - 150, 260);
    scene.add(dir);

    // Textured dark build plate slab
    const plateGeo = new THREE.BoxGeometry(bedW, bedH, 2.2);
    const plateMat = new THREE.MeshStandardMaterial({ color: 0x26292f, roughness: 0.7, metalness: 0.05 });
    const plateMesh = new THREE.Mesh(plateGeo, plateMat);
    plateMesh.position.set(cx, cy, -1.1);
    scene.add(plateMesh);

    const grid = new THREE.GridHelper(maxDim, Math.round(maxDim / 20), 0x454b54, 0x353a42);
    grid.rotation.x = Math.PI / 2;
    grid.position.set(cx, cy, 0.05);
    scene.add(grid);

    // Exclude keep-out zones in red
    excludes.forEach(([ex0, ey0, ex1, ey1]) => {
      const ew = Math.max(0.5, ex1 - ex0);
      const ed = Math.max(0.5, ey1 - ey0);
      const eg = new THREE.BoxGeometry(ew, ed, 0.6);
      const em = new THREE.MeshStandardMaterial({ color: 0xc4321f, transparent: true, opacity: 0.7 });
      const emesh = new THREE.Mesh(eg, em);
      emesh.position.set((ex0 + ex1) * 0.5, (ey0 + ey1) * 0.5, 0.3);
      scene.add(emesh);
    });

    // Extruded footprints for every packed part on this plate
    plate.placements.forEach((p) => {
      const bg = new THREE.BoxGeometry(p.width, p.depth, p.height);
      const bm = new THREE.MeshStandardMaterial({ color: p.color_hex || '#2EE6A6', roughness: 0.42 });
      const b = new THREE.Mesh(bg, bm);
      b.position.set(p.cx, p.cy, p.height * 0.5);
      scene.add(b);
      const edge = new THREE.LineSegments(
        new THREE.EdgesGeometry(bg),
        new THREE.LineBasicMaterial({ color: 0x17191c, transparent: true, opacity: 0.35 })
      );
      edge.position.copy(b.position);
      scene.add(edge);
    });

    const ctrl = new OrbitControls(cam, renderer.domElement);
    ctrl.target.set(cx, cy, 4);
    ctrl.enableDamping = true;
    ctrl.update();

    let raf = 0;
    const loop = () => {
      raf = requestAnimationFrame(loop);
      ctrl.update();
      renderer.render(scene, cam);
    };
    loop();

    const ro = new ResizeObserver((entries) => {
      const nw = Math.max(220, Math.floor(entries[0].contentRect.width));
      cam.aspect = nw / h;
      cam.updateProjectionMatrix();
      renderer.setSize(nw, h);
    });
    ro.observe(el);

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      ctrl.dispose();
      renderer.dispose();
      if (renderer.domElement.parentNode === el) el.removeChild(renderer.domElement);
    };
  }, [viewMode, plate, x0, y0, x1, y1, bedW, bedH, excludes]);

  if (!plate) {
    return (
      <div className="card-soft" style={{ padding: 48, textAlign: 'center' }}>
        <p className="muted">Add printable parts to your project to preview packed build plates.</p>
      </div>
    );
  }

  // 2D SVG viewport coordinate helpers
  const pad = Math.max(12, Math.max(bedW, bedH) * 0.05);
  const vbX = x0 - pad;
  const vbY = -pad;
  const vbW = bedW + pad * 2;
  const vbH = bedH + pad * 2;
  // Flip Y so bed +Y points up
  const mapY = (bedY: number) => y1 - bedY;

  const gridLinesX: number[] = [];
  for (let gx = Math.ceil(x0 / 20) * 20; gx <= x1; gx += 20) gridLinesX.push(gx);
  const gridLinesY: number[] = [];
  for (let gy = Math.ceil(y0 / 20) * 20; gy <= y1; gy += 20) gridLinesY.push(gy);

  return (
    <div className="stack-sm">
      <div className="flex-between" style={{ flexWrap: 'wrap', gap: 10 }}>
        <div className="flex-row" style={{ gap: 8 }}>
          <span className="swatch-dot" style={{ background: plate.color_hex, width: 16, height: 16 }} />
          <strong>{plate.name}</strong>
          <span className="xs muted tabular">
            {plate.piece_count} pcs · {plate.weight_g.toFixed(1)} g · ~{plate.time_min} min
          </span>
        </div>
        <div className="segmented">
          <button type="button" className={viewMode === '2d' ? 'active' : ''} onClick={() => setViewMode('2d')}>
            <Layers size={13} style={{ marginRight: 4, verticalAlign: '-2px' }} />
            2D Bed Map
          </button>
          <button type="button" className={viewMode === '3d' ? 'active' : ''} onClick={() => setViewMode('3d')}>
            <Box size={13} style={{ marginRight: 4, verticalAlign: '-2px' }} />
            3D Plate
          </button>
        </div>
      </div>

      <div
        className="card"
        style={{
          background: '#1E2126',
          padding: 12,
          borderRadius: 14,
          position: 'relative',
          overflow: 'hidden',
        }}
      >
        {viewMode === '2d' ? (
          <svg
            viewBox={`${vbX} ${vbY} ${vbW} ${vbH}`}
            style={{ width: '100%', maxHeight: 430, display: 'block', margin: '0 auto' }}
            role="img"
            aria-label={`2D build plate layout for ${plate.name}`}
          >
            <defs>
              <pattern id="exclHatch" width="6" height="6" patternTransform="rotate(45)" patternUnits="userSpaceOnUse">
                <line x1="0" y1="0" x2="0" y2="6" stroke="#FF6B57" strokeWidth="1.5" strokeOpacity="0.65" />
              </pattern>
            </defs>

            {/* Build plate surface */}
            <rect
              x={x0}
              y={0}
              width={bedW}
              height={bedH}
              rx={3}
              fill="#2B3038"
              stroke="#636B78"
              strokeWidth={1.2}
            />

            {/* 20mm CAD grid */}
            {gridLinesX.map((gx) => (
              <line key={`x${gx}`} x1={gx} y1={0} x2={gx} y2={bedH} stroke="#3A414C" strokeWidth={0.5} />
            ))}
            {gridLinesY.map((gy) => (
              <line key={`y${gy}`} x1={x0} y1={mapY(gy)} x2={x1} y2={mapY(gy)} stroke="#3A414C" strokeWidth={0.5} />
            ))}

            {/* Keep-out exclusion zones */}
            {excludes.map((ex, i) => (
              <rect
                key={`ex${i}`}
                x={ex[0]}
                y={mapY(ex[3])}
                width={Math.max(0.8, ex[2] - ex[0])}
                height={Math.max(0.8, ex[3] - ex[1])}
                fill="url(#exclHatch)"
                stroke="#FF6B57"
                strokeWidth={0.9}
              />
            ))}

            {/* Placed parts */}
            {plate.placements.map((p, idx) => (
              <g
                key={`${p.part_id}-${idx}`}
                onMouseEnter={() => setHovered(p)}
                onMouseLeave={() => setHovered(null)}
                style={{ cursor: 'pointer' }}
              >
                <rect
                  x={p.x}
                  y={mapY(p.y + p.depth)}
                  width={p.width}
                  height={p.depth}
                  rx={0.9}
                  fill={p.color_hex}
                  stroke={hovered === p ? '#2EE6A6' : '#17191C'}
                  strokeWidth={hovered === p ? 1.8 : 0.9}
                />
                {p.width >= 14 && p.depth >= 10 && (
                  <text
                    x={p.x + p.width * 0.5}
                    y={mapY(p.y + p.depth * 0.5) + 1.4}
                    textAnchor="middle"
                    fontSize={Math.min(4.8, p.depth * 0.36)}
                    fontWeight="800"
                    fill="#17191C"
                    fillOpacity="0.72"
                    style={{ pointerEvents: 'none' }}
                  >
                    {p.part_id}
                  </text>
                )}
              </g>
            ))}

            {/* Bed dimensions label */}
            <text x={x0 + bedW * 0.5} y={bedH + pad * 0.65} textAnchor="middle" fill="#AEB5C0" fontSize={Math.max(5.5, bedW * 0.028)} fontWeight="700">
              {bedW.toFixed(0)} × {bedH.toFixed(0)} mm
              {excludes.length > 0 ? ` · ${excludes.length} keep-out zone${excludes.length > 1 ? 's' : ''}` : ''}
            </text>
          </svg>
        ) : (
          <div ref={mount3dRef} style={{ width: '100%', height: 420, cursor: 'grab' }} />
        )}

        {/* Hover Tooltip */}
        {viewMode === '2d' && hovered && (
          <div
            style={{
              position: 'absolute',
              top: 12,
              right: 12,
              background: '#17191CF0',
              color: '#fff',
              padding: '8px 12px',
              borderRadius: 9,
              border: '1px solid #2EE6A666',
              fontSize: '0.78rem',
              pointerEvents: 'none',
            }}
          >
            <div style={{ fontWeight: 800 }}>
              {hovered.part_id} · {hovered.name}
            </div>
            <div className="mono" style={{ color: '#2EE6A6', marginTop: 2 }}>
              {hovered.width.toFixed(1)} × {hovered.depth.toFixed(1)} × {hovered.height.toFixed(1)} mm · {hovered.color_name}
            </div>
            <div style={{ color: '#B7BEC8', marginTop: 2 }}>
              Pos ({hovered.x.toFixed(1)}, {hovered.y.toFixed(1)}) mm {hovered.rotated ? '· Rotated 90°' : ''}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
