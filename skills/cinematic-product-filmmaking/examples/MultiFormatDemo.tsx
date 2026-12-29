import type React from "react";
import { AbsoluteFill, useVideoConfig } from "remotion";
import { ArchitecturalGrid } from "../assets/remotion-primitives/ArchitecturalGrid";
import { KineticLine } from "../assets/remotion-primitives/KineticLine";
import { StagePipeline } from "../assets/remotion-primitives/StagePipeline";
import { LIGHT_EDITORIAL_PRESET, getSafeArea, responsivePx, type FilmTheme } from "../assets/remotion-primitives/designTokens";
import { WordCaptionBar, type CaptionLine } from "../assets/remotion-primitives/WordCaptionBar";

const DEMO_THEME: FilmTheme = {
  ...LIGHT_EDITORIAL_PRESET,
  canvasBg: "#F8FAFC",
  surfaceBg: "#0F172A",
  surfaceBorder: "#1E293B",
  shadowColor: "#0284C7",
  accentPrimary: "#0284C7",
};

const DEMO_CAPTIONS: readonly CaptionLine[] = [
  {
    startFrame: 0,
    endFrame: 89,
    words: [
      { text: "Adaptive", startFrame: 4, endFrame: 22 },
      { text: "telemetry", startFrame: 22, endFrame: 45, emphasis: true },
      { text: "across", startFrame: 45, endFrame: 62 },
      { text: "any", startFrame: 62, endFrame: 72 },
      { text: "canvas.", startFrame: 72, endFrame: 88 },
    ],
  },
];

/** Minimal runnable example adapting automatically across 16:9, 9:16, and 1:1 compositions. */
export const MultiFormatDemo: React.FC = () => {
  const { width, height, fps } = useVideoConfig();
  const safe = getSafeArea(width, height, true);

  return (
    <AbsoluteFill style={{ backgroundColor: DEMO_THEME.canvasBg }}>
      <ArchitecturalGrid lineColor="rgba(15, 23, 42, 0.08)" dotColor="rgba(2, 132, 199, 0.12)" />

      <div
        style={{
          position: "absolute",
          left: safe.marginX,
          top: safe.marginTop,
          width: safe.usableWidth,
          display: "flex",
          flexDirection: "column",
          gap: safe.aspect === "portrait" ? 28 : 22,
        }}
      >
        <KineticLine delayFrames={Math.round(fps * 0.1)}>
          <div
            style={{
              fontFamily: DEMO_THEME.displayFont,
              fontWeight: 800,
              fontSize: responsivePx(56, width, height, 28),
              color: DEMO_THEME.inkPrimary,
              lineHeight: 1.05,
            }}
          >
            GRID TELEMETRY
          </div>
        </KineticLine>

        <StagePipeline
          theme={DEMO_THEME}
          startFrame={Math.round(fps * 0.25)}
          showDataPulse
          activeStageIndex={1}
          stages={[
            { num: "01", title: "Ingest", summary: "Sample edge voltage", tag: "100 Hz telemetry" },
            { num: "02", title: "Balance", summary: "Route surplus load", tag: "local policy" },
            { num: "03", title: "Verify", summary: "Signed state log", tag: "append-only" },
          ]}
        />
      </div>

      <WordCaptionBar
        lines={DEMO_CAPTIONS}
        theme={DEMO_THEME}
        variant={safe.aspect === "landscape" ? "floating" : "bar"}
      />
    </AbsoluteFill>
  );
};
