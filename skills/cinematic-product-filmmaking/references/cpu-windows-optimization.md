# CPU-Friendly & Cross-Platform Rendering Playbook

Verified baseline patterns for CPU-only workstations and laptops (16 GB RAM, Windows 11 & Remotion 4.x), adaptable across stronger multi-core or cloud environments.

---

## 1. Remotion Performance & CPU Optimization

- **Isolate `useCurrentFrame()` to Leaf Nodes:** Keep static grids (`ArchitecturalGrid`), static diagrams, and background containers pure; invoke `useCurrentFrame()` only inside fine-grained kinetic leaves (`KineticLine`, `TrackedAnnotation`, `WordCaptionBar`).
- **Avoid Heavy Per-Frame Filters:** Never use runtime CSS `filter: blur(...)`, wide soft blurred shadows, animated SVG `feTurbulence`, or unnecessary 3D CSS `preserve-3d` layers on CPU renders.
  - Pre-bake tactile noise as a lightweight `512×512` PNG tile (`PaperGrainOverlay.tsx`).
  - Use vector `<pattern>` fills for dot matrices (`ArchitecturalGrid.tsx`).
- **Local Font Bundling (`@remotion/fonts`):** Store fonts under `public/assets/fonts/` and await font loading before rendering so headless Chromium workers never stall or time out on network CDNs.
- **Fast Seek Config:** Enable `Config.setVideoImageFormat("jpeg")` and sensible premounts (`Config.setDefaultPremountInSeconds(2)`) in `remotion.config.ts`. If source screen recordings scrub slowly due to multi-second keyframes, create clean `keyint=15` intermediate copies locally (keeping originals backed up).

---

## 2. Current Remotion 4.x Media & Markup Conventions

Follow official Remotion skills (`remotion-best-practices`, `remotion-markup`, `remotion-render`) installed in the workspace:
- **Media Component (`@remotion/media`):** Prefer current `<Video>` from `@remotion/media` with **`trimBefore`**, **`trimAfter`** (measured in frames), and **`playbackRate`**, passing `objectFit="cover"` or `"fill"` directly as a JSX prop (`@remotion/no-object-fit-on-media-video`), **never** via CSS `style={{ objectFit }}`.
- *(Note: If a project specifically uses legacy `<OffthreadVideo>` from `"remotion"`, its equivalent trimming props are `startFrom` / `endAt` in frames — check installed package version and match consistently across scenes and `SourceMagnifier`.)*
- **`@remotion/no-background-image`:** Never use CSS `backgroundImage: url(...)`; use `<Img src={staticFile(...)} />` grids inside `overflow: hidden`.
- **`@remotion/from-0`:** Omit `from={0}` on `<Sequence>` (default is already `0`).
- **Express Timing Frame-Rate-Independently:** Compute delays and easings via `secToFrames(seconds, fps)` or `clampInterpolateSec(...)` rather than hardcoding magic 30 FPS integers everywhere.

---

## 3. Windows Rendering, Stripped FFmpeg & Shell Workarounds

1. **Windows `EINVAL: invalid argument, write` during `--sequence` / still extraction:**
   - Pass `--muted` when extracting frames across audio-bearing compositions, OR bundle once (`npx remotion bundle src/index.ts --out-dir <tmpBundle>`) and render specific QA checkpoints with `npx remotion still <tmpBundle> <CompId> out/qa/f_XXXX.png --frame=XXXX --quiet`.
2. **Stripped `@remotion/compositor-*` FFmpeg Binaries:**
   - Bundled Remotion FFmpeg builds include `loudnorm`, `silencedetect`, `crop`, `scale`, `image2pipe`, `wav`, and `rawvideo` *codec* (for `-f null`), while commonly **omitting** `afade`, `fps`, `showinfo`, `blackdetect`, `lavfi`, `rawvideo` muxer, and `wrapped_avframe`.
   - Our bundled scripts (`inspect_media.py`, `normalize_vo.py`, `verify_render.py`) avoid every missing filter natively using Python PCM micro-fades, `ffprobe` packet PTS + `-f image2pipe -c:v png -` pipes, `-f wav -c:a pcm_s16le` clipping scans, and `-c:v rawvideo -c:a pcm_s16le -f null -` decode checks.
3. **PowerShell 5.1 Command Chaining:** Do not use `&&` in older Windows PowerShell shells; use `; if ($LASTEXITCODE -eq 0) { ... }`.
4. **Concurrency Tuning:** Start at `--concurrency=2` on 16 GB CPU laptops (`--scale=0.5` for rapid review drafts, full target resolution + `--crf=18–20` for master delivery), scaling upward only when RAM headroom allows.
