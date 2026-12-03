import type React from "react";
import { AbsoluteFill, Img, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { steppedFrame } from "./animationPrimitives";

type Props = {
  readonly textureSrc?: string;
  readonly tileSize?: number;
  readonly opacity?: number;
  /** Cadence interval in seconds for subtle film-grain jitter (default 0.1s ~= 3 frames at 30fps). */
  readonly stepSeconds?: number;
};

/**
 * Remotion-lint-safe tiled paper/film grain overlay using <Img> grid instead of CSS background-image.
 * Automatically adapts tile count and jitter rate across arbitrary dimensions and FPS values.
 */
export const PaperGrainOverlay: React.FC<Props> = ({
  textureSrc = "assets/textures/paper-grain-512.png",
  tileSize = 512,
  opacity = 0.05,
  stepSeconds = 0.1,
}) => {
  if (!(tileSize > 0 && opacity >= 0 && opacity <= 1 && stepSeconds > 0)) {
    throw new Error("PaperGrainOverlay requires positive tileSize, stepSeconds, and opacity in [0, 1].");
  }

  const frame = useCurrentFrame();
  const { width, height, fps } = useVideoConfig();

  const cols = Math.ceil(width / tileSize) + 1;
  const rows = Math.ceil(height / tileSize) + 1;
  const step = steppedFrame(frame, fps, stepSeconds);
  const offsetX = -((step * 73) % tileSize);
  const offsetY = -((step * 109) % tileSize);
  const src = staticFile(textureSrc);

  return (
    <AbsoluteFill style={{ pointerEvents: "none", overflow: "hidden", opacity }}>
      <div
        style={{
          position: "absolute",
          left: 0,
          top: 0,
          width: cols * tileSize,
          height: rows * tileSize,
          display: "grid",
          gridTemplateColumns: `repeat(${cols}, ${tileSize}px)`,
          gridTemplateRows: `repeat(${rows}, ${tileSize}px)`,
          translate: `${offsetX}px ${offsetY}px`,
        }}
      >
        {Array.from({ length: cols * rows }).map((_, idx) => (
          <Img key={idx} src={src} style={{ width: tileSize, height: tileSize, display: "block" }} />
        ))}
      </div>
    </AbsoluteFill>
  );
};
