import type React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { clampInterpolate, EDITORIAL_EASE, tightSpring } from "./animationPrimitives";

type Props = {
  readonly children: React.ReactNode;
  readonly delayFrames?: number;
  readonly durationFrames?: number;
  readonly style?: React.CSSProperties;
  readonly mode?: "mask-up" | "slam";
};

/** Kinetic editorial headline entrance supporting baseline mask-up wipe or tight spring punch. */
export const KineticLine: React.FC<Props> = ({
  children,
  delayFrames = 0,
  durationFrames,
  style,
  mode = "mask-up",
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const effectiveDur = Math.max(1, durationFrames ?? Math.round(fps * 0.52));

  if (mode === "slam") {
    const s = tightSpring(frame, fps, delayFrames);
    return (
      <div
        style={{
          display: "inline-block",
          maxWidth: "100%",
          overflowWrap: "break-word",
          scale: `${0.88 + s * 0.12}`,
          translate: `0px ${(1 - s) * 24}px`,
          opacity: frame < delayFrames ? 0 : Math.min(1, s * 1.4),
          ...style,
        }}
      >
        {children}
      </div>
    );
  }

  const progress = clampInterpolate(frame, [delayFrames, delayFrames + effectiveDur], [0, 1], EDITORIAL_EASE);
  return (
    <div style={{ overflow: "hidden", display: "block", maxWidth: "100%" }}>
      <div
        style={{
          maxWidth: "100%",
          overflowWrap: "break-word",
          translate: `0px ${(1 - progress) * 110}%`,
          clipPath: `inset(0% 0% ${(1 - progress) * 100}% 0%)`,
          ...style,
        }}
      >
        {children}
      </div>
    </div>
  );
};
