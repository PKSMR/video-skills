"""Remotion TypeScript verification and multi-aspect smoke + frame-sync verification runner.

Usage:
  $env:REMOTION_WORKSPACE="<path-to-remotion-project>"
  $env:REMOTION_SMOKE="1"
  python tests/run_remotion_qa.py
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_ROOT / "scripts"


def resolve_workspace() -> Path | None:
    ws = os.environ.get("REMOTION_WORKSPACE")
    if ws and (Path(ws) / "node_modules" / "remotion").exists():
        return Path(ws)
    if (Path.cwd() / "node_modules" / "remotion").exists():
        return Path.cwd()
    return None


def solid_png(w: int, h: int, rgb: tuple[int, int, int]) -> bytes:
    row = b"\x00" + (bytes(rgb) * w)
    raw = row * h
    def ck(tag: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + tag + d + struct.pack(">I", zlib.crc32(tag + d) & 0xFFFFFFFF)
    return (
        b"\x89PNG\r\n\x1a\n"
        + ck(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + ck(b"IDAT", zlib.compress(raw, 1))
        + ck(b"IEND", b"")
    )


def sample_png_rgb(path: Path, x: int, y: int) -> tuple[int, int, int] | None:
    try:
        from PIL import Image
        with Image.open(path) as im:
            px = im.convert("RGB").getpixel((x, y))
            return int(px[0]), int(px[1]), int(px[2])
    except ImportError:
        return None


def main() -> int:
    ws = resolve_workspace()
    if not ws:
        print("REMOTION_WORKSPACE with installed Remotion packages not found; skipping TS/render checks.", file=sys.stderr)
        return 1

    nm = (ws / "node_modules").as_posix()
    tsc = ws / "node_modules" / ".bin" / ("tsc.cmd" if os.name == "nt" else "tsc")

    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        tsconfig = t / "tsconfig.json"
        tsconfig.write_text(
            json.dumps({
                "compilerOptions": {
                    "target": "ES2022",
                    "module": "ESNext",
                    "moduleResolution": "bundler",
                    "jsx": "react-jsx",
                    "strict": True,
                    "noEmit": True,
                    "skipLibCheck": True,
                    "typeRoots": [f"{nm}/@types"],
                    "paths": {
                        "react": [f"{nm}/@types/react"],
                        "react/jsx-runtime": [f"{nm}/@types/react/jsx-runtime"],
                        "remotion": [f"{nm}/remotion"],
                        "@remotion/media": [f"{nm}/@remotion/media"],
                    },
                },
                "include": [
                    f"{SKILL_ROOT.as_posix()}/assets/remotion-primitives/**/*.ts",
                    f"{SKILL_ROOT.as_posix()}/assets/remotion-primitives/**/*.tsx",
                    f"{SKILL_ROOT.as_posix()}/examples/**/*.tsx",
                ],
            }, indent=2),
            encoding="utf-8",
        )
        print("[1/3] Type-checking all Remotion primitives & examples...")
        r_tsc = subprocess.run([str(tsc), "-p", str(tsconfig)], capture_output=True, text=True)
        if r_tsc.returncode != 0:
            print(r_tsc.stdout, r_tsc.stderr, file=sys.stderr)
            return r_tsc.returncode
        print("TypeScript check passed (0 errors).")

        if os.environ.get("REMOTION_SMOKE") != "1":
            print("Pass REMOTION_SMOKE=1 to also execute multi-aspect Remotion smoke renders.")
            return 0

        ff_dir = next(ws.glob("node_modules/@remotion/compositor-*"))
        ffmpeg_exe = ff_dir / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        pub_dir = t / "public"
        pub_dir.mkdir(parents=True, exist_ok=True)

        # Build a FRAME-VARYING 1440x900 30fps clip (unique distinct RGB color per frame index f=0..29)
        frame_colors = [
            (min(250, (f * 37 + 30) % 240), min(250, (f * 67 + 50) % 240), min(250, (240 - f * 7) % 240))
            for f in range(30)
        ]
        synth_clip = pub_dir / "demo_clip.mp4"
        pipe_bytes = b"".join(solid_png(1440, 900, c) for c in frame_colors)
        subprocess.run([
            str(ffmpeg_exe), "-y", "-v", "error", "-f", "image2pipe", "-c:v", "png",
            "-framerate", "30", "-i", "pipe:0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(synth_clip),
        ], input=pipe_bytes, check=True)

        print("[2/3] Running multi-aspect Remotion smoke renders (16:9 @ 24fps, 9:16 @ 30fps, 1:1 @ 60fps)...")
        prim_dir = (SKILL_ROOT / "assets" / "remotion-primitives").as_posix()
        ex_dir = (SKILL_ROOT / "examples").as_posix()
        smoke_root = t / "Root.tsx"
        smoke_index = t / "index.ts"
        smoke_root.write_text(
            f"""import React from "react";
