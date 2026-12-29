# Source-Locked Annotation, UI Capture Hygiene & Magnification Architecture

## 1. Canonical Coordinate Standard

All coordinate measurements, script outputs, component props, and storyboard notes use **native recording pixels** `(x, y, width, height)` inside the original captured frame `(sourceWidth × sourceHeight)` — never normalized fractions mixed inconsistently with screen pixels.

*(If an external tool gives normalized `0..1` boxes `(nx, ny, nw, nh)`, convert once up front: `x = Math.round(nx * sourceWidth)`, `y = Math.round(ny * sourceHeight)`.)*

---

## 2. Mathematical Projection (Arbitrary Source & Canvas Dimensions)

Never hardcode `1920 × 1080`, `1080 × 650`, or any fixed FPS. Parameterize `sourceWidth` and `sourceHeight` on both `ViewportFrame` and `SourceMagnifier`:

```ts
const coverScale = Math.max(viewportWidth / sourceWidth, viewportHeight / sourceHeight);
const coverOffsetX = (viewportWidth - sourceWidth * coverScale) / 2;
const coverOffsetY = (viewportHeight - sourceHeight * coverScale) / 2;
```

Render **both** `<Video objectFit="cover">` and the source-coordinate child plane inside the **exact same camera `div`** (`scale`, `translate`, `transformOrigin`).

### Spatial Coordinate Locking vs. Moving Target Tracking (Important Distinction)
- **What `ViewportFrame` + `TrackedAnnotation` guarantees:** **Spatial projection locking.** Any box defined in native `(sourceWidth × sourceHeight)` stays locked `1:1` to the recording across container `objectFit="cover"` cropping, viewport aspect changes (`16:9`, `9:16`, `1:1`), camera zoom, and camera pan.
- **What it does NOT automatically do:** **Optical object tracking** of a button scrolling down a webpage or moving across windows mid-shot.
  - For scrolling or route-changing UI, either **slice the clip** cleanly into static hold sub-segments via `trimBeforeSeconds`, OR terminate the annotation before motion starts, OR keyframe `(x, y)` per segment manually.

---

## 3. Screen Recording Hygiene, Surgical Slicing & Automated HiDPI Capture

### 3.1 Conditioning Raw Screen Recordings Before Assembly
Raw desktop/browser captures often carry artifacts that ruin polish if dropped raw into Remotion:
1. **Crop Browser Scrollbars & Asymmetric Bezels:** Strip right-edge scrollbars (typically `14–18 px`) and stray window hairlines cleanly via FFmpeg `crop=...` into a working proxy inside `public/`, keeping the original recording untouched.
2. **Cut Before OS / Browser Overlays:** Inspect late seconds of export/click flows for browser `"Download started"` toasts, OS notifications, or desktop switches; stop clips cleanly before those frames appear.
3. **Strip Dead Audio & Re-Encode Fast-Seek Proxies:** Remove silent/empty audio streams (`-an`) on silent UI captures and encode working proxies with frequent keyframes (`-g 15 -keyint_min 15 -crf 15 -pix_fmt yuv420p`) so Remotion seeks frame-accurately without stalls.
4. **Extract Clean Interior Viewports:** When showcasing a map, canvas, or chart from a larger capture, crop cleanly to the interior panel (removing mismatched legacy top navigation bars) before staging inside `ViewportFrame` (`chrome="minimal"` or `"none"`).

### 3.2 Automated Playwright HiDPI Capture + Exact DOM Bounding Boxes
When user-supplied recordings miss important screens (e.g., comparison tables, error/refusal guardrails, 3D toggles) or appear blurry at 1× scaling, capture the live/local app deterministically with Playwright (never modifying product code):
1. Launch at `viewport={"width": 1920, "height": 1080}` with `device_scale_factor=2` (`3840 × 2160` crisp Retina stills for macro zooms) or `dpr=1` for fluid video clips.
2. Wait explicitly for fonts (`document.fonts.ready`), network/API completion markers (e.g., verified result badge visible, loading spinners hidden), and map/canvas tile settle before snapping screenshots.
3. **Eliminate Coordinate Guesswork:** Immediately evaluate `el.getBoundingClientRect()` on key target containers/badges and write a companion `ui_dom_boxes.json` alongside the capture. Feed those exact native pixel coordinates straight into `TrackedAnnotation` and `SourceMagnifier` (`focusX = x + w / 2`, `focusY = y + h / 2`).

---

## 4. `SourceMagnifier` Timing & Edge-Safe Zoom Math

An un-synchronized inset zoom loupe breaks continuity whenever `ViewportFrame` trims, speeds up (`playbackRate != 1`), or enters after frame `0`.

`assets/remotion-primitives/SourceMagnifier.tsx` enforces full synchronization:
1. Pass matching `trimBeforeSeconds` and `playbackRate` from `ViewportFrame`.
2. Pass `parentTimelineOffsetFrames` when `<SourceMagnifier>` mounts inside a child `<Sequence>` at a different local frame zero than `ViewportFrame`.
3. `SourceMagnifier` computes:
   ```ts
   const effectiveTrimFrames =
     Math.round(Math.max(0, trimBeforeSeconds) * fps) +
     Math.round((startFrame + parentTimelineOffsetFrames) * playbackRate);
   ```
4. **Edge Clamping:** Both outer loupe placement (`viewportBounds`) and inner source panning (`minPanX .. 0`, `minPanY .. 0`) clamp safely so zooming near screen edges never exposes empty background margins or clips the header bar outside the viewport.

Check visible horizontal span before picking `nativeScale`: visible source pixels = `loupeWidth / nativeScale`. Ensure `loupeWidth / nativeScale >= targetSpanPx + safetyMargin`.

---

## 5. Measuring Targets, Label Collision Prevention & Lifecycle QA

1. Run `python scripts/inspect_media.py <clip.mp4> --scan-motion --roi ...` to find genuinely static windows (remembering global `mean_diff` can miss small spinners or subtle late scrolls — inspect both early stills AND an encoded-MP4 contact sheet to verify the UI does not scroll out of crop during the final `0.5 s`).
2. Extract full-res coordinate-gridded stills (`--timestamps ... --grid`) or Playwright `getBoundingClientRect()` JSON and read native `(x, y, width, height)` directly.
3. Keep annotations restrained and bounded in seconds (`secToFrames(sec, fps)`):
   - **Entrance:** `~0.20–0.28s` (`~6–8f` at `30 fps`, `~12–16f` at `60 fps`)
   - **Hold:** `~0.8–1.5s` (extend only for complex multi-value UI diffs)
   - **Exit:** `~0.20–0.28s` fade/wipe out; render `null` once `frame >= startFrame + durationInFrames`.
4. **Prevent Dense Label & Caption Collisions:**
   - Use `labelPlacement="auto"` with `sourceBounds={{ width: sourceWidth, height: sourceHeight }}` so pill badges flip inside frame edges.
   - For dense charts, maps, or 3D columns where adjacent pills risk colliding, apply deterministic staggered horizontal offsets connected by `1.5 px` leader lines, add SVG text stroke halos (`paintOrder: "stroke"`), and keep lower split panels clear of `getSafeArea(width, height).marginBottom`.
5. **Restraint rule:** Zero annotations is cleaner than noisy rectangles whenever the UI interaction already reads clearly on its own.
