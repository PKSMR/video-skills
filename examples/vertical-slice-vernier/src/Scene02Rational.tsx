import type React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { VERNIER_COLORS, VERNIER_FONTS, clamp, detentSpring } from "./tokens";

export type Scene02Props = {
  /** Toggled between 'draft_v1' and 'revised_v2' during the WP01.5 selective revision experiment. */
  readonly variant?: "draft_v1" | "revised_v2";
};

/**
 * Scene 02 — EXACT RATIONAL TIME. (255 frames = 8.5 s)
 * Daylight architectural ivory drafting plate: mechanical brass caliper jaws lock onto 30000/1001.
 */
export const Scene02Rational: React.FC<Scene02Props> = ({ variant = "draft_v1" }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const isRevised = variant === "revised_v2";
  const caliperLock = detentSpring(frame, fps, 24);
  const titleIn = clamp(frame, [10, 32], [0, 1]);
  const ratioIn = clamp(frame, [34, 58], [0, 1]);
  const metricIn = detentSpring(frame, fps, 76);
  const latticeSweep = clamp(frame, [18, 92], [0, 1]);
  // Motivated optical vernier scan hairline gliding across locked [300, 720] span in revised_v2
  const scanProgress = clamp(frame, [32, 245], [0, 1], (t) => t);
  const scanX = 300 + scanProgress * 420;
  const globalFrameNum = 180 + frame;
  const exactAudioSample = Math.round((globalFrameNum / 30) * 48000);

  // Caliper jaw travel closing onto exact [start, end) interval
  const jawLeftX = 160 + caliperLock * 140; // settles at 300
  const jawRightX = 860 - caliperLock * 140; // settles at 720
  const locked = caliperLock > 0.96;

  // Phase-locked coupled waveform converging from residual error -> 0.000 ms
  const residErr = Math.max(0, 1 - clamp(frame, [15, 62], [0, 1])) * 0.9;
  const ptsA: string[] = [];
  const ptsB: string[] = [];
  for (let i = 0; i <= 72; i++) {
    const x = (i / 72) * 680;
    const ph = (i / 72) * Math.PI * 5 + frame * 0.14;
    ptsA.push(`${i === 0 ? "M" : "L"} ${x.toFixed(1)} ${(48 + Math.sin(ph) * 28).toFixed(1)}`);
    ptsB.push(`${i === 0 ? "M" : "L"} ${x.toFixed(1)} ${(48 + Math.sin(ph + residErr) * 28).toFixed(1)}`);
  }

  return (
    <AbsoluteFill style={{ backgroundColor: VERNIER_COLORS.ivory, overflow: "hidden" }}>
      {/* Architectural ivory drafting hairlines & precision Vernier ruler */}
      <svg width={1920} height={1080} style={{ position: "absolute", inset: 0 }}>
        <line x1={96} y1={84} x2={1824} y2={84} stroke={VERNIER_COLORS.hairlineLight} strokeWidth={1.5} />
        <line x1={96} y1={996} x2={1824} y2={996} stroke={VERNIER_COLORS.hairlineLight} strokeWidth={1.5} />
        <line x1={1040} y1={84} x2={1040} y2={996} stroke={VERNIER_COLORS.hairlineLight} strokeWidth={1.5} />

        {/* Subtle drafting dot matrix on left canvas */}
        <defs>
          <pattern id="vernier-ivory-dots" width={36} height={36} patternUnits="userSpaceOnUse">
            <circle cx={18} cy={18} r={1.2} fill="rgba(18,23,31,0.14)" />
          </pattern>
        </defs>
        <rect x={96} y={84} width={944} height={912} fill="url(#vernier-ivory-dots)" />

        {/* Precision horizontal rational rail */}
        <line
          x1={140}
          y1={460}
          x2={140 + 780 * latticeSweep}
          y2={460}
          stroke={VERNIER_COLORS.inkDark}
          strokeWidth={3}
        />
        {Array.from({ length: 37 }).map((_, idx) => {
          const x = 160 + idx * 20;
          const visible = x <= 140 + 780 * latticeSweep;
          if (!visible) return null;
          const major = idx % 6 === 0;
          return (
            <line
              key={idx}
              x1={x}
              y1={460 - (major ? 26 : 12)}
              x2={x}
              y2={460 + (major ? 26 : 12)}
              stroke={major ? VERNIER_COLORS.inkDark : "rgba(18,23,31,0.35)"}
              strokeWidth={major ? 2.5 : 1.2}
            />
          );
        })}

        {/* Active exact half-open interval highlight [start, end) */}
        <rect
          x={jawLeftX}
          y={416}
          width={Math.max(0, jawRightX - jawLeftX)}
          height={88}
          fill={isRevised ? "rgba(31, 157, 107, 0.14)" : "rgba(217, 155, 38, 0.16)"}
          stroke={isRevised ? VERNIER_COLORS.emerald : VERNIER_COLORS.brass}
          strokeWidth={2}
        />

        {/* Revised v2: live optical vernier scan hairline gliding across the locked interval */}
        {isRevised && locked && (
          <g>
            <line
              x1={scanX}
              y1={328}
              x2={scanX}
              y2={582}
              stroke={VERNIER_COLORS.emerald}
              strokeWidth={2}
              strokeDasharray="5 4"
            />
            <polygon
              points={`${scanX},316 ${scanX - 7},304 ${scanX + 7},304`}
              fill={VERNIER_COLORS.emerald}
            />
            <circle cx={scanX} cy={460} r={5} fill={VERNIER_COLORS.emerald} />
          </g>
        )}

        {/* Mechanical Brass Caliper Jaws */}
        <g>
          {/* Left jaw (closed inclusive bracket '[') */}
          <path
            d={`M ${jawLeftX - 42} 300 L ${jawLeftX} 300 L ${jawLeftX} 610 L ${jawLeftX - 18} 610 L ${jawLeftX - 42} 550 Z`}
            fill={VERNIER_COLORS.inkDark}
            stroke={VERNIER_COLORS.brass}
            strokeWidth={2.5}
          />
          <circle cx={jawLeftX} cy={460} r={8} fill={VERNIER_COLORS.emerald} stroke="#FFFFFF" strokeWidth={2.5} />

          {/* Right jaw (open exclusive boundary ')') */}
          <path
            d={`M ${jawRightX + 42} 300 L ${jawRightX} 300 L ${jawRightX} 610 L ${jawRightX + 18} 610 L ${jawRightX + 42} 550 Z`}
            fill={VERNIER_COLORS.inkDark}
            stroke={VERNIER_COLORS.brass}
            strokeWidth={2.5}
          />
          <circle cx={jawRightX} cy={460} r={8} fill={VERNIER_COLORS.ivory} stroke={VERNIER_COLORS.brass} strokeWidth={3} />
        </g>

        {/* Dimension callout line above caliper */}
        <line x1={jawLeftX} y1={258} x2={jawRightX} y2={258} stroke={VERNIER_COLORS.brass} strokeWidth={2} />
        <line x1={jawLeftX} y1={246} x2={jawLeftX} y2={270} stroke={VERNIER_COLORS.brass} strokeWidth={2} />
        <line x1={jawRightX} y1={246} x2={jawRightX} y2={270} stroke={VERNIER_COLORS.brass} strokeWidth={2} />
      </svg>

      {/* Caliper interval badge (centered mathematically over [300, 720] in revised_v2) */}
      <div
        style={{
          position: "absolute",
          left: isRevised ? 510 : 345,
          transform: isRevised ? "translateX(-50%)" : undefined,
          top: 205,
          padding: "7px 18px",
          backgroundColor: locked ? VERNIER_COLORS.inkDark : VERNIER_COLORS.ivoryCard,
          color: locked ? (isRevised ? "#6EE7B7" : VERNIER_COLORS.brassBright) : VERNIER_COLORS.inkDark,
          border: `1.5px solid ${VERNIER_COLORS.inkDark}`,
          fontFamily: VERNIER_FONTS.mono,
          fontSize: 16,
          fontWeight: 700,
          letterSpacing: "0.08em",
          whiteSpace: "nowrap",
        }}
      >
        {isRevised ? `INTERVAL [180, 435) · f${globalFrameNum} · LOCKED` : "INTERVAL [start, end) · LOCKED"}
      </div>

      {/* Synchronized waveform panel on lower-left */}
      <div
        style={{
          position: "absolute",
          left: 140,
          top: 668,
          width: 780,
          padding: "20px 24px",
          backgroundColor: VERNIER_COLORS.ivoryCard,
          border: `1.5px solid ${VERNIER_COLORS.inkDark}`,
          boxShadow: isRevised ? "6px 6px 0px #12171F" : undefined,
        }}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            fontFamily: VERNIER_FONTS.mono,
            fontSize: 14,
            fontWeight: 700,
            color: VERNIER_COLORS.inkDark,
            marginBottom: 10,
          }}
        >
          <span>PHASE-LOCKED RATIONAL WAVEFORM</span>
          <span style={{ color: VERNIER_COLORS.emerald, fontVariantNumeric: "tabular-nums" }}>
            ERROR: {(residErr * 12).toFixed(3)} ms
          </span>
        </div>
        <svg width={680} height={96} viewBox="0 0 680 96" style={{ width: "100%", height: 96 }}>
          <line x1={0} y1={48} x2={680} y2={48} stroke="rgba(18,23,31,0.14)" strokeWidth={1} />
          <path d={ptsA.join(" ")} fill="none" stroke={VERNIER_COLORS.inkDark} strokeWidth={2.5} />
          <path d={ptsB.join(" ")} fill="none" stroke={VERNIER_COLORS.emerald} strokeWidth={2.5} opacity={0.85} />
        </svg>
      </div>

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
          color: VERNIER_COLORS.inkDarkMuted,
        }}
      >
        <span>02 / RATIONAL ARITHMETIC ENGINE</span>
        <span style={{ color: VERNIER_COLORS.inkDark, fontWeight: 700 }}>
          {isRevised ? "REVISED CUT · 30000 / 1001 · 0.000 ms DRIFT" : "30000 / 1001 · EXACT RATIO"}
        </span>
      </div>

      {/* Right editorial specification column */}
      <div style={{ position: "absolute", left: 1096, top: 190, width: 730 }}>
        <div style={{ overflow: "hidden" }}>
          <div
            style={{
              fontFamily: VERNIER_FONTS.display,
              fontSize: isRevised ? 88 : 82,
              fontWeight: 800,
              letterSpacing: "-0.03em",
              lineHeight: 0.98,
              color: VERNIER_COLORS.inkDark,
              translate: `0px ${(1 - titleIn) * 105}%`,
            }}
          >
            EXACT
            <br />
            RATIONAL
            <br />
            <span style={{ color: isRevised ? VERNIER_COLORS.emerald : VERNIER_COLORS.brass }}>TIME.</span>
          </div>
        </div>

        {/* Big exact fraction proof block */}
        <div
          style={{
            marginTop: 36,
            padding: "24px 28px",
            backgroundColor: VERNIER_COLORS.inkDark,
            color: VERNIER_COLORS.ivory,
            borderLeft: `6px solid ${isRevised ? VERNIER_COLORS.emerald : VERNIER_COLORS.brass}`,
            opacity: ratioIn,
            translate: `0px ${(1 - ratioIn) * 16}px`,
          }}
        >
          <div style={{ fontFamily: VERNIER_FONTS.mono, fontSize: 14, letterSpacing: "0.12em", color: isRevised ? "#6EE7B7" : VERNIER_COLORS.brassBright }}>
            {isRevised ? "EXACT FRACTIONAL RATIO · ZERO ROUNDING DRIFT" : "EXACT FRACTIONAL REPRESENTATION"}
          </div>
          <div style={{ fontFamily: VERNIER_FONTS.mono, fontSize: 48, fontWeight: 700, marginTop: 8, fontVariantNumeric: "tabular-nums" }}>
            30000 / 1001 <span style={{ fontSize: 22, color: VERNIER_COLORS.inkLightMuted }}>fps</span>
          </div>
          {isRevised ? (
            <div style={{ marginTop: 12 }}>
              <div style={{ fontFamily: VERNIER_FONTS.display, fontSize: 20, color: "#E2E8F0", lineHeight: 1.35 }}>
                10 hours = 1,080,000 frames = 1,729,728,000 audio samples.
              </div>
              <div style={{ fontFamily: VERNIER_FONTS.mono, fontSize: 13, color: "#6EE7B7", marginTop: 8, letterSpacing: "0.08em", fontVariantNumeric: "tabular-nums" }}>
                LIVE SAMPLE LOCK: {exactAudioSample.toLocaleString("en-US")} / 1,152,000 @ 48 kHz
              </div>
            </div>
          ) : (
            <div style={{ fontFamily: VERNIER_FONTS.display, fontSize: 21, color: "#CBD5E1", marginTop: 10 }}>
              10 hours = 1,080,000 frames = 1,729,728,000 audio samples · zero cumulative error.
            </div>
          )}
        </div>

        {/* Revised edition high-contrast proof pills */}
        <div
          style={{
            marginTop: 28,
            display: "flex",
            gap: 16,
            opacity: frame < 76 ? 0 : Math.min(1, metricIn * 1.4),
            translate: `0px ${(1 - metricIn) * 14}px`,
          }}
        >
          {[
            { k: "INTERVALS", v: "Half-Open [t0, t1)" },
            { k: "VFR MEDIA", v: "Explicit PTS Map" },
            { k: "AUDIO SYNC", v: "48 kHz Exact" },
          ].map((item) => (
            <div
              key={item.k}
              style={{
                flex: 1,
                padding: "14px 16px",
                backgroundColor: VERNIER_COLORS.ivoryCard,
                border: `1.5px solid ${VERNIER_COLORS.inkDark}`,
              }}
            >
              <div style={{ fontFamily: VERNIER_FONTS.mono, fontSize: 12, color: VERNIER_COLORS.inkDarkMuted, letterSpacing: "0.1em" }}>
                {item.k}
              </div>
              <div style={{ fontFamily: VERNIER_FONTS.display, fontSize: 19, fontWeight: 700, color: VERNIER_COLORS.inkDark, marginTop: 4 }}>
                {item.v}
              </div>
            </div>
          ))}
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
          color: VERNIER_COLORS.inkDarkMuted,
        }}
      >
        <span>VERNIER INSTRUMENT · ACT II</span>
        <span>BOUNDARY CHECK: EXACT · 0.000 ms DRIFT</span>
      </div>
    </AbsoluteFill>
  );
};
