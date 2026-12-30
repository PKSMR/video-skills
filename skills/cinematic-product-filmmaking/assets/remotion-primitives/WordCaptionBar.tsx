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
  /** Visual layout: full-width accessible bottom bar ('bar', default) or centered floating cinema pill ('floating'). */
  readonly variant?: "bar" | "floating";
  /** Optional global frame cutoff after which captions hide automatically (e.g., to clear closing attribution credits). */
  readonly hideAfterFrame?: number;
  readonly theme?: Partial<FilmTheme>;
};

/**
 * Accessible, responsive bottom caption bar or floating cinema pill supporting landscape, portrait,
 * and square aspect ratios, Unicode/bidirectional text (`dir="auto"`), word-level emphasis, and clean wrapping.
 */
export const WordCaptionBar: React.FC<Props> = ({
  lines,
  minHeight,
  fontSize,
  dir = "auto",
  variant = "bar",
  hideAfterFrame,
  theme: themeOverrides,
}) => {
  const theme = { ...DEFAULT_STUDIO_THEME, ...themeOverrides };
  const captionInk = theme.captionInk ?? "#F3F4F6";
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const safe = getSafeArea(width, height, true);

  if (typeof hideAfterFrame === "number" && Number.isFinite(hideAfterFrame) && frame >= hideAfterFrame) {
    return null;
  }

  // Canonical half-open interval [startFrame, endFrame) prevents 1-frame boundary collisions on contiguous lines.
  const activeLine = lines.find((l) =>
    l.endFrame > l.startFrame ? frame >= l.startFrame && frame < l.endFrame : frame === l.startFrame,
  );
  if (!activeLine || activeLine.words.length === 0) return null;

  const computedFontSize = fontSize ?? responsivePx(safe.aspect === "portrait" ? 34 : 28, width, height, 18);
  const barMinHeight = minHeight ?? safe.captionBarHeight;
  const isFloating = variant === "floating";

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
        bottom: isFloating ? Math.max(28, Math.round(height * 0.042)) : 0,
        minHeight: isFloating ? undefined : barMinHeight,
        backgroundColor: isFloating ? "transparent" : theme.captionBg,
        borderTop: isFloating ? undefined : `2px solid ${theme.surfaceBorder}`,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: isFloating ? `0 ${safe.marginX}px` : `10px ${safe.marginX}px`,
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
          maxWidth: isFloating ? Math.min(safe.usableWidth, Math.round(width * 0.72)) : safe.usableWidth,
          fontFamily: theme.sansFont,
          fontSize: computedFontSize,
          lineHeight: 1.28,
          textAlign: "center",
          unicodeBidi: "plaintext",
          ...(isFloating
            ? {
                backgroundColor: theme.captionBg,
                border: `1px solid ${theme.surfaceBorder}`,
                borderRadius: Math.max(8, theme.radiusPx),
                padding: "9px 22px",
                boxShadow: "0 4px 12px rgba(0, 0, 0, 0.24)",
              }
            : {}),
        }}
      >
        {activeLine.words.map((w, idx) => {
          const spoken = frame >= w.startFrame;
          const color = spoken ? (w.emphasis ? theme.accentPrimary : captionInk) : theme.captionUpcoming;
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
