import type React from "react";
import { AbsoluteFill, Sequence, useCurrentFrame } from "remotion";
import { Scene01Drift } from "./Scene01Drift";
import { Scene02Rational } from "./Scene02Rational";
import { Scene03Selective } from "./Scene03Selective";
import { Scene04Lock } from "./Scene04Lock";
import { EASE_SHUTTER, VERNIER_COLORS, VERNIER_TIMING, clamp } from "./tokens";

export type VernierFilmProps = {
  readonly scene02Variant?: "draft_v1" | "revised_v2";
};

/**
 * VERNIER 24.000 s (720f @ 30fps) Composition with motivated optical-shutter transitions.
 * Outer opaque scenes stay solid (opacity 1) and incoming scenes wipe cleanly via clipPath,
 * guaranteeing zero 1-frame dark or white polarity flashes.
 */
export const VernierFilm: React.FC<VernierFilmProps> = ({ scene02Variant = "draft_v1" }) => {
  const frame = useCurrentFrame();
  const { scenes, overlapFrames } = VERNIER_TIMING;

  // Transition 1->2: horizontal optical shutter wipe over [180, 195)
  const t12 = clamp(frame, [scenes.s2.from, scenes.s2.from + overlapFrames], [0, 1], EASE_SHUTTER);
  // Transition 2->3: vertical precision curtain over [420, 435)
  const t23 = clamp(frame, [scenes.s3.from, scenes.s3.from + overlapFrames], [0, 1], EASE_SHUTTER);
  // Transition 3->4: symmetrical shutter iris wipe over [585, 600)
  const t34 = clamp(frame, [scenes.s4.from, scenes.s4.from + overlapFrames], [0, 1], EASE_SHUTTER);

  return (
    <AbsoluteFill style={{ backgroundColor: VERNIER_COLORS.obsidian }}>
      <Sequence durationInFrames={scenes.s1.duration}>
        <Scene01Drift />
      </Sequence>

      <Sequence from={scenes.s2.from} durationInFrames={scenes.s2.duration}>
        <AbsoluteFill style={{ clipPath: `inset(0% 0% 0% ${((1 - t12) * 100).toFixed(3)}%)` }}>
          <Scene02Rational variant={scene02Variant} />
        </AbsoluteFill>
      </Sequence>

      <Sequence from={scenes.s3.from} durationInFrames={scenes.s3.duration}>
        <AbsoluteFill style={{ clipPath: `inset(${((1 - t23) * 100).toFixed(3)}% 0% 0% 0%)` }}>
          <Scene03Selective />
        </AbsoluteFill>
      </Sequence>

      <Sequence from={scenes.s4.from} durationInFrames={scenes.s4.duration}>
        <AbsoluteFill
          style={{
            clipPath: `inset(0% ${((1 - t34) * 50).toFixed(3)}% 0% ${((1 - t34) * 50).toFixed(3)}%)`,
          }}
        >
          <Scene04Lock />
        </AbsoluteFill>
      </Sequence>
    </AbsoluteFill>
  );
};
