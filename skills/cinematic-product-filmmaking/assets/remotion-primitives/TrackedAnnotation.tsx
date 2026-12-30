import type React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { clampInterpolate, EDITORIAL_EASE, tightSpring } from "./animationPrimitives";
import { DEFAULT_STUDIO_THEME, type FilmTheme } from "./designTokens";

export type Placement = "auto" | "top-left" | "top-right" | "bottom-left" | "bottom-right";
export type AnnotationStyle = "bracket" | "underline" | "box";

type Props = {
  /** Native source coordinates inside ViewportFrame. */
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
  /** Optional native source bounds (sourceWidth, sourceHeight) for automatic edge-safe label placement. */
  readonly sourceBounds?: { readonly width: number; readonly height: number };
  readonly label?: string;
  readonly startFrame?: number;
  readonly durationInFrames?: number;
  readonly enterFrames?: number;
  readonly exitFrames?: number;
  readonly labelPlacement?: Placement;
  readonly variant?: AnnotationStyle;
  readonly theme?: Partial<FilmTheme>;
};

/** Restrained editorial UI highlight with bounded enter-hold-exit lifecycle and edge-aware pill placement. */
export const TrackedAnnotation: React.FC<Props> = ({
  x,
  y,
  width,
  height,
  sourceBounds,
  label,
  startFrame = 0,
  durationInFrames = 48,
  enterFrames = 7,
  exitFrames = 7,
  labelPlacement = "auto",
  variant = "bracket",
  theme: themeOverrides,
}) => {
  if (!(width > 0 && height > 0 && durationInFrames > 0)) {
    throw new Error("TrackedAnnotation requires positive width, height, and durationInFrames.");
  }

  const theme = { ...DEFAULT_STUDIO_THEME, ...themeOverrides };
  const surfaceInk = theme.surfaceInk ?? "#FFFFFF";
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  if (frame < startFrame || frame >= startFrame + durationInFrames) return null;

  const localFrame = frame - startFrame;
  const safeEnter = Math.max(1, Math.min(enterFrames, Math.floor(durationInFrames * 0.4)));
  const safeExit = Math.max(1, Math.min(exitFrames, Math.floor(durationInFrames * 0.4)));

  const enterProgress = clampInterpolate(localFrame, [0, safeEnter], [0, 1], EDITORIAL_EASE);
  const exitProgress = clampInterpolate(
    localFrame,
    [durationInFrames - safeExit, durationInFrames],
    [1, 0],
    EDITORIAL_EASE,
  );
  const visibility = Math.min(enterProgress, exitProgress);
  const pillSpring = tightSpring(localFrame, fps, Math.min(2, Math.floor(durationInFrames * 0.1)));

  const pad = 8;
  const rx = x - pad;
  const ry = y - pad;
  const rw = width + pad * 2;
  const rh = height + pad * 2;
  const cornerLen = Math.min(26, Math.round(Math.min(rw, rh) * 0.34));
  const perimeter = (rw + rh) * 2;

  let resolvedPlacement: Exclude<Placement, "auto">;
  if (labelPlacement !== "auto") {
    resolvedPlacement = labelPlacement;
  } else if (sourceBounds) {
    const placeTop = y + rh + 60 > sourceBounds.height && y > 64;
    const placeRight = x + 220 > sourceBounds.width;
    resolvedPlacement = `${placeTop ? "top" : "bottom"}-${placeRight ? "right" : "left"}`;
  } else {
    resolvedPlacement = "bottom-right";
  }

  const isTop = resolvedPlacement.startsWith("top");
  const isRight = resolvedPlacement.endsWith("right");
  const pillPosition: React.CSSProperties = {
    position: "absolute",
    ...(isTop ? { bottom: rh + 10 } : { top: rh + 10 }),
    ...(isRight ? { right: 0 } : { left: 0 }),
  };

  return (
    <div style={{ position: "absolute", left: rx, top: ry, width: rw, height: rh, pointerEvents: "none", opacity: exitProgress }}>
      <svg width={rw} height={rh} viewBox={`0 0 ${rw} ${rh}`} style={{ position: "absolute", inset: 0, overflow: "visible" }}>
        {variant === "box" && (
          <rect
            x={0} y={0} width={rw} height={rh}
            fill={theme.accentPrimary} fillOpacity={0.07} stroke={theme.accentPrimary} strokeWidth={4}
            strokeDasharray={perimeter} strokeDashoffset={perimeter * (1 - enterProgress)}
          />
        )}
        {variant === "bracket" && (
          <>
            <rect x={0} y={0} width={rw} height={rh} fill={theme.accentPrimary} fillOpacity={0.06} opacity={visibility} />
            <g stroke={theme.accentPrimary} strokeWidth={5} strokeLinecap="square" fill="none" opacity={visibility}>
              <path d={`M 0 ${cornerLen} L 0 0 L ${cornerLen} 0`} />
              <path d={`M ${rw - cornerLen} 0 L ${rw} 0 L ${rw} ${cornerLen}`} />
              <path d={`M 0 ${rh - cornerLen} L 0 ${rh} L ${cornerLen} ${rh}`} />
              <path d={`M ${rw - cornerLen} ${rh} L ${rw} ${rh} L ${rw} ${rh - cornerLen}`} />
            </g>
          </>
        )}
        {variant === "underline" && (
          <line
            x1={0} y1={rh} x2={rw * enterProgress} y2={rh}
            stroke={theme.accentPrimary} strokeWidth={6} strokeLinecap="square"
          />
        )}
      </svg>

      {label && (
        <div
          style={{
            ...pillPosition,
            backgroundColor: theme.surfaceBg,
            color: surfaceInk,
            border: `2px solid ${theme.accentPrimary}`,
            boxShadow: `3px 3px 0px ${theme.shadowColor}`,
            padding: "7px 12px",
            fontFamily: theme.monoFont,
            fontSize: 17,
            fontWeight: 600,
            maxWidth: 360,
            whiteSpace: "nowrap",
            overflow: "hidden",
            textOverflow: "ellipsis",
            scale: `${0.92 + pillSpring * 0.08}`,
            opacity: visibility,
          }}
        >
          {label}
        </div>
      )}
    </div>
  );
};
