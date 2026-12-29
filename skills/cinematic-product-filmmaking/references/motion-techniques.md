# Proven Motion Graphics Techniques Library

All patterns below use deterministic Remotion hooks (`useCurrentFrame`, `useVideoConfig`, `interpolate`, `spring`) with modern individual CSS transform properties (`scale`, `translate`, `rotate`) and zero CSS `@keyframes` or `transition`.

---

## 1. Typography, Reveals & Layout Transitions

### 1.1 Masked Kinetic Typography (`KineticLine.tsx` `mask-up`)
- **When to use:** Section titles, opening thesis lines, closing manifestos.
- **When NOT to use:** Dense small paragraphs (`< 20px`) or fast-scrolling legal footnotes.
- **Mechanics:** Wrap text inside `overflow: hidden`; animate inner element with `translate: 0px ${(1-p)*110}%` and `clipPath: inset(0% 0% ${(1-p)*100}% 0%)` driven by strong ease-out (`cubic-bezier(0.16, 1, 0.3, 1)`), staggered `~0.25–0.40s` per line via `secToFrames()`.
- **Failure modes / Perf:** Never apply over multi-line wrapped flex containers unless each visual line sits in its own mask wrapper; practically zero CPU cost.

### 1.2 Kinetic Stamp / Slam (`KineticLine.tsx` `slam`)
- **When to use:** Punchline words, verdict stamps, focal chips.
- **When NOT to use:** Subtle explanatory subheads (bouncy stamps cheapen calm moments).
- **Mechanics:** Tight damped spring (`damping: 18, stiffness: 260, mass: 0.72`), small `0.88 -> 1.0` scale + `24px -> 0px` vertical travel + sharp opacity gate `frame < delay ? 0 : min(1, s * 1.4)`.
- **Failure modes:** Cartoonish wobble (`damping < 12`); missing opacity gate leaves a `0.88` ghost card visible before `delay`.

### 1.3 Editorial Curtain Wipe, Split-Seam & Inversion Match-Cut
- **When to use:** Major tonal shifts (dark problem stakes -> bright product clarity -> architectural close) or proving a physical-to-digital equivalence.
- **When NOT to use:** Every consecutive cut (overuse numbs pacing).
- **Mechanics:**
  - *Curtain wipe:* Layer incoming `<AbsoluteFill>` inside a `<Sequence>` with `clipPath: inset(${(1 - p) * 100}% 0% 0% 0%)` using `CURTAIN_EASE` and an optional accent leading bar riding the seam (`top: (1 - p) * height`).
  - *Inversion match-cut:* When collapsing a centered element (e.g., waveform shrinking to a core mark), open the next scene symmetrically via `clipPath: inset(0% ${(1 - p) * 48}% 0% ${(1 - p) * 48}%)`.
  - *Split-seam proof:* Align a physical/world plate on the left `50%` with its corresponding computational/UI representation on the right `50%` along a shared geometric axis for `0.5–1.2 s` before expanding full-frame.
  - *Flash-free polarity rule:* Never fade an outer opaque light scene container from `opacity: 0` over a dark prior background (or start sub-phases at `opacity: 0` over white) — that produces harsh 1-frame luminance spikes caught by `--check-flashes`. Keep outer opaque backdrops at `opacity: 1` and animate inner content or use a clean `<TransitionSeries>` wipe/slide.

### 1.4 `<TransitionSeries>` & Dedicated `<Sequence>` Isolation for Sub-Phase `<Video>` Clips
- **Mechanics:** Connect acts via `@remotion/transitions` (`wipe`, `slide`, `fade`) over `~0.35–0.45s` (`secToFrames(0.4, fps)`), subtracting `sum(transitionDurations)` when computing global caption and audio timings.
- **Critical `<Video>` `<Sequence>` Rule:** Whenever a single scene plays multiple trimmed `<Video>` segments sequentially (e.g., Phase A `0–3 s`, Phase B `3–6 s`), wrap **each `<Video>` segment inside its own `<Sequence from={...} durationInFrames={...}>`** so its local clock resets to `0`. Rendering a second conditionally mounted `<Video>` without resetting local frame time causes blank/white frames once parent `frame` passes `trimAfter` or source EOF.

### 1.5 Deterministic GSAP in Remotion (`@remotion/gsap`)
- **When to use:** Staggered word/character baseline masks, custom bezier curves (`CustomEase`), or complex SVG path draw/morph timelines when installed alongside Remotion.
- **Mechanics:** Always scrub through `@remotion/gsap`'s `useGsapTimeline` hook (never call `.play()` or `requestAnimationFrame` loops).
  - **TypeScript gotcha:** Pass `{ dependencies: [...] }` as the options object second argument — passing a raw array `[...]` fails strict TypeScript (`TS2559`).
  - **DOM ownership rule:** Never combine React frame-driven inline `style` animations and GSAP tweens on the exact same CSS property of an element.

---

## 2. SVG, 3D, Cartographic & Procedural Surface Techniques

### 2.1 Custom Multi-Layer SVG Illustration & Animated Path Drawing
- **When to use:** Opening hooks, hardware/device metaphors, custom brand lockups, dependency edges, corner-bracket callouts, timeline connectors.
- **Mechanics:** Keep static geometry out of `useCurrentFrame()`. For SVG path drawing, set normalized `pathLength={1}`, `strokeDasharray={1}`, `strokeDashoffset={1 - progress}` clamped to `[0, 1]`.

