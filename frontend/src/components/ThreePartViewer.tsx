import React, { useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { Box, FlipVertical2, Grid3x3, RotateCcw, Sparkles } from 'lucide-react';
import type { DecodedMesh } from '../types';

interface ThreePartViewerProps {
  mesh: DecodedMesh | null;
  loading?: boolean;
  error?: string | null;
  zoneColors: string[];
  partColorHex?: string;
  height?: number;
  defaultMode?: 'zones' | 'part';
  showLegend?: boolean;
  extraOverlay?: React.ReactNode;
}

const SMOOTH_COS = Math.cos((25 * Math.PI) / 180);

/**
 * Build non-indexed BufferGeometry with exact BrickFit-style area-weighted corner normals
 * smoothed across edges meeting at <= 25° while keeping sharp brick corners crisp.
 */
function buildBrickGeometry(
  decoded: DecodedMesh,
  mode: 'zones' | 'part',
  zoneColors: string[],
  partColorHex: string
): { geometry: THREE.BufferGeometry; isDark: boolean } {
  const { positions, indices, faceZones } = decoded;
  const nFaces = faceZones.length;
  const outPos = new Float32Array(nFaces * 9);
  const outCol = new Float32Array(nFaces * 9);
  const outNorm = new Float32Array(nFaces * 9);

  // Precompute face normals (area-weighted cross product) and unit normals
  const faceWeighted = new Float32Array(nFaces * 3);
  const faceUnit = new Float32Array(nFaces * 3);

  // Vertex -> incident face list for 25° crease-angle normal smoothing
  const vertFaces: number[][] = new Array(positions.length / 3);
  for (let i = 0; i < vertFaces.length; i++) vertFaces[i] = [];

  for (let f = 0; f < nFaces; f++) {
    const i0 = indices[f * 3];
    const i1 = indices[f * 3 + 1];
    const i2 = indices[f * 3 + 2];
    vertFaces[i0].push(f);
    vertFaces[i1].push(f);
    vertFaces[i2].push(f);

    const ax = positions[i0 * 3], ay = positions[i0 * 3 + 1], az = positions[i0 * 3 + 2];
    const bx = positions[i1 * 3], by = positions[i1 * 3 + 1], bz = positions[i1 * 3 + 2];
    const cx = positions[i2 * 3], cy = positions[i2 * 3 + 1], cz = positions[i2 * 3 + 2];

    const e1x = bx - ax, e1y = by - ay, e1z = bz - az;
    const e2x = cx - ax, e2y = cy - ay, e2z = cz - az;
    const nx = e1y * e2z - e1z * e2y;
    const ny = e1z * e2x - e1x * e2z;
    const nz = e1x * e2y - e1y * e2x;

    faceWeighted[f * 3] = nx;
    faceWeighted[f * 3 + 1] = ny;
    faceWeighted[f * 3 + 2] = nz;
    const len = Math.hypot(nx, ny, nz) || 1;
    faceUnit[f * 3] = nx / len;
    faceUnit[f * 3 + 1] = ny / len;
    faceUnit[f * 3 + 2] = nz / len;
  }

  const zonePalette = zoneColors.map((hex) => new THREE.Color(hex));
  const partCol = new THREE.Color(partColorHex || '#6C4BE8');
  const maxRgb = Math.max(partCol.r, partCol.g, partCol.b);
  const isDark = mode === 'part' && maxRgb < 0.06;
  if (isDark) {
    // Lift near-black parts slightly like BrickFit's viewer.js DARK config
    partCol.setRGB(
      Math.max(partCol.r, 0.045),
      Math.max(partCol.g, 0.045),
      Math.max(partCol.b, 0.052)
    );
  }

  for (let f = 0; f < nFaces; f++) {
    const z = faceZones[f];
    const col = mode === 'zones' ? zonePalette[z] ?? zonePalette[0] : partCol;
    const u0x = faceUnit[f * 3], u0y = faceUnit[f * 3 + 1], u0z = faceUnit[f * 3 + 2];

    for (let c = 0; c < 3; c++) {
      const vi = indices[f * 3 + c];
      const dst = f * 9 + c * 3;
      outPos[dst] = positions[vi * 3];
      outPos[dst + 1] = positions[vi * 3 + 1];
      outPos[dst + 2] = positions[vi * 3 + 2];

      outCol[dst] = col.r;
      outCol[dst + 1] = col.g;
      outCol[dst + 2] = col.b;

      // Smooth only with incident faces whose normal angle <= 25°
      let snx = 0, sny = 0, snz = 0;
      const adj = vertFaces[vi];
      for (let k = 0; k < adj.length; k++) {
        const nf = adj[k];
        const dot =
          u0x * faceUnit[nf * 3] +
          u0y * faceUnit[nf * 3 + 1] +
          u0z * faceUnit[nf * 3 + 2];
        if (dot >= SMOOTH_COS) {
          snx += faceWeighted[nf * 3];
          sny += faceWeighted[nf * 3 + 1];
          snz += faceWeighted[nf * 3 + 2];
        }
      }
      const slen = Math.hypot(snx, sny, snz) || 1;
      outNorm[dst] = snx / slen;
      outNorm[dst + 1] = sny / slen;
      outNorm[dst + 2] = snz / slen;
    }
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(outPos, 3));
  geometry.setAttribute('color', new THREE.BufferAttribute(outCol, 3));
  geometry.setAttribute('normal', new THREE.BufferAttribute(outNorm, 3));
  geometry.computeBoundingBox();
  geometry.computeBoundingSphere();
  return { geometry, isDark };
}

export const ThreePartViewer: React.FC<ThreePartViewerProps> = ({
  mesh,
  loading = false,
  error = null,
  zoneColors,
  partColorHex = '#6C4BE8',
  height = 380,
  defaultMode = 'zones',
  showLegend = true,
  extraOverlay,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [mode, setMode] = useState<'zones' | 'part'>(defaultMode);
  const [wireframe, setWireframe] = useState(false);
  const [flipped, setFlipped] = useState(false);

  const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
  const sceneRef = useRef<THREE.Scene | null>(null);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const controlsRef = useRef<OrbitControls | null>(null);
  const meshGroupRef = useRef<THREE.Group | null>(null);
  const lastFrameKeyRef = useRef<string>('');
  const frameRadiusRef = useRef<number>(20);
  const frameCenterRef = useRef<THREE.Vector3>(new THREE.Vector3(0, 0, 5));

  const fitCamera = (instant = false) => {
    const cam = cameraRef.current;
    const ctrl = controlsRef.current;
    if (!cam || !ctrl) return;
    const radius = Math.max(4, frameRadiusRef.current);
    const center = frameCenterRef.current;
    const halfFov = ((cam.fov * Math.PI) / 180) * 0.5;
    const dist = (radius / Math.sin(halfFov)) * 1.15;
    const dir = flipped
      ? new THREE.Vector3(0.75, -1, -0.78).normalize()
      : new THREE.Vector3(0.75, -1, 0.7).normalize();
    const targetPos = center.clone().addScaledVector(dir, dist);
    ctrl.target.copy(center);
    if (instant) {
      cam.position.copy(targetPos);
      ctrl.update();
    } else {
      const start = cam.position.clone();
      const t0 = performance.now();
      const dur = 360;
      const step = (now: number) => {
        const t = Math.min(1, (now - t0) / dur);
        const ease = 1 - Math.pow(1 - t, 3);
        cam.position.lerpVectors(start, targetPos, ease);
        ctrl.update();
        if (t < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    }
  };

  // Initialize WebGL scene once
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const scene = new THREE.Scene();
    sceneRef.current = scene;

    const width = el.clientWidth || 480;
    const cam = new THREE.PerspectiveCamera(35, width / height, 0.1, 5000);
    cam.up.set(0, 0, 1);
    cam.position.set(40, -52, 36);
    cameraRef.current = cam;

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.05;
    el.appendChild(renderer.domElement);
    rendererRef.current = renderer;

    // Exact BrickFit 3-point lighting rig
    const hemi = new THREE.HemisphereLight(0xffffff, 0x9aa3aa, 0.9);
    scene.add(hemi);
    const key = new THREE.DirectionalLight(0xffffff, 0.85);
    key.position.set(1, -1.5, 2.5).multiplyScalar(120);
    scene.add(key);
    const fill = new THREE.DirectionalLight(0xffffff, 0.35);
    fill.position.set(-2, 1, -1).multiplyScalar(100);
    scene.add(fill);

    // Subtle build-plate ground ring
    const grid = new THREE.GridHelper(160, 20, 0xc7c4bc, 0xdedcd6);
    grid.rotation.x = Math.PI / 2;
    grid.position.z = -0.05;
    scene.add(grid);

    const group = new THREE.Group();
    scene.add(group);
    meshGroupRef.current = group;

    const ctrl = new OrbitControls(cam, renderer.domElement);
    ctrl.enableDamping = true;
    ctrl.dampingFactor = 0.08;
    ctrl.autoRotate = true;
    ctrl.autoRotateSpeed = 1.2;
    ctrl.minDistance = 8;
    ctrl.maxDistance = 1200;
    const stopAuto = () => {
      ctrl.autoRotate = false;
    };
    ctrl.addEventListener('start', stopAuto);
    controlsRef.current = ctrl;

    let rafId = 0;
    const renderLoop = () => {
      rafId = requestAnimationFrame(renderLoop);
      ctrl.update();
      renderer.render(scene, cam);
    };
    renderLoop();

    const ro = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (!entry) return;
      const w = Math.max(200, Math.floor(entry.contentRect.width));
      cam.aspect = w / height;
      cam.updateProjectionMatrix();
      renderer.setSize(w, height);
    });
    ro.observe(el);

    return () => {
      cancelAnimationFrame(rafId);
      ro.disconnect();
      ctrl.dispose();
      renderer.dispose();
      if (renderer.domElement.parentNode === el) {
        el.removeChild(renderer.domElement);
      }
    };
  }, [height]);

  // Update mesh geometry whenever mesh/mode/color/wireframe changes
  useEffect(() => {
    const group = meshGroupRef.current;
    if (!group) return;

    while (group.children.length > 0) {
      const child = group.children[0] as THREE.Mesh;
      if (child.geometry) child.geometry.dispose();
      if (Array.isArray(child.material)) child.material.forEach((m) => m.dispose());
      else child.material?.dispose();
      group.remove(child);
    }

    if (!mesh) return;
    const { geometry, isDark } = buildBrickGeometry(mesh, mode, zoneColors, partColorHex);
    const mat = new THREE.MeshStandardMaterial({
      vertexColors: true,
      roughness: isDark ? 0.34 : 0.44,
      metalness: isDark ? 0.08 : 0.02,
      side: THREE.DoubleSide,
      wireframe,
    });
    const m = new THREE.Mesh(geometry, mat);
    group.add(m);

    // Subtle crisp edge crease lines for clarity
    if (!wireframe && mesh.faceZones.length < 18000) {
      const edges = new THREE.EdgesGeometry(geometry, 32);
      const lineMat = new THREE.LineBasicMaterial({
        color: isDark ? 0x5d6470 : 0x17191c,
        transparent: true,
        opacity: isDark ? 0.25 : 0.14,
      });
      group.add(new THREE.LineSegments(edges, lineMat));
    }

    const sphere = geometry.boundingSphere;
    if (sphere) {
      frameCenterRef.current.copy(sphere.center);
      frameRadiusRef.current = sphere.radius;
      const frameKey = `${mesh.meta.part_id || mesh.meta.refit_id || 'm'}_${mesh.meta.scale_percent}`;
      if (lastFrameKeyRef.current !== frameKey) {
        lastFrameKeyRef.current = frameKey;
        fitCamera(true);
      }
    }
  }, [mesh, mode, zoneColors, partColorHex, wireframe]);

  useEffect(() => {
    fitCamera(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flipped]);

  const activeZones = useMemo(() => mesh?.meta.active_zones ?? [], [mesh]);

  return (
    <div className="stack-sm">
      <div
        className="card"
        style={{
          position: 'relative',
          overflow: 'hidden',
          background: 'linear-gradient(180deg, #F8F7F4 0%, #EFECE6 100%)',
          borderRadius: 16,
        }}
      >
        {/* Top Controls Bar */}
        <div
          style={{
            position: 'absolute',
            top: 12,
            left: 12,
            right: 12,
            zIndex: 5,
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 8,
            flexWrap: 'wrap',
            pointerEvents: 'none',
          }}
        >
          <div className="segmented" style={{ pointerEvents: 'auto' }}>
            <button
              type="button"
              className={mode === 'zones' ? 'active' : ''}
              onClick={() => setMode('zones')}
            >
              <Sparkles size={13} style={{ marginRight: 4, verticalAlign: '-2px' }} />
              Fit zones
            </button>
            <button
              type="button"
              className={mode === 'part' ? 'active' : ''}
              onClick={() => setMode('part')}
            >
              <Box size={13} style={{ marginRight: 4, verticalAlign: '-2px' }} />
              Part color
            </button>
          </div>
          <div className="flex-row" style={{ gap: 6, pointerEvents: 'auto' }}>
            <button
              type="button"
              className="btn btn-plain btn-sm"
              onClick={() => setFlipped((f) => !f)}
              title="Flip to inspect underside tubes & inner walls"
              style={{ padding: '6px 9px' }}
            >
              <FlipVertical2 size={14} />
              <span className="xs">{flipped ? 'Top' : 'Bottom'}</span>
            </button>
            <button
              type="button"
              className={`btn btn-sm ${wireframe ? 'btn-violet' : 'btn-plain'}`}
              onClick={() => setWireframe((w) => !w)}
              title="Toggle wireframe"
              style={{ padding: '6px 9px' }}
            >
              <Grid3x3 size={14} />
            </button>
            <button
              type="button"
              className="btn btn-plain btn-sm"
              onClick={() => {
                setFlipped(false);
                fitCamera(false);
              }}
              title="Reset view"
              style={{ padding: '6px 9px' }}
            >
              <RotateCcw size={14} />
            </button>
          </div>
        </div>

        {/* WebGL Mount */}
        <div ref={containerRef} style={{ width: '100%', height, cursor: 'grab' }} />

        {/* Loading / Error overlays */}
        {loading && (
          <div
            style={{
              position: 'absolute',
              inset: 0,
              background: '#FFFFFF99',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontWeight: 750,
              zIndex: 6,
            }}
          >
            Generating fit-compensated 3D mesh…
          </div>
        )}
        {error && !loading && (
          <div
            style={{
              position: 'absolute',
              inset: 0,
              background: '#FDECEADD',
              color: 'var(--error-deep)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              padding: 24,
              textAlign: 'center',
              fontWeight: 700,
              zIndex: 6,
            }}
          >
            {error}
          </div>
        )}

        {/* Bottom Hints & Live Dimensions */}
        {mesh && (
          <div
            style={{
              position: 'absolute',
              bottom: 10,
              left: 12,
              right: 12,
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 8,
              flexWrap: 'wrap',
              pointerEvents: 'none',
            }}
          >
            <span
              className="xs"
              style={{
                background: '#FFFFFFCC',
                padding: '3px 9px',
                borderRadius: 999,
                fontWeight: 650,
                color: 'var(--muted)',
              }}
            >
              Drag to turn · Scroll to zoom
            </span>
            <span
              className="xs mono tabular"
              style={{
                background: '#17191CD9',
                color: '#fff',
                padding: '3px 10px',
                borderRadius: 999,
                fontWeight: 700,
              }}
            >
              {mesh.meta.dimensions_mm[0].toFixed(1)} × {mesh.meta.dimensions_mm[1].toFixed(1)} ×{' '}
              {mesh.meta.dimensions_mm[2].toFixed(1)} mm
            </span>
          </div>
        )}
        {extraOverlay}
      </div>

      {/* Print Meta & Active Fit-Zone Legend */}
      {showLegend && mesh && (
        <div className="stack-sm">
          <div className="wrap-row">
            <span
              className={`status-pill ${
                mesh.meta.supports_needed ? 'status-similar' : 'status-printable'
              }`}
            >
              {mesh.meta.orientation_note}
            </span>
            <span className="status-pill status-neutral tabular">
              ~{mesh.meta.estimated_weight_g.toFixed(1)} g PLA · ~{mesh.meta.estimated_time_min} min
            </span>
            <span className="status-pill status-neutral tabular">
              {mesh.meta.triangle_count.toLocaleString()} tris
            </span>
            {mesh.meta.scale_percent !== 100 && (
              <span className="status-pill status-violet tabular">
                {mesh.meta.scale_percent}% scale
              </span>
            )}
          </div>
          {activeZones.length > 0 && (
            <div className="wrap-row" style={{ gap: 6 }}>
              {activeZones.map((z) => (
                <div
                  key={z.zone_id}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 6,
                    background: 'var(--paper)',
                    border: '1px solid var(--line)',
                    borderRadius: 8,
                    padding: '4px 9px',
                    fontSize: '0.78rem',
                    fontWeight: 650,
                  }}
                >
                  <span
                    style={{
                      width: 11,
                      height: 11,
                      borderRadius: 3,
                      background: z.color,
                      display: 'inline-block',
                      flexShrink: 0,
                    }}
                  />
                  <span>{z.name}</span>
                  <span className="muted mono" style={{ fontWeight: 500 }}>
                    {z.description}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
