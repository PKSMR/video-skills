import type React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { VERNIER_COLORS, VERNIER_FONTS, clamp, detentSpring } from "./tokens";

/**
 * Scene 03 — CHANGE ONE SCENE. PRESERVE THE REST. (180 frames = 6.0 s)
 * Deep slate studio rail showing dependency fingerprints & selective cache reuse.
 */
export const Scene03Selective: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const headIn = clamp(frame, [8, 30], [0, 1]);
  const pulse = ((frame / 34) % 1);
  const sealLock = detentSpring(frame, fps, 92);

  const cards = [
    {
      id: "S01",
      title: "PHASE DRIFT",
      frames: "[0, 180) · 180f",
      hash: "sha256:8f41c2…e91a",
      status: "CACHE HIT · PRESERVED",
      accent: VERNIER_COLORS.emerald,
      delay: 22,
    },
    {
      id: "S02",
      title: "RATIONAL ENGINE",
      frames: "[180, 435) · 255f",
      hash: frame < 92 ? "sha256:recomputing…" : "sha256:3c94b7…04d2",
      status: frame < 92 ? "STALE · RE-RENDERING" : "REVISED · SEALED",
      accent: frame < 92 ? VERNIER_COLORS.brassBright : VERNIER_COLORS.emerald,
      delay: 36,
    },
    {
      id: "S03–04",
      title: "SELECTIVE + LOCK",
      frames: "[435, 720) · 285f",
      hash: "sha256:a72d0e…441f",
      status: "CACHE HIT · PRESERVED",
      accent: VERNIER_COLORS.emerald,
      delay: 50,
    },
  ];

  return (
    <AbsoluteFill style={{ backgroundColor: VERNIER_COLORS.slateDeep, overflow: "hidden" }}>
      <svg width={1920} height={1080} style={{ position: "absolute", inset: 0 }}>
        <line x1={96} y1={84} x2={1824} y2={84} stroke={VERNIER_COLORS.hairlineDark} strokeWidth={1} />
        <line x1={96} y1={996} x2={1824} y2={996} stroke={VERNIER_COLORS.hairlineDark} strokeWidth={1} />
        {/* Optical timeline bus connecting the three segments */}
        <line x1={140} y1={836} x2={1780} y2={836} stroke="rgba(241,245,249,0.2)" strokeWidth={3} />
        <circle cx={140 + pulse * 1640} cy={836} r={7} fill={VERNIER_COLORS.brassBright} />
        <circle cx={140 + ((pulse + 0.5) % 1) * 1640} cy={836} r={5} fill={VERNIER_COLORS.emerald} />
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
        <span>03 / FINGERPRINT-LOCKED SELECTIVE REVISION</span>
        <span style={{ color: VERNIER_COLORS.emerald }}>UNAFFECTED RANGES PRESERVED</span>
      </div>

      {/* Editorial headline */}
      <div style={{ position: "absolute", left: 96, top: 132, right: 96 }}>
        <div style={{ overflow: "hidden" }}>
          <div
            style={{
              fontFamily: VERNIER_FONTS.display,
              fontSize: 72,
              fontWeight: 800,
              letterSpacing: "-0.025em",
              color: VERNIER_COLORS.inkLight,
              translate: `0px ${(1 - headIn) * 110}%`,
            }}
          >
            CHANGE ONE SCENE.{" "}
            <span style={{ color: VERNIER_COLORS.brassBright }}>PRESERVE THE REST.</span>
          </div>
        </div>
        <div
          style={{
            marginTop: 14,
            fontFamily: VERNIER_FONTS.display,
            fontSize: 25,
            color: VERNIER_COLORS.inkLightMuted,
            opacity: headIn,
          }}
        >
          Every approval binds artifact hashes, fonts, assets, and transition overlaps—invalidating only what actually changed.
        </div>
      </div>

      {/* Three module dependency cards */}
      <div
        style={{
          position: "absolute",
          left: 96,
          right: 96,
          top: 348,
          display: "flex",
          gap: 36,
        }}
      >
        {cards.map((c, idx) => {
          const pop = detentSpring(frame, fps, c.delay);
          const isMiddle = idx === 1;
          return (
            <div
              key={c.id}
              style={{
                flex: 1,
                backgroundColor: VERNIER_COLORS.slateCard,
                border: `2px solid ${isMiddle ? c.accent : VERNIER_COLORS.hairlineDark}`,
                borderTop: `6px solid ${c.accent}`,
                padding: "28px 28px 26px",
                opacity: frame < c.delay ? 0 : Math.min(1, pop * 1.5),
                translate: `0px ${(1 - pop) * 26}px`,
                display: "flex",
                flexDirection: "column",
                justifyContent: "space-between",
                minHeight: 370,
              }}
            >
              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span style={{ fontFamily: VERNIER_FONTS.mono, fontSize: 16, fontWeight: 700, color: c.accent, letterSpacing: "0.1em" }}>
                    {c.id}
                  </span>
                  <span style={{ fontFamily: VERNIER_FONTS.mono, fontSize: 14, color: VERNIER_COLORS.inkLightMuted }}>
                    {c.frames}
                  </span>
                </div>
                <div style={{ fontFamily: VERNIER_FONTS.display, fontSize: 34, fontWeight: 800, color: VERNIER_COLORS.inkLight, marginTop: 18 }}>
                  {c.title}
                </div>
                <div
                  style={{
                    marginTop: 22,
                    padding: "12px 14px",
                    backgroundColor: "#0C1016",
                    border: `1px solid ${VERNIER_COLORS.hairlineDark}`,
                    fontFamily: VERNIER_FONTS.mono,
                    fontSize: 16,
                    color: VERNIER_COLORS.inkLight,
                    fontVariantNumeric: "tabular-nums",
                  }}
                >
                  {c.hash}
                </div>
              </div>

              <div
                style={{
                  marginTop: 28,
                  padding: "11px 14px",
                  backgroundColor: isMiddle && frame < 92 ? "rgba(217,155,38,0.14)" : "rgba(31,157,107,0.14)",
                  border: `1px solid ${c.accent}`,
                  fontFamily: VERNIER_FONTS.mono,
                  fontSize: 15,
                  fontWeight: 700,
                  letterSpacing: "0.08em",
                  color: c.accent,
                  textAlign: "center",
                }}
              >
                {c.status}
              </div>
            </div>
          );
        })}
      </div>

      {/* Continuous audio bus annotation */}
      <div
        style={{
          position: "absolute",
          left: 96,
          right: 96,
          top: 862,
          display: "flex",
          justifyContent: "space-between",
          fontFamily: VERNIER_FONTS.mono,
          fontSize: 15,
          color: VERNIER_COLORS.inkLightMuted,
          opacity: frame < 92 ? 0.55 : 0.65 + 0.35 * sealLock,
        }}
      >
        <span>CONTINUOUS 48 kHz STEREO MASTER · ZERO SPLICE SEAMS</span>
        <span style={{ color: VERNIER_COLORS.brassBright }}>TRANSITION WINDOWS [180, 195) & [420, 435) INCLUDED IN RECOMPUTE</span>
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
        <span>VERNIER INSTRUMENT · ACT III</span>
        <span>ATOMIC REVISION STATE · TRUST-MONOTONIC CACHE</span>
      </div>
    </AbsoluteFill>
  );
};
