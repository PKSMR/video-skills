import { Video } from "@remotion/media";
import type React from "react";
import { staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { clampInterpolate, EDITORIAL_EASE, SMOOTH_CAMERA_EASE } from "./animationPrimitives";
import { DEFAULT_STUDIO_THEME, type FilmTheme } from "./designTokens";

export type CameraKeyframe = {
  readonly frame: number;
  readonly scale: number;
  readonly x: number;
  readonly y: number;
};

type Props = {
  /** Path inside Remotion public/ directory (e.g. "recordings/demo_01.mp4"). */
  readonly videoSrc: string;
  readonly label: string;
  readonly metaTag?: string;
  /** Rendered viewport inner content dimensions in composition pixels. */
  readonly width: number;
  readonly height: number;
  /** Native pixel dimensions of the underlying recording (works for 16:9, 9:16, 4K, rotated portrait, etc.). */
  readonly sourceWidth: number;
  readonly sourceHeight: number;
  readonly trimBeforeSeconds?: number;
  readonly playbackRate?: number;
  readonly muted?: boolean;
  readonly volume?: number;
  readonly transformOrigin?: string;
  readonly cameraKeyframes?: readonly [CameraKeyframe, CameraKeyframe];
  /** Header framing style: 'terminal' (default solid header), 'minimal' (compact translucent pill), or 'none' (frameless). */
  readonly chrome?: "terminal" | "minimal" | "none";
  readonly theme?: Partial<FilmTheme>;
  /** Overlays fixed in outer viewport space (e.g. synchronized SourceMagnifier cards). */
  readonly viewportOverlay?: React.ReactNode;
  /**
   * Source-locked spatial overlays positioned in native (sourceWidth x sourceHeight) coordinates.
   * NOTE: Spatial locking guarantees exact aspect-crop, scale, pan, and zoom alignment against static
   * frames; if the underlying UI scrolls or animates continuously, slice the shot or animate target boxes.
   */
  readonly children?: React.ReactNode;
};

/**
 * Framed software demo viewport with mathematically locked source-to-viewport projection.
 * Overlays placed as children track objectFit="cover" cropping, pan, and zoom 1:1.
 */
export const ViewportFrame: React.FC<Props> = ({
  videoSrc,
  label,
  metaTag,
  width,
  height,
  sourceWidth,
  sourceHeight,
  trimBeforeSeconds = 0,
  playbackRate = 1,
  muted = true,
  volume = 1,
  transformOrigin = "center center",
  cameraKeyframes,
  chrome = "terminal",
  theme: themeOverrides,
  viewportOverlay,
  children,
}) => {
  if (!(width > 0 && height > 0 && sourceWidth > 0 && sourceHeight > 0)) {
    throw new Error(`ViewportFrame requires positive width/height/sourceWidth/sourceHeight.`);
  }
  if (!(Number.isFinite(playbackRate) && playbackRate > 0)) {
    throw new Error(`ViewportFrame requires positive finite playbackRate, got ${playbackRate}.`);
  }

  const theme = { ...DEFAULT_STUDIO_THEME, ...themeOverrides };
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const enterOpacity = clampInterpolate(frame, [0, Math.round(fps * 0.32)], [0, 1], EDITORIAL_EASE);
  const enterY = clampInterpolate(frame, [0, Math.round(fps * 0.4)], [18, 0], EDITORIAL_EASE);

  let camScale = 1;
  let camX = 0;
  let camY = 0;
  if (cameraKeyframes) {
    const [k0, k1] = cameraKeyframes;
    if (k0.scale <= 0 || k1.scale <= 0) {
      throw new Error(`CameraKeyframe scale must be > 0.`);
    }
    camScale = clampInterpolate(frame, [k0.frame, k1.frame], [k0.scale, k1.scale], SMOOTH_CAMERA_EASE);
    camX = clampInterpolate(frame, [k0.frame, k1.frame], [k0.x, k1.x], SMOOTH_CAMERA_EASE);
    camY = clampInterpolate(frame, [k0.frame, k1.frame], [k0.y, k1.y], SMOOTH_CAMERA_EASE);
  }

  const coverScale = Math.max(width / sourceWidth, height / sourceHeight);
  const coverOffsetX = (width - sourceWidth * coverScale) / 2;
  const coverOffsetY = (height - sourceHeight * coverScale) / 2;

  return (
    <div
      style={{
        width,
        backgroundColor: chrome === "none" ? "transparent" : theme.surfaceBg,
        border: chrome === "none" ? undefined : `${theme.borderWidthPx}px solid ${theme.surfaceBorder}`,
        borderRadius: theme.radiusPx,
        boxShadow: chrome === "none" ? undefined : chrome === "minimal" ? "0 4px 12px rgba(0, 0, 0, 0.14)" : `6px 6px 0px ${theme.shadowColor}`,
        opacity: enterOpacity,
        translate: `0px ${enterY}px`,
        overflow: "hidden",
      }}
    >
      {chrome === "terminal" && (
        <div
          style={{
            height: 38,
            backgroundColor: theme.surfaceBg,
            borderBottom: "1px solid rgba(128,128,128,0.35)",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "0 14px",
            gap: 12,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
            <span style={{ display: "inline-block", width: 9, height: 9, flexShrink: 0, backgroundColor: theme.accentPrimary, borderRadius: theme.radiusPx > 0 ? 2 : 0 }} />
            <span
              style={{
                fontFamily: theme.monoFont,
                fontSize: 13,
                fontWeight: 600,
                letterSpacing: "0.06em",
                color: "#F3F4F6",
                whiteSpace: "nowrap",
                overflow: "hidden",
                textOverflow: "ellipsis",
              }}
            >
              {label}
            </span>
          </div>
          {metaTag && (
            <span
              style={{
                fontFamily: theme.monoFont,
                fontSize: 12,
                color: "#F3F4F6",
                opacity: 0.72,
                whiteSpace: "nowrap",
                flexShrink: 0,
              }}
            >
              {metaTag}
            </span>
          )}
        </div>
      )}

      <div style={{ position: "relative", width, height, overflow: "hidden", backgroundColor: "#0B0D11" }}>
        {chrome === "minimal" && (
          <div
            style={{
              position: "absolute",
              top: 12,
              left: 14,
              zIndex: 10,
              maxWidth: Math.max(80, width - 28),
              display: "inline-flex",
              alignItems: "center",
              gap: 8,
              padding: "5px 11px",
              borderRadius: Math.max(6, theme.radiusPx),
              backgroundColor: "rgba(15, 23, 42, 0.82)",
              border: `1px solid ${theme.accentPrimary}`,
              overflow: "hidden",
              pointerEvents: "none",
            }}
          >
            <span style={{ width: 7, height: 7, flexShrink: 0, borderRadius: 99, backgroundColor: theme.accentPrimary }} />
            <span
              style={{
                fontFamily: theme.monoFont,
                fontSize: 11.5,
                fontWeight: 600,
                letterSpacing: "0.06em",
                color: "#F8FAFC",
                whiteSpace: "nowrap",
                overflow: "hidden",
                textOverflow: "ellipsis",
              }}
            >
              {label}
            </span>
            {metaTag && (
              <span style={{ fontFamily: theme.monoFont, fontSize: 11, color: "rgba(248,250,252,0.72)", whiteSpace: "nowrap", flexShrink: 0 }}>
                · {metaTag}
              </span>
            )}
          </div>
        )}
        <div
          style={{
            position: "relative",
            width: "100%",
            height: "100%",
            scale: `${camScale}`,
            translate: `${camX}px ${camY}px`,
            transformOrigin,
          }}
        >
          <Video
            src={staticFile(videoSrc)}
            trimBefore={Math.round(Math.max(0, trimBeforeSeconds) * fps)}
            playbackRate={playbackRate}
            muted={muted}
            volume={volume}
            objectFit="cover"
            style={{ width: "100%", height: "100%" }}
          />
          {children && (
            <div
              style={{
                position: "absolute",
                left: coverOffsetX,
                top: coverOffsetY,
                width: sourceWidth,
                height: sourceHeight,
                transformOrigin: "top left",
                scale: `${coverScale}`,
                pointerEvents: "none",
              }}
            >
              {children}
            </div>
          )}
        </div>
        {viewportOverlay}
      </div>
    </div>
  );
};
