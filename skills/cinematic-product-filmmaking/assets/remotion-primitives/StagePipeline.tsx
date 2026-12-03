import type React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { clampInterpolate, EDITORIAL_EASE, tightSpring } from "./animationPrimitives";
import { DEFAULT_STUDIO_THEME, getSafeArea, responsivePx, type FilmTheme } from "./designTokens";

export type PipelineStage = {
  readonly num: string;
  readonly title: string;
  readonly summary: string;
  readonly tag: string;
  readonly accent?: string;
};

type Props = {
  readonly stages: readonly PipelineStage[];
  readonly width?: number;
  readonly startFrame?: number;
  readonly staggerSeconds?: number;
  readonly direction?: "auto" | "row" | "column";
  readonly theme?: Partial<FilmTheme>;
};

/** Responsive multi-stage technical pipeline adapting cleanly between wide landscape rows and stacked portrait layouts. */
export const StagePipeline: React.FC<Props> = ({
  stages,
  width,
  startFrame = 0,
  staggerSeconds = 0.32,
  direction = "auto",
  theme: themeOverrides,
}) => {
  if (!stages.length) {
    throw new Error("StagePipeline requires at least one stage.");
  }

  const theme = { ...DEFAULT_STUDIO_THEME, ...themeOverrides };
  const frame = useCurrentFrame();
  const { width: compWidth, height: compHeight, fps } = useVideoConfig();
  const safe = getSafeArea(compWidth, compHeight, true);

  const containerWidth = width ?? safe.usableWidth;
  const isStacked = direction === "column" || (direction === "auto" && (safe.aspect === "portrait" || containerWidth < 960));
  const localFrame = Math.max(0, frame - startFrame);
  const staggerFrames = Math.max(1, Math.round(staggerSeconds * fps));

  const titleSize = responsivePx(isStacked ? 26 : 30, compWidth, compHeight, 18);
  const bodySize = responsivePx(17, compWidth, compHeight, 14);

  return (
    <div
      style={{
        display: "flex",
        flexDirection: isStacked ? "column" : "row",
        alignItems: "stretch",
        justifyContent: "space-between",
        width: containerWidth,
        maxWidth: "100%",
        gap: isStacked ? 12 : 10,
      }}
    >
      {stages.map((stage, idx) => {
        const delay = idx * staggerFrames;
        const pop = tightSpring(localFrame, fps, delay);
        const ruleExpand = clampInterpolate(
          localFrame,
          [delay + 2, delay + Math.max(6, Math.round(fps * 0.4))],
          [0, 1],
          EDITORIAL_EASE,
        );
        const accent = stage.accent ?? theme.accentPrimary;

        return (
          <div
            key={stage.num}
            style={{
              flex: 1,
              minWidth: 0,
              display: "flex",
              flexDirection: isStacked ? "column" : "row",
              alignItems: "stretch",
              gap: 10,
            }}
          >
            <div
              style={{
                flex: 1,
                minWidth: 0,
                position: "relative",
                backgroundColor: theme.surfaceBg,
                border: `${theme.borderWidthPx}px solid ${theme.surfaceBorder}`,
                borderRadius: theme.radiusPx,
                boxShadow: `5px 5px 0px ${theme.shadowColor}`,
                padding: isStacked ? "16px 16px" : "20px 16px",
                display: "flex",
                flexDirection: "column",
                justifyContent: "space-between",
                gap: 12,
                scale: `${0.9 + pop * 0.1}`,
                translate: `0px ${(1 - pop) * 24}px`,
                opacity: localFrame < delay ? 0 : Math.min(1, pop * 1.6),
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  position: "absolute",
                  left: 0,
                  right: 0,
                  top: 0,
                  height: 5,
                  backgroundColor: accent,
                  transformOrigin: "left center",
                  scale: `${ruleExpand} 1`,
                }}
              />
              <div style={{ minWidth: 0 }}>
                <div style={{ fontFamily: theme.monoFont, fontSize: 13, fontWeight: 600, color: accent, letterSpacing: "0.08em", marginTop: 4 }}>
                  {stage.num}
                </div>
                <div style={{ fontFamily: theme.displayFont, fontSize: titleSize, lineHeight: 1.08, color: "#F3F4F6", marginTop: 6, overflowWrap: "break-word" }}>
                  {stage.title}
                </div>
                <div style={{ fontFamily: theme.sansFont, fontSize: bodySize, lineHeight: 1.38, color: "#C2C7D0", marginTop: 8, overflowWrap: "break-word" }}>
                  {stage.summary}
                </div>
              </div>
              <div
                style={{
                  fontFamily: theme.monoFont,
                  fontSize: 12,
                  color: accent,
                  borderTop: "1px solid rgba(140,148,162,0.28)",
                  paddingTop: 8,
                  whiteSpace: "nowrap",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                }}
              >
                {stage.tag}
              </div>
            </div>

            {idx < stages.length - 1 && (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  opacity: localFrame < delay + Math.round(fps * 0.2) ? 0 : 0.9,
                  transform: isStacked ? "rotate(90deg)" : undefined,
                }}
              >
                <svg width={18} height={24} viewBox="0 0 18 24">
                  <path d="M 2 4 L 14 12 L 2 20" fill="none" stroke={theme.accentPrimary} strokeWidth={3} strokeLinecap="square" />
                </svg>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
};
