/**
 * VERNIER — Shared Swiss Watchmaker / Optical Instrument Tokens & Motion Helpers.
 * 100% original visual identity (Obsidian + Architectural Ivory + Burnished Brass + Optical Vermilion).
 */

import { Easing, interpolate, spring } from "remotion";

export const VERNIER_COLORS = {
  obsidian: "#0C1016",
  slateDeep: "#11161F",
  slateCard: "#161D28",
  ivory: "#F3EFE6",
  ivoryCard: "#FAF7F0",
  inkLight: "#F1F5F9",
  inkLightMuted: "#94A3B8",
  inkDark: "#12171F",
  inkDarkMuted: "#525B68",
  brass: "#D99B26",
  brassBright: "#F0B94B",
  vermilion: "#E04F33",
  emerald: "#1F9D6B",
  hairlineDark: "rgba(241, 245, 249, 0.14)",
  hairlineLight: "rgba(18, 23, 31, 0.14)",
} as const;

export const VERNIER_FONTS = {
  display: "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif",
  mono: "Consolas, 'Cascadia Mono', ui-monospace, SFMono-Regular, Menlo, monospace",
} as const;

export const EASE_OUT_EXPO = Easing.bezier(0.16, 1, 0.3, 1);
export const EASE_SHUTTER = Easing.bezier(0.76, 0, 0.24, 1);

export function clamp(
  frame: number,
  input: readonly [number, number],
  output: readonly [number, number],
  easing = EASE_OUT_EXPO,
): number {
  return interpolate(frame, [input[0], input[1]], [output[0], output[1]], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing,
  });
}

export function detentSpring(frame: number, fps: number, delay = 0): number {
  return spring({
    frame: Math.max(0, frame - delay),
    fps,
    config: { damping: 20, stiffness: 260, mass: 0.78 },
  });
}

export const VERNIER_TIMING = {
  fps: 30,
  width: 1920,
  height: 1080,
  totalFrames: 720, // 24.000s exact
  overlapFrames: 15, // 0.500s motivated transitions
  scenes: {
    s1: { from: 0, duration: 195 }, // [0, 195)
    s2: { from: 180, duration: 255 }, // [180, 435)
    s3: { from: 420, duration: 180 }, // [420, 600)
    s4: { from: 585, duration: 135 }, // [585, 720)
  },
} as const;
