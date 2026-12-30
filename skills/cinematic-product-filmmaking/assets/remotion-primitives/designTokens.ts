/**
 * Shared neutral studio design tokens, safe-area calculators, and responsive sizing helpers.
 * Swap or spread any theme preset (or supply your own brand colors/fonts) without changing component code.
 */

export type FilmTheme = {
  readonly canvasBg: string;
  readonly surfaceBg: string;
  readonly surfaceBorder: string;
  readonly shadowColor: string;
  readonly inkPrimary: string;
  readonly inkSecondary: string;
  /** Optional text color used inside dark/colored card surfaces (defaults to #F3F4F6). */
  readonly surfaceInk?: string;
  /** Optional secondary text color used inside card surfaces (defaults to #C2C7D0). */
  readonly surfaceInkMuted?: string;
  /** Optional spoken caption text color (defaults to #F3F4F6). */
  readonly captionInk?: string;
  readonly accentPrimary: string;
  readonly accentSecondary: string;
  readonly captionBg: string;
  readonly captionUpcoming: string;
  readonly displayFont: string;
  readonly sansFont: string;
  readonly monoFont: string;
  readonly radiusPx: number;
  readonly borderWidthPx: number;
};

/** Neutral high-contrast studio default suitable for arbitrary B2B/SaaS/developer tooling. */
export const DEFAULT_STUDIO_THEME: FilmTheme = {
  canvasBg: "#F7F7F5",
  surfaceBg: "#111317",
  surfaceBorder: "#2D333E",
  shadowColor: "#111317",
  inkPrimary: "#111317",
  inkSecondary: "#5A6270",
  accentPrimary: "#2563EB",
  accentSecondary: "#0EA5E9",
  captionBg: "rgba(17, 19, 23, 0.94)",
  captionUpcoming: "#8E96A4",
  displayFont: "system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
  sansFont: "system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
  monoFont: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
  radiusPx: 4,
  borderWidthPx: 2,
};

/** Optional warm editorial tactile preset (formerly inspired by tactile print/sketch craft). */
export const WARM_EDITORIAL_PRESET: FilmTheme = {
  canvasBg: "#E8E2D3",
  surfaceBg: "#151515",
  surfaceBorder: "#151515",
  shadowColor: "#FF6328",
  inkPrimary: "#151515",
  inkSecondary: "#524E46",
  accentPrimary: "#FF6328",
  accentSecondary: "#1D4ED8",
  captionBg: "rgba(21, 21, 21, 0.94)",
  captionUpcoming: "#7D786E",
  displayFont: "system-ui, sans-serif",
  sansFont: "system-ui, sans-serif",
  monoFont: "ui-monospace, monospace",
  radiusPx: 0,
  borderWidthPx: 4,
};

/** Optional light-canvas editorial preset for crisp light-mode software and technical documentary films. */
export const LIGHT_EDITORIAL_PRESET: FilmTheme = {
  canvasBg: "#F8F8F6",
  surfaceBg: "#14191F",
  surfaceBorder: "#CBD5E1",
  shadowColor: "rgba(20, 25, 31, 0.16)",
  inkPrimary: "#14191F",
  inkSecondary: "#475569",
  accentPrimary: "#0F766E",
  accentSecondary: "#0284C7",
  captionBg: "rgba(20, 25, 31, 0.84)",
  captionUpcoming: "#94A3B8",
  displayFont: "system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
  sansFont: "system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
  monoFont: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
  radiusPx: 10,
  borderWidthPx: 1,
};

export type AspectCategory = "landscape" | "portrait" | "square";

export type SafeAreaBox = {
  readonly aspect: AspectCategory;
  readonly marginX: number;
  readonly marginTop: number;
  readonly marginBottom: number;
  readonly captionBarHeight: number;
  readonly usableWidth: number;
  readonly usableHeight: number;
};

/** Compute resolution-independent safe areas for landscape (16:9), portrait (9:16), and square (1:1). */
export function getSafeArea(width: number, height: number, reserveCaptions = true): SafeAreaBox {
  if (!(Number.isFinite(width) && width > 0 && Number.isFinite(height) && height > 0)) {
    throw new Error(`Invalid composition dimensions: width=${width}, height=${height}`);
  }
  const ratio = width / height;
  const aspect: AspectCategory = ratio > 1.15 ? "landscape" : ratio < 0.85 ? "portrait" : "square";

  const marginX = Math.round(width * (aspect === "portrait" ? 0.055 : 0.042));
  const marginTop = Math.round(height * (aspect === "portrait" ? 0.07 : 0.055));
  const captionBarHeight = reserveCaptions
    ? Math.max(52, Math.round(height * (aspect === "portrait" ? 0.068 : 0.072)))
    : 0;
  const marginBottom = Math.max(Math.round(height * 0.04), captionBarHeight + Math.round(height * 0.02));

  return {
    aspect,
    marginX,
    marginTop,
    marginBottom,
    captionBarHeight,
    usableWidth: Math.max(1, width - marginX * 2),
    usableHeight: Math.max(1, height - marginTop - marginBottom),
  };
}

/** Frame-rate-independent second-to-frame converter (rounded cleanly, guaranteed >= 0). */
export function secToFrames(seconds: number, fps: number): number {
  if (!(Number.isFinite(seconds) && Number.isFinite(fps) && fps > 0)) {
    throw new Error(`Invalid secToFrames arguments: seconds=${seconds}, fps=${fps}`);
  }
  return Math.max(0, Math.round(seconds * fps));
}

/** Scale baseline typography cleanly across 720p, 1080p, 4K, 1080x1920, and 1080x1080 canvases. */
export function responsivePx(baseAt1080MinDim: number, width: number, height: number, minPx = 12): number {
  const minDim = Math.min(width, height);
  return Math.max(minPx, Math.round((baseAt1080MinDim * minDim) / 1080));
}
