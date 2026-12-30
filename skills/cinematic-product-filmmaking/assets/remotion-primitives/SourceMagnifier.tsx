import { Video } from "@remotion/media";
import type React from "react";
import { staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { clampInterpolate, EDITORIAL_EASE, tightSpring } from "./animationPrimitives";
import { DEFAULT_STUDIO_THEME, type FilmTheme } from "./designTokens";

type Props = {
  readonly videoSrc: string;
  /** Position in outer ViewportFrame pixels (will be safely clamped inside viewport if viewport bounds supplied). */
  readonly left: number;
  readonly top: number;
  readonly width: number;
  readonly height: number;
  readonly sourceWidth: number;
  readonly sourceHeight: number;
  /** Desired native recording zoom scale inside loupe (e.g. 0.8 shows width/0.8 source px across loupe width). */
  readonly nativeScale?: number;
  /** Target center X/Y in native source coordinates. */
  readonly focusX: number;
  readonly focusY: number;
  /** Must match ViewportFrame.trimBeforeSeconds and ViewportFrame.playbackRate to stay synchronized frame-for-frame. */
  readonly trimBeforeSeconds?: number;
  readonly playbackRate?: number;
  /** Frame offset if mounted earlier/later than parent ViewportFrame's frame 0 (advances source sync accurately). */
  readonly parentTimelineOffsetFrames?: number;
  readonly viewportBounds?: { readonly width: number; readonly height: number };
  readonly tag?: string;
  readonly zoomBadge?: string;
  readonly startFrame?: number;
  readonly durationInFrames?: number;
  readonly theme?: Partial<FilmTheme>;
};

/**
 * Exact resolution-independent inset magnification loupe synced to ViewportFrame timing and native source pixels.
 * Note: Focuses a fixed source coordinate (focusX, focusY); do not place over un-sliced scrolling footage.
 */
export const SourceMagnifier: React.FC<Props> = ({
  videoSrc,
  left,
  top,
  width,
  height,
  sourceWidth,
  sourceHeight,
  nativeScale = 0.8,
  focusX,
  focusY,
  trimBeforeSeconds = 0,
  playbackRate = 1,
  parentTimelineOffsetFrames = 0,
  viewportBounds,
  tag = "DETAIL",
  zoomBadge,
  startFrame = 0,
  durationInFrames = 64,
  theme: themeOverrides,
}) => {
  if (!(width > 0 && height > 0 && sourceWidth > 0 && sourceHeight > 0 && nativeScale > 0 && durationInFrames > 0)) {
    throw new Error("SourceMagnifier requires positive dimensions, nativeScale, and durationInFrames.");
  }
  if (!(Number.isFinite(playbackRate) && playbackRate > 0)) {
    throw new Error(`SourceMagnifier requires positive playbackRate, got ${playbackRate}`);
  }

  const theme = { ...DEFAULT_STUDIO_THEME, ...themeOverrides };
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  if (frame < startFrame || frame >= startFrame + durationInFrames) return null;

  const localFrame = frame - startFrame;
  const pop = tightSpring(localFrame, fps, 0);
  const fadeOutFrames = Math.max(4, Math.min(8, Math.floor(durationInFrames * 0.25)));
  const exitOpacity = clampInterpolate(
    localFrame,
    [durationInFrames - fadeOutFrames, durationInFrames],
    [1, 0],
    EDITORIAL_EASE,
  );

  // Clamp outer box cleanly within parent viewport when bounds are provided
  const headerHeight = 30;
  const maxL = viewportBounds ? Math.max(8, viewportBounds.width - width - 10) : left;
  const maxT = viewportBounds ? Math.max(8, viewportBounds.height - (height + headerHeight) - 10) : top;
  const safeLeft = viewportBounds ? Math.max(8, Math.min(maxL, left)) : left;
  const safeTop = viewportBounds ? Math.max(8, Math.min(maxT, top)) : top;

  // Clamp inner source pan so edge targets never reveal empty blank margin outside the recording
  const rawVideoLeft = width / 2 - focusX * nativeScale;
  const rawVideoTop = height / 2 - focusY * nativeScale;
  const minPanX = Math.min(0, width - sourceWidth * nativeScale);
  const minPanY = Math.min(0, height - sourceHeight * nativeScale);
  const videoLeft = Math.max(minPanX, Math.min(0, rawVideoLeft));
  const videoTop = Math.max(minPanY, Math.min(0, rawVideoTop));

  // Synchronize source media position with ViewportFrame across trimBefore, playbackRate, and parent <Sequence> offset.
  // NOTE: <Video> reads the enclosing <Sequence> frame clock directly, so do NOT add startFrame here (doing so
  // double-counts startFrame when mounted directly inside ViewportFrame.viewportOverlay).
  const baseTrimFrames = Math.round(Math.max(0, trimBeforeSeconds) * fps);
  const effectiveTrimFrames = baseTrimFrames + Math.round(parentTimelineOffsetFrames * playbackRate);

  return (
    <div
      style={{
        position: "absolute",
        left: safeLeft,
        top: safeTop,
        width,
        backgroundColor: theme.surfaceBg,
        border: `${theme.borderWidthPx}px solid ${theme.surfaceBorder}`,
        borderRadius: theme.radiusPx,
        boxShadow: `6px 6px 0px ${theme.shadowColor}`,
        scale: `${0.9 + pop * 0.1}`,
        opacity: Math.min(1, pop * 1.6) * exitOpacity,
        overflow: "hidden",
      }}
    >
      <div
        style={{
          height: headerHeight,
          padding: "0 10px",
          backgroundColor: theme.accentPrimary,
          color: "#FFFFFF",
          borderBottom: `1px solid ${theme.surfaceBorder}`,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 8,
          fontFamily: theme.monoFont,
          fontSize: 12,
          fontWeight: 600,
          letterSpacing: "0.06em",
        }}
      >
        <span style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{tag}</span>
        {zoomBadge && <span style={{ whiteSpace: "nowrap", flexShrink: 0 }}>{zoomBadge}</span>}
      </div>

      <div style={{ position: "relative", width, height, overflow: "hidden", backgroundColor: "#0B0D11" }}>
        <div
          style={{
            position: "absolute",
            left: videoLeft,
            top: videoTop,
            width: sourceWidth,
            height: sourceHeight,
            transformOrigin: "top left",
            scale: `${nativeScale}`,
          }}
        >
          <Video
            src={staticFile(videoSrc)}
            trimBefore={effectiveTrimFrames}
            playbackRate={playbackRate}
            muted
            objectFit="fill"
            style={{ width: "100%", height: "100%" }}
          />
        </div>
      </div>
    </div>
  );
};
