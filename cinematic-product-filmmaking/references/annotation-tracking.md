# Source-Locked Annotation & Magnification Architecture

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

## 3. `SourceMagnifier` Timing & Edge-Safe Zoom Math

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

## 4. Measuring Targets & Validating Annotation Lifecycles

1. Run `python scripts/inspect_media.py <clip.mp4> --scan-motion --roi ...` to find genuinely static windows (remembering global `mean_diff` can miss small spinners or subtle inline text edits — inspect dense frame stills or pass `--roi x,y,w,h` around the target control).
2. Extract full-res coordinate-gridded stills (`--timestamps ... --grid`) and read native `(x, y, width, height)` directly.
3. Keep annotations restrained and bounded in seconds (`secToFrames(sec, fps)`):
   - **Entrance:** `~0.20–0.28s` (`~6–8f` at `30 fps`, `~12–16f` at `60 fps`)
   - **Hold:** `~0.8–1.5s` (extend only for complex multi-value UI diffs)
   - **Exit:** `~0.20–0.28s` fade/wipe out; render `null` once `frame >= startFrame + durationInFrames`.
4. Use `labelPlacement="auto"` with `sourceBounds={{ width: sourceWidth, height: sourceHeight }}` (or explicit quadrant) so pill badges flip inside frame edges and stay clear of adjacent controls.
5. **Restraint rule:** Zero annotations is cleaner than noisy rectangles whenever the UI interaction already reads clearly on its own.
