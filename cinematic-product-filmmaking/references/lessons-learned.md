# Reference Case Study Retrospective — Lessons Learned

Distilled from producing an editorial launch/hackathon film in Remotion on a consumer laptop CPU (`16 GB RAM`, CPU-only), generalized for future productions.

---

## Tested vs. Untested Knowledge Classification

- **Verified / Tested in Production & Regression Suite:** Motion-test benchmarking, local font preloading via `@remotion/fonts`, deterministic grain/SFX synthesis, native `objectFit="cover"` + camera source-coordinate tracking, synchronized magnifier playback across trim/speed changes, two-pass linear `-16 LUFS` normalization, live-clip gain matching, Remotion-safe stripped-FFmpeg workarounds, and `concurrency=2` draft-to-master exports.
- **Untested / Recommended Upgrades:** Phoneme-level forced alignment (`WhisperX` / `whisper.cpp` / `faster-whisper`) against live pre-cached models (RMS acoustic energy + syllable weighting remains a fallback only and requires visual spot-checking).

---

## 12 Core Filmmaking & Engineering Lessons

1. **A 10-Second Motion Test Beats Premature Full-Film Assembly:** Building and inspecting an isolated ~10s `MotionTest` benchmark catches unverified claims, lint incompatibilities, audio-mixing issues, and typography cadence early before building an entire multi-scene timeline.
2. **Strong Typography & Intentional Surface Grids Outperform Heavy Filters:** Structural 12-column grids, crisp offset strokes, condensed display headlines, and intentional light/dark contrast create memorable craft on a laptop CPU without heavy blurs or shadows.
3. **Explicit Aesthetic Weights Prevent Generic AI Visuals:** Defining concrete design weights, `FilmTheme` palette tokens, and forbidden visual tropes stops dark-mode purple-gradient clichés from creeping into generated scenes.
4. **Genuine Screen Footage Beats Fabricated UI Mockups:** Authentic recordings—trimmed of dead spinner waits and honestly labeled where handoff steps stop—carry far higher credibility than synthetic mockups.
5. **Final Narration Must Drive Scene Timing:** Replacing scratch voice tracks with slower, warmer natural speech requires expanding scene hold durations cleanly rather than speeding up or pitch-shifting final narration.
6. **Always Rebuild Captions After Final Narration Arrives:** Reusing scratch-derived timings guarantees subtitle drift; re-run `align_captions.py` from final normalized audio and terminate every caption cleanly before transitions.
7. **Screen Highlights Must Share Camera & Cover Math:** Overlays mounted outside `ViewportFrame`'s camera wrapper drift during pans/zooms and ignore `objectFit="cover"` crops. Placing children inside a native `sourceWidth × sourceHeight` plane fixes zoom/pan alignment across all aspect ratios.
8. **Annotations Require Bounded Lifecycles & Scroll/Route Awareness:** Scan raw recordings with `--scan-motion` and `--roi` to find route settlement times and scroll shifts; slice clips cleanly around static windows and keep highlights concise (~1.0–1.7s) with explicit entrances and exits.
9. **Live Mic Captures Often Exceed Narration Loudness:** Desktop mic tracks frequently measure `5–7 LU` louder than raw TTS. Normalize VO linearly (`-16.0 LUFS`), measure live clips separately, and keep background music `16–20 LU` below speech during narration.
10. **Sampled Frames Miss Temporal Bugs:** Inspect boundaries around `before entrance`, `first frame`, `hold`, `exit`, and `post-exit` so transient overlaps, clipped bullets, or late route transitions never reach final export.
11. **Defensive Tooling Beats Environment Assumptions:** Remotion's bundled FFmpeg builds omit several filters (`afade`, `fps`, `showinfo`, `blackdetect`, `lavfi`, `wrapped_avframe`). Using pure-Python WAV micro-fades, `ffprobe` packet PTS + `image2pipe` PNG streams, and `-f wav` PCM scans makes tooling resilient everywhere.
12. **Right-Sized Production Modes Save Deadlines:** Express mode cuts redundant documentation cleanly on urgent sprints, whereas Standard/Premium protect creative direction through rough animatics and multi-pass QA.
