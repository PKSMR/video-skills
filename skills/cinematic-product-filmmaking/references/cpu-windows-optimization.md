# CPU-Friendly & Cross-Platform Rendering Playbook

Verified baseline patterns for CPU-only and integrated-GPU workstations (16 GB RAM, Windows 11 & Remotion 4.x), adaptable across stronger multi-core or cloud environments.

---

## 1. Remotion Performance, WebGL Guardrails & CPU Optimization

- **Isolate `useCurrentFrame()` to Leaf Nodes:** Keep static grids (`ArchitecturalGrid`), static diagrams, and background containers pure; invoke `useCurrentFrame()` only inside fine-grained kinetic leaves (`KineticLine`, `TrackedAnnotation`, `WordCaptionBar`, `StagePipeline`).
- **Avoid Heavy Per-Frame Filters:** Never use runtime CSS `filter: blur(...)`, wide soft blurred shadows, animated SVG `feTurbulence`, or unnecessary 3D CSS `preserve-3d` hierarchies on long CPU renders.
  - Pre-bake tactile noise as a lightweight `512×512` PNG tile (`PaperGrainOverlay.tsx`).
  - Use vector `<pattern>` fills for dot matrices (`ArchitecturalGrid.tsx`).
- **CPU / Integrated-GPU 3D & Map Stability (`16 GB RAM`):**
  - If using WebGL (`@remotion/three` / MapLibre), configure `Config.setChromiumOpenGlRenderer("angle")` in `remotion.config.ts` and validate with `--concurrency=1` before raising to `2`.
  - Across long `2,000–4,500`-frame renders on integrated GPUs, avoid fragile live WebGL scene loops: prefer **offline 3D pre-renders + exported 2D camera track JSON**, **pure-math deterministic 3D SVG perspective projection**, or the **Fixed Map Plate pattern** (`<= 4096 px` single render + CSS pan/zoom) to prevent WebGL context loss and vector tile shimmer.
- **Local Font Bundling (`@remotion/fonts`):** Store fonts under `public/assets/fonts/` and await font loading via `delayRender()`/`continueRender()` so headless Chromium workers never stall on external CDNs.
- **Fast Seek Config:** Enable `Config.setVideoImageFormat("jpeg")` and sensible premounts (`Config.setDefaultPremountInSeconds(2)`) in `remotion.config.ts`. Re-encode slow-scrubbing screen recordings into clean `keyint=15` (`-g 15 -keyint_min 15`) working proxies locally (preserving untouched originals).

---

## 2. Current Remotion 4.x Media & Markup Conventions

Follow official Remotion skills (`remotion-best-practices`, `remotion-markup`, `remotion-render`) installed in the workspace:
- **Media Component (`@remotion/media`):** Prefer current `<Video>` from `@remotion/media` with **`trimBefore`**, **`trimAfter`** (measured in frames), and **`playbackRate`**, passing `objectFit="cover"` or `"fill"` directly as a JSX prop (`@remotion/no-object-fit-on-media-video`), **never** via CSS `style={{ objectFit }}`.
- *(Legacy compatibility note: If an existing project uses legacy `<OffthreadVideo>` from `"remotion"`, its equivalent trimming props are `startFrom` / `endAt` in frames — check the installed package version and match consistently across scenes and `SourceMagnifier`.)*
- **Dedicated `<Sequence>` Per Trimmed `<Video>` Sub-Clip:** Wrap each sequential `<Video>` phase in its own `<Sequence from={...} durationInFrames={...}>` so local frame time resets to `0`; otherwise later phases render blank white once parent frame time exceeds `trimAfter`.
- **`@remotion/no-background-image`:** Never use CSS `backgroundImage: url(...)`; use `<Img src={staticFile(...)} />` grids inside `overflow: hidden`.
- **`@remotion/from-0`:** Omit `from={0}` on `<Sequence>` (default is already `0`).
- **Express Timing Frame-Rate-Independently:** Compute delays and easings via `secToFrames(seconds, fps)` or `clampInterpolateSec(...)` rather than hardcoding magic 30 FPS integers everywhere.

