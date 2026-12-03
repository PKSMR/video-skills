import type React from "react";
import { useId } from "react";
import { AbsoluteFill, useVideoConfig } from "remotion";
import { getSafeArea } from "./designTokens";

type Props = {
  readonly lineColor?: string;
  readonly tickColor?: string;
  readonly dotColor?: string;
  readonly showHalftone?: boolean;
  readonly marginX?: number;
  readonly marginY?: number;
};

/** Structural editorial grid + zero-CPU inline SVG corner halftone backdrop with collision-free SVG IDs. */
export const ArchitecturalGrid: React.FC<Props> = ({
  lineColor = "rgba(100, 100, 100, 0.22)",
  tickColor = "#646464",
  dotColor = "rgba(100, 100, 100, 0.14)",
  showHalftone = true,
  marginX,
  marginY,
}) => {
  const { width, height } = useVideoConfig();
  const safe = getSafeArea(width, height, false);
  const mx = marginX ?? safe.marginX;
  const my = marginY ?? safe.marginTop;

  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const gradId = `halftone-${uid}`;
  const patId = `pat-${uid}`;
  const maskId = `mask-${uid}`;

  const cols = [
    mx,
    Math.round(width * 0.22),
    Math.round(width * 0.5),
    Math.round(width * 0.78),
    width - mx,
  ];
  const rows = [
    my,
    Math.round(height * 0.25),
    Math.round(height * 0.5),
    Math.round(height * 0.75),
    height - my,
  ];

  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} style={{ position: "absolute", inset: 0 }}>
        {showHalftone && (
          <defs>
            <pattern id={patId} width={20} height={20} patternUnits="userSpaceOnUse">
              <circle cx={10} cy={10} r={2.2} fill={dotColor} />
            </pattern>
            <radialGradient id={gradId} cx="78%" cy="32%" r="48%">
              <stop offset="0%" stopColor="white" stopOpacity={1} />
              <stop offset="100%" stopColor="white" stopOpacity={0} />
            </radialGradient>
            <mask id={maskId}>
              <rect width={width} height={height} fill={`url(#${gradId})`} />
            </mask>
          </defs>
        )}

        {showHalftone && <rect width={width} height={height} fill={`url(#${patId})`} mask={`url(#${maskId})`} />}

        {cols.map((x, idx) => (
          <line key={`c-${idx}`} x1={x} y1={0} x2={x} y2={height} stroke={lineColor} strokeWidth={1} />
        ))}
        {rows.map((y, idx) => (
          <line key={`r-${idx}`} x1={0} y1={y} x2={width} y2={y} stroke={lineColor} strokeWidth={1} />
        ))}

        {[
          [mx, my],
          [width - mx, my],
          [mx, height - my],
          [width - mx, height - my],
        ].map(([cx, cy], idx) => (
          <g key={`t-${idx}`} stroke={tickColor} strokeWidth={1.5} opacity={0.75}>
            <line x1={cx - 10} y1={cy} x2={cx + 10} y2={cy} />
            <line x1={cx} y1={cy - 10} x2={cx} y2={cy + 10} />
          </g>
        ))}
      </svg>
    </AbsoluteFill>
  );
};