import {{ Composition, Sequence }} from "remotion";
import {{ MultiFormatDemo }} from "{ex_dir}/MultiFormatDemo";
import {{ ArchitecturalGrid }} from "{prim_dir}/ArchitecturalGrid";
import {{ ViewportFrame }} from "{prim_dir}/ViewportFrame";
import {{ TrackedAnnotation }} from "{prim_dir}/TrackedAnnotation";
import {{ SourceMagnifier }} from "{prim_dir}/SourceMagnifier";
import {{ WordCaptionBar }} from "{prim_dir}/WordCaptionBar";

const PortraitVideoDemo: React.FC = () => (
  <div style={{{{ width: "100%", height: "100%", backgroundColor: "#0F172A", position: "relative" }}}}>
    <ArchitecturalGrid />
    <div style={{{{ position: "absolute", left: 60, top: 320 }}}}>
      <ViewportFrame
        videoSrc="demo_clip.mp4"
        label="PORTRAIT SYNC CHECK"
        width={{960}}
        height={{720}}
        sourceWidth={{1440}}
        sourceHeight={{900}}
        trimBeforeSeconds={{0.1}}
        playbackRate={{1.5}}
        enterFrames={{0}}
        cameraKeyframes={{[
          {{ frame: 0, scale: 1, x: 0, y: 0 }},
          {{ frame: 4, scale: 1.02, x: 0, y: 0 }},
          {{ frame: 7, scale: 1, x: 0, y: 0 }},
        ]}}
        viewportOverlay={{
          <SourceMagnifier
            videoSrc="demo_clip.mp4"
            left={{540}}
            top={{380}}
            width={{360}}
            height={{240}}
            sourceWidth={{1440}}
            sourceHeight={{900}}
            focusX={{720}}
            focusY={{450}}
            trimBeforeSeconds={{0.1}}
            playbackRate={{1.5}}
            viewportBounds={{{{ width: 960, height: 720 }}}}
            durationInFrames={{8}}
          />
        }}
      >
        <TrackedAnnotation
          x={{220}}
          y={{240}}
          width={{240}}
          height={{100}}
          sourceBounds={{{{ width: 1440, height: 900 }}}}
          label="TARGET"
          durationInFrames={{8}}
        />
      </ViewportFrame>
    </div>
    <WordCaptionBar
      dir="auto"
      lines={{[
        {{ startFrame: 0, endFrame: 4, words: [{{ text: "مرحبا", startFrame: 0, endFrame: 4 }}] }},
        {{ startFrame: 4, endFrame: 8, words: [{{ text: "Telemetry", startFrame: 4, endFrame: 8, emphasis: true }}] }},
      ]}}
    />
  </div>
);

