import { Easing, interpolate, spring } from "remotion";

export const EDITORIAL_EASE = Easing.bezier(0.16, 1, 0.3, 1);
export const CURTAIN_EASE = Easing.bezier(0.77, 0, 0.175, 1);
export const SMOOTH_CAMERA_EASE = Easing.bezier(0.33, 1, 0.68, 1);

/** Clamped single-segment interpolation safe across arbitrary FPS ranges. */
export function clampInterpolate(
  frame: number,
  inputRange: readonly [number, number],
  outputRange: readonly [number, number],
  easing: (t: number) => number = EDITORIAL_EASE,
): number {
  if (inputRange[0] === inputRange[1]) {
    return frame >= inputRange[1] ? outputRange[1] : outputRange[0];
  }
  return interpolate(frame, [inputRange[0], inputRange[1]], [outputRange[0], outputRange[1]], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing,
  });
}

/** Seconds-based clampInterpolate so motion timing remains consistent at 24, 25, 30, or 60 FPS. */
export function clampInterpolateSec(
  frame: number,
  fps: number,
  secRange: readonly [number, number],
  outputRange: readonly [number, number],
  easing: (t: number) => number = EDITORIAL_EASE,
): number {
  return clampInterpolate(frame, [secRange[0] * fps, secRange[1] * fps], outputRange, easing);
}

export function tightSpring(frame: number, fps: number, delayFrames = 0): number {
  return spring({
    frame: Math.max(0, frame - delayFrames),
    fps,
    config: { damping: 18, stiffness: 260, mass: 0.72 },
  });
}

/** Frame-rate-normalized stepped cadence (quantizes updates cleanly by target cadence seconds). */
export function steppedFrame(frame: number, fps = 30, stepSeconds = 1 / 15): number {
  const stepFrames = Math.max(1, Math.round(fps * stepSeconds));
  return Math.floor(Math.max(0, frame) / stepFrames) * stepFrames;
}

export function stopMotionSpring(frame: number, fps: number, delayFrames = 0, stepSeconds = 1 / 15): number {
  const quantized = steppedFrame(Math.max(0, frame - delayFrames), fps, stepSeconds);
  return spring({
    frame: quantized,
    fps,
    config: { damping: 15, stiffness: 240, mass: 0.75 },
  });
}

/** High-energy whip curve (fast middle travel, crisp magnetic settle; deterministic pure math). */
export function whipEase(t: number): number {
  const x = Math.max(0, Math.min(1, t));
  return x < 0.5 ? 8 * x * x * x * x : 1 - Math.pow(-2 * x + 2, 4) / 2;
}

/**
 * Physical anticipation-and-release progress curve: brief counter-pull before launch,
 * brisk acceleration, optional controlled overshoot, then clean lock to 1.0.
 */
export function anticipationSnap(
  t: number,
  anticipationRatio = 0.16,
  pullback = 0.08,
  overshoot = 0.04,
): number {
  const x = Math.max(0, Math.min(1, t));
  const a = Math.max(0.05, Math.min(0.35, anticipationRatio));
  if (x <= a) {
    return -pullback * Math.sin((x / a) * Math.PI);
  }
  const u = (x - a) / (1 - a);
  const eased = 1 - Math.pow(1 - u, 3);
  const ring = Math.sin(u * Math.PI) * Math.exp(-3.5 * u) * overshoot;
  return eased + ring;
}

/**
 * Deterministic musical beat-locked decay impulse in [0, 1] for rhythmic accents
 * without relying on runtime WebAudio analyzers.
 */
export function beatPulse(frame: number, fps: number, bpm: number, decaySeconds = 0.18, offsetSeconds = 0): number {
  if (bpm <= 0 || fps <= 0) return 0;
  const beatDur = 60 / bpm;
  const t = frame / fps - offsetSeconds;
  if (t < 0) return 0;
  const phase = t % beatDur;
  return Math.exp(-phase / Math.max(0.02, decaySeconds));
}