### 2.2 Deterministic Pure-Math 3D SVG Perspective Projection *(CPU-Safe 3D)*
- **When to use:** 3D data charts, extruded comparison columns, topographic/surface wireframes, threshold planes, and spatial networks on CPU/iGPU laptops where runtime WebGL risks context loss across 3,000+ frames.
- **Mechanics:** Build a lightweight `(x, y, z) -> (sx, sy, depth)` yaw/pitch perspective projector in TypeScript (`React.useMemo` per camera angle), draw crisp `<svg>` paths/polygons, and **painter's depth-sort** 3D columns/markers back-to-front (`sort((a, b) => b.depth - a.depth)`) before rendering. Zero WebGL overhead, infinite 1080p vector sharpness, 100% deterministic.

### 2.3 Offline 3D Pre-Render + Exported 2D Camera Projection JSON
- **When to use:** Physically lit 3D terrain, hardware renders, or volumetric lighting that would stall or crash headless Chromium WebGL on 16 GB laptops.
- **Mechanics:** Render high-quality offline plates or MP4 sequences in Blender (or another deterministic offline renderer) and export a compact per-frame JSON table mapping 3D anchors to exact `(x, y)` 1080p screen coordinates (`cameraTrack.json`). Composite Remotion React/SVG labels, leader lines, and metrics directly onto those exported coordinates at 100% pixel lock.

### 2.4 Fixed Map Plate Pattern (Eliminating WebGL/MapLibre Tile Shimmer)
- **When to use:** Interactive vector/terrain maps (MapLibre GL JS / MapTiler) inside Remotion.
- **Failure mode:** Calling `map.jumpTo()` per frame inside headless Chromium causes vector labels, hillshade, and raster tiles to resample inconsistently frame-to-frame (visible shimmer).
- **Mechanics:** Render the map **once** at maximum required zoom into a frozen high-res canvas (`<= 4096 px` GPU cap, `interactive: false, fadeDuration: 0, preserveDrawingBuffer: true`), drive 2D pan/zoom smoothly via CSS `translate`/`scale` (`<= 1.0`), and animate GeoJSON/SVG route paths imperatively on top. Use offline 3D renders for true 3D pitch/orbit flyovers.

### 2.5 Stop-Motion Collage, Living Waveforms & Pre-Baked Paper Grain
- **Stop-motion collage:** Quantize frame progression via `steppedFrame(Math.max(0, frame - delay), fps, 1 / 15)` (`15 Hz` tactile cadence) with alternating tilt (`±1.5°–3.2°`) and hard offset borders.
- **Living waveform:** Modulate symmetric bar arrays via `Math.sin(frame * 0.25 + idx * 0.55)` multiplied by a `clampInterpolate` attack envelope, then collapse cleanly (`barSpread: 1 -> 0.04`) into a central geometric core mark.
- **Lightweight grain & halftone:** Render a `512×512` seamless RGBA grain tile via a CSS Grid of `<Img>` tags (`PaperGrainOverlay.tsx`, zero CSS `background-image`), jittered every `0.1 s` at `opacity: 0.04–0.055` (avoid `opacity > 0.06` over dense tiny UI text), or an inline `<svg><defs><pattern width={20} height={20}>` halftone (`ArchitecturalGrid.tsx`).

---

## 3. Diagrams, Visual Hierarchy & Product Demo Framing

### 3.1 Foreground / Midground / Background Composition & Asymmetric Splits
- Separate every frame cleanly into *Background* (grid/texture/plate), *Midground* (framed UI or diagram), and *Foreground* (kinetic type, callouts, captions). Favor asymmetric `7:5` or `6:4` compositions over centered 50/50 cards, alternating dark and light polarity across acts.

### 3.2 Active Architecture Pipelines (`StagePipeline.tsx` with Data Pulses)
- **When to use:** Explaining multi-stage systems (`Client -> API -> Compute -> Audit -> Output`) in `6–14 seconds`.
- **Mechanics:** Never leave architecture diagrams as dead static cards. Use `StagePipeline` with `showDataPulse` (animated optical packets traveling along connectors) and optional `activeStageIndex` highlighting to make system execution feel alive; weave short `2–4 s` backend execution cuts directly adjacent to the UI interactions that trigger them.

### 3.3 Animated Dependency Graph Schematic
- **When to use:** Proving ripple side effects or architectural rules that occur faster or less visibly than real UI captures show.
- **Mechanics:** Flip state at an explicit seconds-based phase threshold (`clampInterpolateSec(localFrame, fps, [0.9, 1.45], [0, 1])`), draw SVG branch connectors (`01 -> [02, 03]`), and snap status alerts with `tightSpring`. Always distinguish diagrammed architectural rules from what was literally visible on screen.

### 3.4 UI Staging Beyond Flat Boxes (Macro Crops, Oblique Frames & Inset Loupes)
- **Avoid:** Dropping a full 16:9 browser window into a tiny padded box where `11 px` labels become illegible.
- **Use instead:**
  - *Surgical macro framing (`180–260%`):* Zoom cleanly onto one decision cluster (card + chart + badge) via `ViewportFrame` camera keyframes (`chrome="minimal"` or `"none"` when matching light-mode/editorial aesthetics).
  - *Inset magnification:* Layer `SourceMagnifier` (`viewportOverlay`) in clean negative space synced via matching `trimBeforeSeconds`, `playbackRate`, and `parentTimelineOffsetFrames`. See [annotation-tracking.md](annotation-tracking.md).
  - *Active causal proof:* Pair a real UI state with a synchronized live schematic or sanitized cloud/audit trace split-screen so judges see both the surface interaction and what executed underneath.

### 3.5 Word-Highlighted & Floating Cinema Subtitles (`WordCaptionBar.tsx`)
- **Mechanics:** Supports both full-width bottom `variant="bar"` (default) and editorial translucent pill `variant="floating"`, with `role="region"`, `aria-live="polite"`, `dir="auto"`, and `hideAfterFrame` to clear final end credits cleanly. Always keep lower UI panels above `getSafeArea(width, height).marginBottom`.
