import React from 'react';

interface FitSimulatorSVGProps {
  studDeltaMm: number;
  onChangeStudDelta: (val: number) => void;
}

export const FitSimulatorSVG: React.FC<FitSimulatorSVGProps> = ({
  studDeltaMm,
  onChangeStudDelta,
}) => {
  // Visual exaggeration so tenths of a millimeter read unmistakably on screen
  const pxOffset = studDeltaMm * 46; // -0.15 -> -6.9px, +0.075 -> +3.45px, +0.20 -> +9.2px

  let verdict: 'loose' | 'snug' | 'tight' = 'snug';
  let verdictText = 'Clutches, and comes apart by hand';
  let pillStyle: React.CSSProperties = {
    background: 'var(--ink)',
    color: '#fff',
    border: '1.5px solid var(--ink)',
  };

  if (studDeltaMm <= 0.03) {
    verdict = 'loose';
    verdictText = 'Rattles: bricks fall apart';
    pillStyle = {
      background: '#EFEAFE',
      color: 'var(--violet-deep)',
      border: '1.5px solid var(--violet)',
    };
  } else if (studDeltaMm >= 0.125) {
    verdict = 'tight';
    verdictText = 'Too tight: hard to press, may crack';
    pillStyle = {
      background: '#FDECEA',
      color: 'var(--error-deep)',
      border: '1.5px solid var(--error)',
    };
  }

  const studLeftX = 110 - pxOffset * 0.65;
  const studRightX = 166 + pxOffset * 0.65;
  const leftOverlap = Math.max(0, 110 - studLeftX);
  const rightOverlap = Math.max(0, studRightX - 166);

  // Wall gap indicator
  const showGap = studDeltaMm < 0.04;
  const showCrush = studDeltaMm >= 0.12;

  return (
    <div
      className="card"
      style={{
        background: 'var(--soft)',
        padding: 18,
        borderRadius: 16,
      }}
    >
      <div className="flex-between" style={{ marginBottom: 8, flexWrap: 'wrap' }}>
        <span className="xs" style={{ fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--muted)' }}>
          Interactive Clutch Cross-Section
        </span>
        <span className="xs" style={{ fontWeight: 700, color: 'var(--muted)' }}>
          Top: printed brick · Bottom: real brick
        </span>
      </div>

      <svg
        viewBox="0 0 380 212"
        style={{ width: '100%', height: 'auto', display: 'block', background: '#fff', borderRadius: 12, border: '1px solid var(--line)' }}
        role="img"
        aria-label="Cross-section of a printed brick clutching onto a genuine brick stud"
      >
        <defs>
          <pattern id="hatchInk" width="8" height="8" patternTransform="rotate(45)" patternUnits="userSpaceOnUse">
            <line x1="0" y1="0" x2="0" y2="8" stroke="#17191C" strokeWidth="1.4" strokeOpacity="0.28" />
          </pattern>
          <pattern id="hatchViolet" width="8" height="8" patternTransform="rotate(-45)" patternUnits="userSpaceOnUse">
            <line x1="0" y1="0" x2="0" y2="8" stroke="#6C4BE8" strokeWidth="1.6" strokeOpacity="0.34" />
          </pattern>
        </defs>

        {/* Subtle baseline */}
        <line x1="20" y1="150" x2="360" y2="150" stroke="#EAE9E5" strokeWidth="2" />

        {/* Real brick base (violet hatch) */}
        <path
          d="M 78 150 L 302 150 L 302 194 L 278 184 L 250 196 L 218 184 L 190 196 L 160 184 L 130 196 L 102 184 L 78 194 Z"
          fill="url(#hatchViolet)"
          stroke="#6C4BE8"
          strokeWidth="2"
        />

        {/* Real brick left stud */}
        <rect
          x={110}
          y={114}
          width={56}
          height={36}
          fill="url(#hatchViolet)"
          stroke="#6C4BE8"
          strokeWidth="2"
        />
        {/* Real brick right stud */}
        <rect
          x={214}
          y={114}
          width={56}
          height={36}
          fill="url(#hatchViolet)"
          stroke="#6C4BE8"
          strokeWidth="2"
        />

        {/* Printed brick outer walls + top deck (black hatch) */}
        <path
          d={`M ${90 - pxOffset * 0.5} 24 L ${290 + pxOffset * 0.5} 24 L ${290 + pxOffset * 0.5} 150 L ${270 + pxOffset * 0.5} 150 L ${270 + pxOffset * 0.5} 52 L ${110 - pxOffset * 0.5} 52 L ${110 - pxOffset * 0.5} 150 L ${90 - pxOffset * 0.5} 150 Z`}
          fill="url(#hatchInk)"
          stroke="#17191C"
          strokeWidth="2.2"
        />

        {/* Printed brick underside center tube */}
        <rect x={166} y={52} width={11} height={98} fill="url(#hatchInk)" stroke="#17191C" strokeWidth="2" />
        <rect x={203} y={52} width={11} height={98} fill="url(#hatchInk)" stroke="#17191C" strokeWidth="2" />

        {/* Dynamic contact / clearance highlight bands */}
        {showGap && (
          <>
            <rect x={110 - Math.max(4, Math.abs(pxOffset))} y={114} width={Math.max(4, Math.abs(pxOffset))} height={36} fill="#5CC0F2" fillOpacity="0.65" />
            <rect x={270} y={114} width={Math.max(4, Math.abs(pxOffset))} height={36} fill="#5CC0F2" fillOpacity="0.65" />
          </>
        )}
        {!showGap && !showCrush && (
          <>
            <rect x={108} y={114} width={4} height={36} fill="#2EE6A6" fillOpacity="0.9" />
            <rect x={268} y={114} width={4} height={36} fill="#2EE6A6" fillOpacity="0.9" />
            <rect x={165} y={114} width={4} height={36} fill="#2EE6A6" fillOpacity="0.9" />
            <rect x={211} y={114} width={4} height={36} fill="#2EE6A6" fillOpacity="0.9" />
          </>
        )}
        {showCrush && (
          <>
            <rect x={106 - Math.min(4, leftOverlap)} y={114} width={8 + Math.min(4, leftOverlap)} height={36} fill="#C4321F" fillOpacity="0.58" />
            <rect x={266} y={114} width={8 + Math.min(4, rightOverlap)} height={36} fill="#C4321F" fillOpacity="0.58" />
            <rect x={163} y={114} width={8} height={36} fill="#C4321F" fillOpacity="0.52" />
            <rect x={209} y={114} width={8} height={36} fill="#C4321F" fillOpacity="0.52" />
          </>
        )}

        {/* Callout labels */}
        <line x1="171" y1="84" x2="62" y2="84" stroke="#17191C" strokeWidth="1.4" />
        <rect x="20" y="73" width="44" height="22" rx="4" fill="#2FA35B" />
        <text x="42" y="88" textAnchor="middle" fill="#fff" fontSize="12" fontWeight="750">tube</text>

        <line x1="290" y1="84" x2="318" y2="84" stroke="#17191C" strokeWidth="1.4" />
        <rect x="316" y="73" width="46" height="22" rx="4" fill="#8FA6C8" />
        <text x="339" y="88" textAnchor="middle" fill="#17191C" fontSize="12" fontWeight="750">wall</text>

        <line x1="270" y1="132" x2="318" y2="132" stroke="#6C4BE8" strokeWidth="1.4" />
        <rect x="316" y="121" width="46" height="22" rx="4" fill="#C91A09" />
        <text x="339" y="136" textAnchor="middle" fill="#fff" fontSize="12" fontWeight="750">stud</text>
      </svg>

      {/* Readout & Verdict Pill */}
      <div className="flex-between" style={{ marginTop: 12, flexWrap: 'wrap', gap: 8 }}>
        <div className="mono tabular" style={{ fontSize: '1.5rem', fontWeight: 900, letterSpacing: '-0.02em' }}>
          {studDeltaMm >= 0 ? '+' : ''}
          {studDeltaMm.toFixed(3)} mm
        </div>
        <span
          data-verdict={verdict}
          style={{
            ...pillStyle,
            padding: '5px 12px',
            borderRadius: 999,
            fontSize: '0.82rem',
            fontWeight: 750,
          }}
        >
          {verdictText}
        </span>
      </div>

      {/* Stud Slider Control */}
      <div className="flex-row" style={{ marginTop: 10, gap: 10 }}>
        <label htmlFor="sim-stud-slider" className="xs" style={{ fontWeight: 800, whiteSpace: 'nowrap' }}>
          Stud size
        </label>
        <input
          id="sim-stud-slider"
          type="range"
          min={-0.15}
          max={0.2}
          step={0.005}
          value={Math.max(-0.15, Math.min(0.2, studDeltaMm))}
          onChange={(e) => onChangeStudDelta(parseFloat(e.target.value))}
          className="stud-slider"
          style={{ ['--slider-color' as string]: verdict === 'tight' ? '#C4321F' : verdict === 'loose' ? '#4F46E5' : '#2EE6A6' }}
        />
        <button
          type="button"
          className="btn btn-plain btn-sm"
          onClick={() => onChangeStudDelta(0.075)}
          style={{ whiteSpace: 'nowrap' }}
        >
          Try +0.075 mm
        </button>
      </div>
    </div>
  );
};
