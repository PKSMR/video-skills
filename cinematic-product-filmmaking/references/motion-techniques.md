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
- **When to use:** Punchline words (`"UNDERSTAND US?"`, verdict stamps, focal chips).
- **When NOT to use:** Subtle explanatory subheads (bouncy stamps cheapen calm moments).
- **Mechanics:** Tight damped spring (`damping: 18, stiffness: 260, mass: 0.72`), small `0.88 -> 1.0` scale + `24px -> 0px` vertical travel + sharp opacity gate `frame < delay ? 0 : min(1, s * 1.4)`.
- **Failure modes:** Cartoonish wobble (`damping < 12`); missing opacity gate leaves a `0.88` ghost card visible before `delay`.

### 1.3 Editorial Curtain Wipe & Inversion Match-Cut
- **When to use:** Major tonal shifts (e.g., dark legacy terminal chaos -> bright paper manifesto -> dark brand lockup).
- **When NOT to use:** Every consecutive scene cut (overuse numbs pacing).
- **Mechanics:** Layer incoming `<AbsoluteFill>` inside a `<Sequence>` with `clipPath: inset(${(1 - p) * 100}% 0% 0% 0%)` using symmetric S-curve (`cubic-bezier(0.77, 0, 0.175, 1)`) and an optional accent leading bar riding the seam (`top: (1 - p) * height`). For horizontal match-cuts from a collapsing centered element (e.g., waveform shrinking to a core mark), open the next scene symmetrically via `clipPath: inset(0% ${(1-p)*48}% 0% ${(1-p)*48}%)`.

### 1.4 `<TransitionSeries>` Purposeful Scene Transitions
- **Mechanics:** Connect scenes in the master composition using `@remotion/transitions` (`wipe`, `slide`, `fade`) over `~0.35–0.45s` (`secToFrames(0.4, fps)`). Remember overlaps shorten total net composition frames by `sum(transitionDurations)` — always subtract overlaps when computing global caption and music-ducking timings!

---

## 2. SVG, Collage & Procedural Surface Techniques

### 2.1 Custom Multi-Layer SVG Illustration & Sequenced Reveals
- **When to use:** Opening hooks, hardware/device metaphors (`DeviceIllustration`), personas (`UserScenarioGraphic`), custom brand lockups (`BrandMark`).
- **When NOT to use:** Complex photorealistic portraits where hand-authored SVG shapes look uncanny.
- **Mechanics:** Keep static bezel/anatomy geometry out of `useCurrentFrame()`. Animate discrete sub-parts (keycaps, typing terminal cursor blink `Math.floor(frame / 10) % 2`, concentric speaker arcs, layered brand squares staggered `0/4/8f`).

### 2.2 Stop-Motion Collage Animation (`Beautiful Chaos`)
- **When to use:** Representing fragmented legacy workflows, paper cutout metaphors, or visual clutter before consolidation.
- **When NOT to use:** Clean technical architecture proofs or delicate smooth product demos.
- **Mechanics:** Quantize frame progression via `steppedFrame(Math.max(0, frame - delay), fps, 1 / 15)` (`15 Hz` tactile cadence regardless of project FPS) paired with slight alternating tilt (`±1.5°–3.2°`) and hard `6px` offset borders instead of blurred drop shadows.

### 2.3 Animated SVG Path Drawing (`strokeDasharray` / `strokeDashoffset`)
- **When to use:** Dependency edges, corner-bracket callouts, underline emphasis, timeline connectors.
- **When NOT to use:** Unmeasured `<path>` lengths (`pathLength` unknown -> broken dash math).
- **Mechanics:** Set known path perimeter or normalized `pathLength={1}`, `strokeDasharray={1}`, `strokeDashoffset={1 - progress}` clamped to `[0, 1]`.

### 2.4 Living Waveform-to-Brand Transformation
- **When to use:** Voice/audio products transitioning from speech cadence to brand mark.
- **Mechanics:** Symmetric multi-bar array modulated deterministically by `Math.sin(frame * 0.25 + idx * 0.55)` multiplied by a `clampInterpolate` attack envelope, then collapsed cleanly (`barSpread: 1 -> 0.04`) into a central geometric core square.

### 2.5 Lightweight Paper Grain & SVG Halftone Overlays
- **When to use:** Adding warmth and breaking flat digital vectors without GPU overhead.
- **When NOT to use:** Over dense tiny UI text (`opacity > 0.06` reduces legibility).
- **Mechanics:**
  - *Grain:* `512×512` seamless RGBA grain tile rendered via CSS Grid of Remotion `<Img>` tags (zero CSS `background-image`), translated in integer strides every 3 frames (`step = Math.floor(frame / 3) * 3`), `opacity: 0.04–0.055`.
  - *Halftone:* Inline `<svg><defs><pattern width={20} height={20}>` radial-masked in one corner. Zero runtime canvas allocation.

---

## 3. Diagrams, Visual Hierarchy & Product Demo Framing

### 3.1 Foreground / Midground / Background Composition & Asymmetric Splits
- **Mechanics:** Separate every frame cleanly: *Background* (architectural hairline grid + radial corner halftone), *Midground* (framed UI viewport or hero SVG), *Foreground* (kinetic typography cards, source-locked brackets, or bottom caption strip). Favor asymmetric `7:5` or `6:4` grids over centered PowerPoint 50/50 cards, alternating light and dark canvases across adjacent scenes.

### 3.2 Sequential Architecture Pipeline (`StagePipeline.tsx`)
- **When to use:** Explaining multi-stage systems (`Input -> Processing -> Policy -> Output`) in `8–14 seconds`.
- **Mechanics:** `4–5` uniform cards with top accent stripes (`scaleX: 0 -> 1`), numbered badges (`01..05`), short plain-English summary, and 1-line monospace spec tag (`staggerSeconds={0.32}`), adapting cleanly from horizontal rows (landscape) to stacked columns (portrait/narrow viewports).

### 3.3 Animated Dependency Graph Schematic
- **When to use:** Proving ripple side effects or architectural rules that occur faster or less visibly than real UI captures show.
- **Mechanics:** Flip state at an explicit seconds-based phase threshold (`clampInterpolateSec(localFrame, fps, [0.9, 1.45], [0, 1])`), draw SVG branch connectors (`01 -> [02, 03]`), and snap status alerts with `tightSpring`. Always distinguish diagrammed architectural rules from what was literally visible on screen.

### 3.4 Controlled Camera Pan/Zoom & Inset Magnification
- **When to use:** Highlighting small UI text diffs or dense controls inside screen captures (`1920×1080`, `1440×900`, portrait mobile, or 4K).
- **Mechanics:** Keep two smooth keyframes `[frame0, frame1]` with gentle scales (`1.00 -> 1.12`) anchored near the control (`transformOrigin`). When deeper legibility is needed without distorting the full context, layer `SourceMagnifier` (`viewportOverlay`) pinned cleanly in empty UI space and synced via matching `trimBeforeSeconds`, `playbackRate`, and `parentTimelineOffsetFrames`. See [annotation-tracking.md](annotation-tracking.md).

### 3.5 Word-Highlighted Accessibility Subtitles (`WordCaptionBar.tsx`)
- **When to use:** Continuous comprehension across fast cuts, technical jargon, multilingual/RTL dialogue (`dir="auto"`), and muted social/hackathon viewing.
- **Mechanics:** Responsive accessible bottom region (`role="region"`, `aria-live="polite"`, safe-area scaled height/font) coloring spoken words (`frame >= w.startFrame`) with optional accent emphasis vs muted upcoming words. Keep scene content cleanly above `getSafeArea(width, height).marginBottom`.
