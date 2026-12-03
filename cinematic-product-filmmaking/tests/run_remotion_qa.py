"""Remotion TypeScript verification and real short multi-aspect smoke render runner.

Usage:
  $env:REMOTION_WORKSPACE="<path-to-remotion-project>"
  $env:REMOTION_SMOKE="1"
  python tests/run_remotion_qa.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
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
        print("[1/2] Type-checking all Remotion primitives & examples...")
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

        # Generate a tiny 1440x900 1.0s clip to test ViewportFrame + SourceMagnifier at runtime (via image2pipe png)
        import struct, zlib
        def solid_png(w: int, h: int, rgb: tuple[int, int, int]) -> bytes:
            raw = (b"\x00" + (bytes(rgb) * w)) * h
            def ck(tag: bytes, d: bytes) -> bytes:
                return struct.pack(">I", len(d)) + tag + d + struct.pack(">I", zlib.crc32(tag + d) & 0xFFFFFFFF)
            return b"\x89PNG\r\n\x1a\n" + ck(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ck(b"IDAT", zlib.compress(raw, 1)) + ck(b"IEND", b"")

        synth_clip = pub_dir / "demo_clip.mp4"
        png_frame = solid_png(1440, 900, (30, 58, 138))
        subprocess.run([
            str(ffmpeg_exe), "-y", "-v", "error", "-f", "image2pipe", "-c:v", "png",
            "-framerate", "30", "-i", "pipe:0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(synth_clip),
        ], input=png_frame * 30, check=True)

        print("[2/2] Running real short Remotion smoke renders (16:9 @ 24fps, 9:16 @ 30fps, 1:1 @ 60fps)...")
        prim_dir = (SKILL_ROOT / "assets" / "remotion-primitives").as_posix()
        ex_dir = (SKILL_ROOT / "examples").as_posix()
        smoke_root = t / "Root.tsx"
        smoke_index = t / "index.ts"
        smoke_root.write_text(
            f"""import React from "react";
import {{ Composition }} from "remotion";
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
            durationInFrames={{6}}
          />
        }}
      >
        <TrackedAnnotation
          x={{520}}
          y={{340}}
          width={{260}}
          height={{120}}
          sourceBounds={{{{ width: 1440, height: 900 }}}}
          label="TARGET"
          durationInFrames={{6}}
        />
      </ViewportFrame>
    </div>
    <WordCaptionBar
      dir="auto"
      lines={{[{{ startFrame: 0, endFrame: 6, words: [{{ text: "مرحبا", startFrame: 0, endFrame: 3 }}, {{ text: "Telemetry", startFrame: 3, endFrame: 6, emphasis: true }}] }}]}}
    />
  </div>
);

export const SmokeRoot: React.FC = () => (
  <>
    <Composition id="SmokeLandscape" component={{MultiFormatDemo}} durationInFrames={{6}} fps={{24}} width={{1280}} height={{720}} />
    <Composition id="SmokePortrait" component={{PortraitVideoDemo}} durationInFrames={{6}} fps={{30}} width={{1080}} height={{1920}} />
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

        for comp_id, w, h, fps in [
            ("SmokeLandscape", 1280, 720, 24),
            ("SmokePortrait", 1080, 1920, 30),
            ("SmokeSquare", 1080, 1080, 60),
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
                "--expected-fps", str(fps), "--expected-frames", "6",
                "--allow-no-audio",
            ], check=True)
            print(f"Verified smoke render: {comp_id} ({w}x{h} @ {fps}fps)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
