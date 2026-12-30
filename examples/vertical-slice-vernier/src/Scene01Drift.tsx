import type React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { VERNIER_COLORS, VERNIER_FONTS, clamp, detentSpring } from "./tokens";

/**
 * Scene 01 — FLOAT DRIFTS. FRAMES SLIP. (195 frames = 6.5 s)
 * Obsidian optical watchmaker dial + coupled waveform visibly fracturing under float drift.
 */
export const Scene01Drift: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const dialReveal = clamp(frame, [0, 24], [0, 1]);
  const driftProgress = clamp(frame, [26, 170], [0, 1]);
  const driftMs = driftProgress * 36.04;

  const h1 = clamp(frame, [14, 34], [0, 1]);
  const h2 = clamp(frame, [30, 50], [0, 1]);
  const sub = clamp(frame, [50, 72], [0, 1]);
  const alertPop = detentSpring(frame, fps, 78);

  const cx = 540;
  const cy = 505;
  const radius = 290;
  const refAngle = -90 + frame * 1.15;
  const errAngle = refAngle + driftProgress * 19.5;

  // Build coupled reference (brass) vs drifting (vermilion) phase waveforms
  const waveW = 720;
  const wavePtsRef: string[] = [];
  const wavePtsErr: string[] = [];
  for (let i = 0; i <= 80; i++) {
    const x = (i / 80) * waveW;
    const phase = (i / 80) * Math.PI * 6 + frame * 0.14;
    const yRef = 54 + Math.sin(phase) * 32;
    const yErr = 54 + Math.sin(phase + driftProgress * 1.55) * 32;
    wavePtsRef.push(`${i === 0 ? "M" : "L"} ${x.toFixed(1)} ${yRef.toFixed(1)}`);
    wavePtsErr.push(`${i === 0 ? "M" : "L"} ${x.toFixed(1)} ${yErr.toFixed(1)}`);
  }

  return (
    <AbsoluteFill style={{ backgroundColor: VERNIER_COLORS.obsidian, overflow: "hidden" }}>
      {/* Precision drafting hairlines */}
      <svg width={1920} height={1080} style={{ position: "absolute", inset: 0 }}>
        <line x1={96} y1={84} x2={1824} y2={84} stroke={VERNIER_COLORS.hairlineDark} strokeWidth={1} />
        <line x1={96} y1={996} x2={1824} y2={996} stroke={VERNIER_COLORS.hairlineDark} strokeWidth={1} />
        <line x1={1040} y1={84} x2={1040} y2={996} stroke={VERNIER_COLORS.hairlineDark} strokeWidth={1} />

        {/* Engraved 120-tick watchmaker optical dial */}
        <g opacity={dialReveal}>
          <circle cx={cx} cy={cy} r={radius + 36} fill="none" stroke="rgba(217,155,38,0.16)" strokeWidth={1} />
          <circle cx={cx} cy={cy} r={radius} fill="#101620" stroke={VERNIER_COLORS.hairlineDark} strokeWidth={1.5} />
          {Array.from({ length: 120 }).map((_, idx) => {
            const ang = (idx * 3 * Math.PI) / 180;
            const isMajor = idx % 10 === 0;
            const isMed = idx % 5 === 0;
            const rOuter = radius - 6;
            const rInner = rOuter - (isMajor ? 22 : isMed ? 14 : 7);
            const x1 = cx + Math.cos(ang) * rInner;
            const y1 = cy + Math.sin(ang) * rInner;
            const x2 = cx + Math.cos(ang) * rOuter;
            const y2 = cy + Math.sin(ang) * rOuter;
            return (
              <line
                key={idx}
                x1={x1}
                y1={y1}
                x2={x2}
                y2={y2}
                stroke={isMajor ? VERNIER_COLORS.brass : "rgba(241,245,249,0.28)"}
                strokeWidth={isMajor ? 2 : 1}
              />
            );
          })}

          {/* Slip arc sector between true rational hand and drifted float hand */}
          {driftProgress > 0.02 && (
            <path
              d={(() => {
                const a0 = (refAngle * Math.PI) / 180;
                const a1 = (errAngle * Math.PI) / 180;
                const rArc = radius - 42;
                const sx = cx + Math.cos(a0) * rArc;
                const sy = cy + Math.sin(a0) * rArc;
                const ex = cx + Math.cos(a1) * rArc;
                const ey = cy + Math.sin(a1) * rArc;
                return `M ${cx} ${cy} L ${sx.toFixed(1)} ${sy.toFixed(1)} A ${rArc} ${rArc} 0 0 1 ${ex.toFixed(1)} ${ey.toFixed(1)} Z`;
              })()}
              fill="rgba(224, 79, 51, 0.22)"
            />
          )}

          {/* Reference needle (brass) */}
          <line
            x1={cx}
            y1={cy}
            x2={cx + Math.cos((refAngle * Math.PI) / 180) * (radius - 34)}
            y2={cy + Math.sin((refAngle * Math.PI) / 180) * (radius - 34)}
            stroke={VERNIER_COLORS.brassBright}
            strokeWidth={3.5}
            strokeLinecap="round"
          />
          {/* Drifted float needle (vermilion) */}
          <line
            x1={cx}
            y1={cy}
            x2={cx + Math.cos((errAngle * Math.PI) / 180) * (radius - 52)}
            y2={cy + Math.sin((errAngle * Math.PI) / 180) * (radius - 52)}
            stroke={VERNIER_COLORS.vermilion}
            strokeWidth={3}
            strokeDasharray="8 5"
            strokeLinecap="round"
          />
          <circle cx={cx} cy={cy} r={9} fill={VERNIER_COLORS.obsidian} stroke={VERNIER_COLORS.brassBright} strokeWidth={3} />
        </g>
      </svg>

      {/* Top instrument metadata bar */}
      <div
        style={{
          position: "absolute",
          left: 96,
          right: 96,
          top: 38,
          display: "flex",
          justifyContent: "space-between",
          fontFamily: VERNIER_FONTS.mono,
          fontSize: 15,
          letterSpacing: "0.14em",
          color: VERNIER_COLORS.inkLightMuted,
        }}
      >
        <span>01 / PHASE DRIFT TELEMETRY</span>
        <span style={{ color: VERNIER_COLORS.vermilion, fontVariantNumeric: "tabular-nums" }}>
          FLOAT APPROX 29.9700 · Δ +{driftMs.toFixed(2)} ms
        </span>
      </div>

      {/* Right editorial thesis column */}
      <div style={{ position: "absolute", left: 1096, top: 215, width: 730 }}>
        <div style={{ overflow: "hidden" }}>
          <div
            style={{
              fontFamily: VERNIER_FONTS.display,
              fontSize: 92,
              fontWeight: 800,
              letterSpacing: "-0.03em",
              lineHeight: 0.98,
              color: VERNIER_COLORS.inkLight,
              translate: `0px ${(1 - h1) * 105}%`,
            }}
          >
            FLOAT DRIFTS.
          </div>
        </div>
        <div style={{ overflow: "hidden", marginTop: 10 }}>
          <div
            style={{
              fontFamily: VERNIER_FONTS.display,
              fontSize: 92,
              fontWeight: 800,
              letterSpacing: "-0.03em",
              lineHeight: 0.98,
              color: VERNIER_COLORS.vermilion,
              translate: `0px ${(1 - h2) * 105}%`,
            }}
          >
            FRAMES SLIP.
          </div>
        </div>

        <div
          style={{
            marginTop: 28,
            fontFamily: VERNIER_FONTS.display,
            fontSize: 27,
            lineHeight: 1.42,
            color: VERNIER_COLORS.inkLightMuted,
            opacity: sub,
            translate: `0px ${(1 - sub) * 14}px`,
            maxWidth: 650,
          }}
        >
          Decimal frame-rate shortcuts accumulate sub-frame error across edits, captions, and audio cuts.
        </div>

        {/* Live coupled waveform card */}
        <div
          style={{
            marginTop: 48,
            padding: "22px 24px",
            backgroundColor: VERNIER_COLORS.slateCard,
            border: `1px solid ${VERNIER_COLORS.hairlineDark}`,
            borderLeft: `4px solid ${VERNIER_COLORS.vermilion}`,
            opacity: frame < 78 ? 0 : Math.min(1, alertPop * 1.4),
            translate: `0px ${(1 - alertPop) * 18}px`,
          }}
        >
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              fontFamily: VERNIER_FONTS.mono,
              fontSize: 14,
              letterSpacing: "0.08em",
              color: VERNIER_COLORS.inkLightMuted,
              marginBottom: 14,
            }}
          >
            <span>REF RATIONAL VS FLOAT APPROX</span>
            <span style={{ color: VERNIER_COLORS.vermilion, fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>
              OUT OF PHASE +{driftMs.toFixed(2)} ms
            </span>
          </div>
          <svg width={720} height={108} viewBox="0 0 720 108" style={{ width: "100%", height: 108 }}>
            <line x1={0} y1={54} x2={720} y2={54} stroke="rgba(241,245,249,0.12)" strokeWidth={1} />
            <path d={wavePtsRef.join(" ")} fill="none" stroke={VERNIER_COLORS.brassBright} strokeWidth={2.5} />
            <path d={wavePtsErr.join(" ")} fill="none" stroke={VERNIER_COLORS.vermilion} strokeWidth={2.5} strokeDasharray="7 5" />
          </svg>
        </div>
      </div>

      {/* Bottom scale bar */}
      <div
        style={{
          position: "absolute",
          left: 96,
          right: 96,
          bottom: 34,
          display: "flex",
          justifyContent: "space-between",
          fontFamily: VERNIER_FONTS.mono,
          fontSize: 13,
          letterSpacing: "0.1em",
          color: "rgba(148,163,184,0.7)",
        }}
      >
        <span>VERNIER INSTRUMENT · ACT I</span>
        <span>HALF-OPEN BOUNDARY CHECK: FAILED (FLOAT)</span>
      </div>
    </AbsoluteFill>
  );
};
