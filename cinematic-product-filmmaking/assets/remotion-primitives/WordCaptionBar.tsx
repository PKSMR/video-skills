import type React from "react";
import { useCurrentFrame, useVideoConfig } from "remotion";
import { DEFAULT_STUDIO_THEME, getSafeArea, responsivePx, type FilmTheme } from "./designTokens";

export type TimedWord = {
  readonly text: string;
  readonly startFrame: number;
  readonly endFrame: number;
  readonly emphasis?: boolean;
};

export type CaptionLine = {
  readonly startFrame: number;
  readonly endFrame: number;
  readonly words: readonly TimedWord[];
};

type Props = {
  readonly lines: readonly CaptionLine[];
  readonly minHeight?: number;
  readonly fontSize?: number;
  readonly dir?: "auto" | "ltr" | "rtl";
  readonly theme?: Partial<FilmTheme>;
};

/**
 * Accessible, responsive bottom caption bar supporting landscape, portrait, and square aspect ratios,
 * Unicode/bidirectional text (`dir="auto"`), word-level emphasis, and clean line wrapping.
 */
export const WordCaptionBar: React.FC<Props> = ({
  lines,
  minHeight,
  fontSize,
  dir = "auto",
  theme: themeOverrides,
}) => {
  const theme = { ...DEFAULT_STUDIO_THEME, ...themeOverrides };
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const safe = getSafeArea(width, height, true);

  const activeLine = lines.find((l) => frame >= l.startFrame && frame <= l.endFrame);
  if (!activeLine) return null;

  const computedFontSize = fontSize ?? responsivePx(safe.aspect === "portrait" ? 34 : 28, width, height, 18);
  const barMinHeight = minHeight ?? safe.captionBarHeight;

  return (
    <div
      role="region"
      aria-label="Captions"
      aria-live="polite"
      dir={dir}
      style={{
        position: "absolute",
        left: 0,
        right: 0,
        bottom: 0,
        minHeight: barMinHeight,
        backgroundColor: theme.captionBg,
        borderTop: `2px solid ${theme.surfaceBorder}`,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: `10px ${safe.marginX}px`,
        boxSizing: "border-box",
        pointerEvents: "none",
      }}
    >
      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          justifyContent: "center",
          columnGap: "0.34em",
          rowGap: "0.18em",
          maxWidth: safe.usableWidth,
          fontFamily: theme.sansFont,
          fontSize: computedFontSize,
          lineHeight: 1.28,
          textAlign: "center",
          unicodeBidi: "plaintext",
        }}
      >
        {activeLine.words.map((w, idx) => {
          const spoken = frame >= w.startFrame;
          const color = spoken ? (w.emphasis ? theme.accentPrimary : "#F3F4F6") : theme.captionUpcoming;
          return (
            <span
              key={`${activeLine.startFrame}-${idx}`}
              style={{
                color,
                fontWeight: w.emphasis ? 700 : spoken ? 600 : 500,
              }}
            >
              {w.text}
            </span>
          );
        })}
      </div>
    </div>
  );
};