const PortraitVideoDelayedDemo: React.FC = () => (
  <div style={{{{ width: "100%", height: "100%", backgroundColor: "#0F172A", position: "relative" }}}}>
    <div style={{{{ position: "absolute", left: 60, top: 320 }}}}>
      <ViewportFrame
        videoSrc="demo_clip.mp4"
        label="DELAYED STARTFRAME SYNC CHECK"
        width={{960}}
        height={{720}}
        sourceWidth={{1440}}
        sourceHeight={{900}}
        trimBeforeSeconds={{0.1}}
        playbackRate={{1.5}}
        enterFrames={{0}}
        cameraKeyframes={{[
          {{ frame: 0, scale: 1, x: 0, y: 0 }},
          {{ frame: 4, scale: 1.02, x: 0, y: 0 }},
          {{ frame: 7, scale: 1, x: 0, y: 0 }},
        ]}}
        viewportOverlay={{
          <>
            <SourceMagnifier
              videoSrc="demo_clip.mp4"
              left={{540}}
              top={{80}}
              width={{360}}
              height={{240}}
              sourceWidth={{1440}}
              sourceHeight={{900}}
              focusX={{720}}
              focusY={{450}}
              trimBeforeSeconds={{0.1}}
              playbackRate={{1.5}}
              startFrame={{4}}
              durationInFrames={{8}}
            />
            <Sequence from={{4}} durationInFrames={{8}}>
              <SourceMagnifier
                videoSrc="demo_clip.mp4"
                left={{540}}
                top={{400}}
                width={{360}}
                height={{240}}
                sourceWidth={{1440}}
                sourceHeight={{900}}
                focusX={{720}}
                focusY={{450}}
                trimBeforeSeconds={{0.1}}
                playbackRate={{1.5}}
                startFrame={{0}}
                parentTimelineOffsetFrames={{4}}
                durationInFrames={{8}}
              />
            </Sequence>
          </>
        }}
      />
    </div>
  </div>
);

export const SmokeRoot: React.FC = () => (
  <>
    <Composition id="SmokeLandscape" component={{MultiFormatDemo}} durationInFrames={{6}} fps={{24}} width={{1280}} height={{720}} />
    <Composition id="SmokePortrait" component={{PortraitVideoDemo}} durationInFrames={{8}} fps={{30}} width={{1080}} height={{1920}} />
    <Composition id="SmokePortraitDelayed" component={{PortraitVideoDelayedDemo}} durationInFrames={{12}} fps={{30}} width={{1080}} height={{1920}} />
    <Composition id="SmokeSquare" component={{MultiFormatDemo}} durationInFrames={{6}} fps={{60}} width={{1080}} height={{1080}} />
  </>
);
""",
            encoding="utf-8",
        )
        smoke_cfg = t / "remotion.config.ts"
        smoke_cfg.write_text(
            f"""import {{ Config }} from "@remotion/cli/config";
