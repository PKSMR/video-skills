# Pre-Export QA Checklist — `<PROJECT_NAME>`

Run **both** Technical QA and Creative QA before committing to final submission. Passing stream decode and loudness checks **never** certifies creative quality.

## 1. Truthfulness, Provenance & Privacy Audit
- [ ] Every metric, UI interaction, and architecture component matches the verified **Claim-Evidence Registry** (zero forbidden/unreproducible stats, zero unimplemented services portrayed as live).
- [ ] Real observed data, synthetic defaults, and conceptual/illustrative visual plates are clearly distinguished on screen and in `ASSET_MANIFEST.md`.
- [ ] Zero leaked `.env` secrets, cloud account IDs, raw API gateway host hashes, personal tabs, browser download toasts, scrollbars, or PII across all recordings and live deployment proofs.
- [ ] Previous verified milestone cut preserved untouched in a separate fallback directory before overwriting/delivering.

## 2. Remotion Markup, Sequence & Flash Safety
- [ ] All animations derive strictly from `useCurrentFrame()` and `fps` (zero CSS transitions/animations or `Math.random()`); `@remotion/gsap` passes `{ dependencies: [...] }` and never collides with React inline animated styles.
- [ ] Sequential trimmed `<Video>` segments inside a scene are each wrapped in dedicated `<Sequence>` blocks so local clocks reset cleanly.
- [ ] Outer opaque scene backdrops stay solid (no `opacity: 0 -> 1` outer polarity fades creating 1-frame dark/white flashes).
- [ ] Root composition passes explicit `width`, `height`, `fps`, `durationInFrames`; `TransitionSeries` duration sums match frame-for-frame.
- [ ] Zero heavy CPU/iGPU bottlenecks on target hardware (no animated CSS `blur()`, no unstable per-frame WebGL/MapLibre `jumpTo()` over long renders; offline 3D plates, deterministic 3D SVG, or Fixed Map Plates used cleanly).

## 3. Creative Quality, Pacing & Visual-Density Review *(Separate From Technical Pass)*
- [ ] **Dual-Channel Split:** Spoken narration carries stakes/causality while screen carries concrete proof; no literal reading of dense slide text.
- [ ] **Visual Density & Momentum:** Energetic pitch/demo sections introduce meaningful visual developments roughly every `1.5–3.0 s` (contextual starting range; allow deliberate holds in calm documentaries or dense UI readings); rhetorical questions, math, and architecture are active visual events rather than dead voids or static box slides.
- [ ] **Hackathon / Technical Balance *(if applicable)*:** Genuine product workflows, distributed architecture woven into UI flows (e.g. `~15–25%` cumulative screen time for cloud/systems hackathons, tuned to rubric), sanitized deployment/test evidence, and honest failure/refusal proofs are prominent and legible at `1080p`.
- [ ] **Typography & Callouts:** Zero colliding 3D/chart labels; `TrackedAnnotation` / `SourceMagnifier` stay locked to native source pixels; captions clear closing credits (`hideAfterFrame`) and stay clear of lower UI panels.
- [ ] **Two-Stage Visual Inspection:** Inspected both batch pre-render Remotion QA stills (`@remotion/renderer` `renderStill`) **and** a contact sheet + late boundary frames extracted from the **final encoded MP4** (catching late scroll drift and encode artifacts).

## 4. Audio & Automated Delivery Verification
- [ ] Narration masters approved standalone (`-16.0 LUFS / -1.5 dBTP`); if bounded formant-preserving pacing (`1.12–1.24×`) was applied, 100% verbatim dialogue verified by ASR + direct listening and captions rebuilt.
- [ ] Music clearly perceptible without masking speech (frequency-aware vocal-pocket ducking — e.g., starting around `900–3600 Hz`, tuned by ear — or measured flat-gain ducking); required music/dataset credits included on screen and in `ASSET_MANIFEST.md`.
- [ ] `scripts/verify_render.py <OUT_VIDEO> --expected-width <W> --expected-height <H> --expected-fps <FPS> --expected-frames <F> --expected-duration <S> --measure-loudness --lufs-min -18 --lufs-max -13 --max-tp -1.0 --no-clipping --check-black-frames --check-flashes --check-pacing` exits `0` cleanly (zero AAC container duration overrun; SHA-256 recorded). Add `--expected-color-space bt709` when rendering/finishing with explicit BT.709 color tags, and add `--fail-on-flashes` only after verifying `--white-thresh` fits your visual polarity (high-key white-canvas films may legitimately exceed the default `250.0` threshold). Treat `--check-flashes` and `--check-pacing` as diagnostic heuristics—not certified WCAG 2.3.1 / photosensitive-epilepsy compliance or a measure of creative quality.
