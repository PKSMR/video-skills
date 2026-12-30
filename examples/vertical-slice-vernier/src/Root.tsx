import type React from "react";
import { Composition } from "remotion";
import { VernierFilm, type VernierFilmProps } from "./VernierFilm";
import { VERNIER_TIMING } from "./tokens";

export const VernierRoot: React.FC = () => (
  <Composition
    id="VernierFilm"
    component={VernierFilm}
    durationInFrames={VERNIER_TIMING.totalFrames}
    fps={VERNIER_TIMING.fps}
    width={VERNIER_TIMING.width}
    height={VERNIER_TIMING.height}
    defaultProps={{ scene02Variant: "draft_v1" } satisfies VernierFilmProps}
  />
);