Config.setCachingEnabled(false);
Config.overrideWebpackConfig((cfg) => ({{
  ...cfg,
  resolve: {{
    ...cfg.resolve,
    modules: ["{nm}", "node_modules"],
  }},
}}));
""",
            encoding="utf-8",
        )
        smoke_index.write_text('import { registerRoot } from "remotion";\nimport { SmokeRoot } from "./Root";\nregisterRoot(SmokeRoot);\n', encoding="utf-8")

        remotion_cli = ws / "node_modules" / "@remotion" / "cli" / "remotion-cli.js"
        bundle_dir = t / "bundle"
        subprocess.run([
            "node", str(remotion_cli), "bundle", str(smoke_index),
            f"--config={smoke_cfg}", f"--public-dir={pub_dir}", f"--out-dir={bundle_dir}",
        ], cwd=str(ws), check=True)

        for comp_id, w, h, fps, n_f in [
            ("SmokeLandscape", 1280, 720, 24, 6),
            ("SmokePortrait", 1080, 1920, 30, 8),
            ("SmokeSquare", 1080, 1080, 60, 6),
        ]:
            out_mp4 = t / f"{comp_id}.mp4"
            subprocess.run([
                "node", str(remotion_cli), "render", str(bundle_dir), comp_id, str(out_mp4),
                "--codec=h264", "--concurrency=2", "--muted", f"--config={smoke_cfg}",
            ], cwd=str(ws), check=True)
            subprocess.run([
                sys.executable, str(SCRIPTS / "verify_render.py"), str(out_mp4),
                "--ffmpeg-dir", str(ff_dir),
                "--expected-width", str(w), "--expected-height", str(h),
                "--expected-fps", str(fps), "--expected-frames", str(n_f),
                "--allow-no-audio",
            ], check=True)
            print(f"Verified smoke render: {comp_id} ({w}x{h} @ {fps}fps)")

        print("[3/3] Verifying frame-varying SourceMagnifier synchronization at frames 2 and 6...")
        # In SmokePortrait: sample after ViewportFrame entrance (> frame 1) so active video pixels render cleanly.
        # Un-occluded ViewportFrame interior sample: (x=220, y=520); Magnifier interior center sample: (x=780, y=850)
        rgb_pairs: list[tuple[int, tuple[int, int, int], tuple[int, int, int]]] = []
        for f_idx in (2, 6):
            still_png = t / f"still_{f_idx}.png"
            subprocess.run([
                "node", str(remotion_cli), "still", str(bundle_dir), "SmokePortrait", str(still_png),
                f"--frame={f_idx}", f"--config={smoke_cfg}", "--quiet",
            ], cwd=str(ws), check=True)
            vp_rgb = sample_png_rgb(still_png, 220, 520)
            mag_rgb = sample_png_rgb(still_png, 780, 850)
            if vp_rgb is not None and mag_rgb is not None:
                # YUV420p + composite blending near early frames allows minor rounding (<= 16 per channel)
                max_delta = max(abs(a - b) for a, b in zip(vp_rgb, mag_rgb))
                print(f"Frame {f_idx} sync check: Viewport={vp_rgb}, Magnifier={mag_rgb}, max_delta={max_delta}")
                assert max_delta <= 16, f"Magnifier out of sync with ViewportFrame at frame {f_idx}!"
                rgb_pairs.append((f_idx, vp_rgb, mag_rgb))
        if len(rgb_pairs) == 2:
            # Verify frames 2 and 6 render distinctly different source colors (proves real temporal playback progression)
            frame_diff = max(abs(a - b) for a, b in zip(rgb_pairs[0][1], rgb_pairs[1][1]))
            print(f"Temporal variation across frames 2 -> 6: delta={frame_diff}")
            assert frame_diff >= 30, "Synthetic frame-varying footage did not advance visually between frames 2 and 6!"

        print("[3b/3] Verifying F-001 delayed SourceMagnifier sync (startFrame=4 direct & <Sequence from=4> mount)...")
        delayed_pairs: list[tuple[int, tuple[int, int, int]]] = []
        for f_idx in (5, 8):
            still_png = t / f"still_delayed_{f_idx}.png"
            subprocess.run([
                "node", str(remotion_cli), "still", str(bundle_dir), "SmokePortraitDelayed", str(still_png),
                f"--frame={f_idx}", f"--config={smoke_cfg}", "--quiet",
            ], cwd=str(ws), check=True)
            # ViewportFrame interior un-occluded left side: (220, 520)
            # Direct startFrame=4 magnifier interior: left=60+540=600, top=320+38+80+30=468 -> center (780, 588)
            # Sequence from=4 parentTimelineOffsetFrames=4 magnifier interior: top=320+38+400+30=788 -> center (780, 908)
            vp_rgb = sample_png_rgb(still_png, 220, 520)
            mag_direct_rgb = sample_png_rgb(still_png, 780, 588)
            mag_seq_rgb = sample_png_rgb(still_png, 780, 908)
            if vp_rgb is not None and mag_direct_rgb is not None and mag_seq_rgb is not None:
                d_direct = max(abs(a - b) for a, b in zip(vp_rgb, mag_direct_rgb))
                d_seq = max(abs(a - b) for a, b in zip(vp_rgb, mag_seq_rgb))
                print(f"Delayed frame {f_idx}: VP={vp_rgb}, Direct(startFrame=4)={mag_direct_rgb} (d={d_direct}), Seq(offset=4)={mag_seq_rgb} (d={d_seq})")
                assert d_direct <= 16, f"Direct startFrame=4 SourceMagnifier out of sync at frame {f_idx} (delta={d_direct})!"
                assert d_seq <= 16, f"Sequence-mounted SourceMagnifier out of sync at frame {f_idx} (delta={d_seq})!"
                delayed_pairs.append((f_idx, vp_rgb))
        if len(delayed_pairs) == 2:
            d_temp = max(abs(a - b) for a, b in zip(delayed_pairs[0][1], delayed_pairs[1][1]))
            print(f"Delayed temporal variation across frames 5 -> 8: delta={d_temp}")
            assert d_temp >= 30, "Delayed footage did not advance visually between frames 5 and 8!"

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