---

## 3. Portable Project-Local Full FFmpeg vs. Stripped Remotion FFmpeg

1. **Stripped `@remotion/compositor-*` FFmpeg Baseline:**
   - Bundled Remotion FFmpeg builds include `loudnorm`, `silencedetect`, `crop`, `scale`, `image2pipe`, `wav`, and `rawvideo` *codec* (for `-f null`), while commonly **omitting** `afade`, `fps`, `showinfo`, `blackdetect`, `lavfi`, `rawvideo` muxer, `colorbalance`, `eq`, `curves`, `gblur`, `noise`, `vignette`, `rubberband`, `sidechaincompress`, `ebur128`, and `showspectrumpic`.
   - Every core Python script in `scripts/` (`inspect_media.py`, `normalize_vo.py` default/pause-cap modes, `align_captions.py`, `verify_render.py` including `--check-flashes` and `--check-pacing`) works natively on Remotion's stripped FFmpeg via Python PCM math and `-f image2pipe -c:v png -`.
2. **When to Add a Portable Project-Local Full FFmpeg (`tools/ffmpeg/bin/`):**
   - Without touching global system `PATH`, dropping an official static full FFmpeg build into project-local `tools/ffmpeg/bin/` and passing `--ffmpeg-dir tools/ffmpeg/bin` unlocks:
     - **Formant-preserving narration pacing** (`rubberband` via `normalize_vo.py --tempo`).
     - **Broadcast vocal-pocket sidechain ducking** (`sidechaincompress` + `equalizer`).
     - **Visual audio QA** (`showspectrumpic`, `ebur128`).
     - **One-Pass RGB `gbrp` Cinema Finishing Pass:** Grade mixed assets (3D plates, stills, UI captures) in `format=gbrp` before `yuv420p` to prevent YUV chroma shifts — optionally combining subtle highlight-only halation (`curves` highlight threshold -> `gblur` -> `screen` blend at `~0.12–0.15`), gentle `colorbalance`/`eq`, fine temporal grain (`noise=alls=3:allf=t+u`), soft `vignette`, explicit Rec. 709 tagging (`-colorspace bt709 -color_primaries bt709 -color_trc bt709`), and `-movflags +faststart`.

---

## 4. Windows Rendering, Batch QA Stills & Shell Workarounds

1. **Batch QA Still Rendering via `@remotion/renderer` Node API (Faster & `EINVAL`-Safe):**
   - On Windows, `--sequence` over audio-bearing compositions can trigger `EINVAL: invalid argument, write`, and spawning `npx remotion still` 20 separate times wastes startup/bundling overhead.
   - Instead, bundle **once** (`npx remotion bundle src/index.ts --out-dir <tmpBundle>`) and run a small `.mjs` script importing `selectComposition` + `renderStill` from `@remotion/renderer` to render 15–30 checkpoint stills at `scale: 0.70` in one fast pass (or pass `--muted` on CLI frame exports).
2. **Exact Container Duration & Fast-Start Finalization:**
   - When strict platform duration ceilings apply (e.g., exact `120.000 s`), finalize with explicit `-t <exact_duration_s> -shortest -movflags +faststart` and explicit `bt709` color metadata so AAC encoder priming never introduces an unwanted overrun.
3. **PowerShell 5.1 Shell Safety:**
   - Do not use `&&` or `||` in Windows PowerShell 5.1; use `; if ($LASTEXITCODE -eq 0) { ... }`.
   - Always quote paths containing spaces (`"D:\path with spaces\..."`).
   - Avoid literal `|` characters inside double-quoted inline `python -c "..."` f-strings (PowerShell parses `|` as a pipeline operator); write standalone `.py` files instead of complex inline one-liners.
4. **Concurrency Tuning:** Start at `--concurrency=2` on 16 GB CPU laptops (`--scale=0.5` for rapid review drafts, full target resolution + `--crf=16–19` for master delivery), dropping to `--concurrency=1` for WebGL scenes and scaling upward only when RAM headroom allows.
