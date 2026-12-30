import type React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { VERNIER_COLORS, VERNIER_FONTS, clamp, detentSpring } from "./tokens";

/**
 * Scene 04 — VERNIER CLOSING LOCK. (135 frames = 4.5 s)
 * Concentric engraved optical reticle converges cleanly into final wordmark and quiet breath.
 */
export const Scene04Lock: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const converge = detentSpring(frame, fps, 6);
  const wordIn = clamp(frame, [26, 52], [0, 1]);
  const ruleIn = clamp(frame, [44, 68], [0, 1]);
  const subIn = clamp(frame, [56, 78], [0, 1]);

  const cx = 960;
  const cy = 445;
  const outerR = 135 + (1 - converge) * 160;
  const innerR = 76 + (1 - converge) * 90;

  return (
    <AbsoluteFill style={{ backgroundColor: VERNIER_COLORS.obsidian, overflow: "hidden" }}>
      <svg width={1920} height={1080} style={{ position: "absolute", inset: 0 }}>
        {/* Concentric optical reticle */}
        <circle cx={cx} cy={cy} r={outerR} fill="none" stroke="rgba(217,155,38,0.28)" strokeWidth={1.5} />
        <circle cx={cx} cy={cy} r={innerR} fill="none" stroke={VERNIER_COLORS.brassBright} strokeWidth={2.5} />

        {/* 4 converging cardinal vernier pointers */}
        {[0, 90, 180, 270].map((deg) => {
          const rad = (deg * Math.PI) / 180;
          const r1 = innerR - 14;
          const r2 = outerR + 26;
          return (
            <line
              key={deg}
              x1={cx + Math.cos(rad) * r1}
              y1={cy + Math.sin(rad) * r1}
              x2={cx + Math.cos(rad) * r2}
              y2={cy + Math.sin(rad) * r2}
              stroke={VERNIER_COLORS.brassBright}
              strokeWidth={2.5}
            />
          );
        })}

        {/* Engraved 36-tick bezel */}
        {Array.from({ length: 36 }).map((_, idx) => {
          const ang = ((idx * 10 + (1 - converge) * 28) * Math.PI) / 180;
          const rA = innerR + 6;
          const rB = innerR + (idx % 3 === 0 ? 22 : 12);
          return (
            <line
              key={idx}
              x1={cx + Math.cos(ang) * rA}
              y1={cy + Math.sin(ang) * rA}
              x2={cx + Math.cos(ang) * rB}
              y2={cy + Math.sin(ang) * rB}
              stroke={idx % 3 === 0 ? VERNIER_COLORS.brassBright : "rgba(241,245,249,0.25)"}
              strokeWidth={idx % 3 === 0 ? 2 : 1}
            />
          );
        })}

        {/* Central brass detent diamond */}
        <polygon
          points={`${cx},${cy - 14} ${cx + 14},${cy} ${cx},${cy + 14} ${cx - 14},${cy}`}
          fill={VERNIER_COLORS.brassBright}
          opacity={Math.min(1, converge * 1.4)}
        />
      </svg>

      {/* Wordmark lockup */}
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          top: 632,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
        }}
      >
        <div style={{ overflow: "hidden" }}>
          <div
            style={{
              fontFamily: VERNIER_FONTS.display,
              fontSize: 96,
              fontWeight: 800,
              letterSpacing: "0.28em",
              paddingLeft: "0.28em",
              color: VERNIER_COLORS.inkLight,
              translate: `0px ${(1 - wordIn) * 110}%`,
            }}
          >
            VERNIER
          </div>
        </div>

        <div
          style={{
            marginTop: 22,
            width: 320 * ruleIn,
            height: 2,
            backgroundColor: VERNIER_COLORS.brassBright,
          }}
        />

        <div
          style={{
            marginTop: 22,
            fontFamily: VERNIER_FONTS.mono,
            fontSize: 21,
            letterSpacing: "0.26em",
            color: VERNIER_COLORS.inkLightMuted,
            opacity: subIn,
            translate: `0px ${(1 - subIn) * 10}px`,
          }}
        >
          ZERO DRIFT · EXACT RATIO
        </div>
      </div>

      {/* Subtle footer provenance */}
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          bottom: 40,
          textAlign: "center",
          fontFamily: VERNIER_FONTS.mono,
          fontSize: 13,
          letterSpacing: "0.14em",
          color: "rgba(148,163,184,0.52)",
          opacity: subIn,
        }}
      >
        VIDEO SKILLS 2.0 VERTICAL SLICE · 100% ORIGINAL PROCEDURAL ASSETS · MIT
      </div>
    </AbsoluteFill>
  );
};
