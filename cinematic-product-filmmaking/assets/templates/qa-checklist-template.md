# Pre-Export QA Checklist — `<PROJECT_NAME>`

Run this checklist **before** committing to full final render and **again** after `verify_render.py` completes.

## 1. Truthfulness & Privacy Audit
- [ ] Every UI behavior shown in live demos or diagrams matches verified code/recordings in the repository/product.
- [ ] Unmeasured numbers, generic AI benchmarks, or unverified compliance claims (e.g., universal WCAG or universal intent accuracy) are removed or explicitly scoped.
- [ ] All recordings, stills, and frame-inspected regions have zero leaked `.env` secrets, personal tokens, PII, real phone numbers/emails, or stray OS notifications.

## 2. Remotion Markup & Performance Safety
- [ ] All animations derive strictly from `useCurrentFrame()` and `fps` (zero CSS transitions/animations or `Math.random()`).
- [ ] Root composition passes explicit `width`, `height`, `fps`, `durationInFrames`; `TransitionSeries` duration sums match frame-for-frame (`sum(scenes) - sum(overlaps) === durationInFrames`).
- [ ] No `@remotion/*` prohibited patterns: no `background-image` URLs (use `<Img>`), no raw `object-fit` ignoring camera math, and static video holds use `<Freeze>` / leaf isolation.
- [ ] Zero heavy CPU bottlenecks on target hardware (no animated `blur()`, no CSS 3D `preserve-3d`, pre-baked `paper_grain.png` texture).

## 3. Typography, Framing & Tracked Annotations
- [ ] All UI callouts and `<SourceMagnifier>` regions share the exact `<ViewportFrame>` `coverScale` / `coverOffset` + camera projection math and stay legible at `1.0s–1.7s` windows.
- [ ] Captions sit clear of `getSafeArea(width, height).marginBottom`, match active speech timing (`--srt` / `--vtt` exported cleanly if needed), wrap cleanly, and handle bidirectional/Unicode scripts without clipping.
- [ ] Spot-check PNG stills via `npx remotion still` (or Studio preview frames) at scene entrances, midpoints, magnifications, and closing lockup (**note:** stream decoding passing never certifies visual quality!).

## 4. Audio & Final Media Verification
- [ ] Narration normalized consistently (`-16.0 LUFS / -1.5 dBTP`); live clip speech gain-matched (`-16.0 LUFS`); music ducked dynamically (`-32 to -36 LUFS` under speech, `-24 to -28 LUFS` in breaks) with zero double-voice overlap.
- [ ] `scripts/verify_render.py <OUT_VIDEO> --expected-width <W> --expected-height <H> --expected-fps <FPS> --expected-frames <F> --measure-loudness --lufs-min -18 --lufs-max -13 --max-tp -1.0 --no-clipping --check-black-frames` exits `0` cleanly (SHA-256 recorded).
