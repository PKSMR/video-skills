# Production Storyboard — `<PROJECT_NAME>`

- **Composition:** `<COMPOSITION_ID>` (`<WIDTH> × <HEIGHT>`, `<FPS> fps`)
- **Estimated Total Duration:** `<TOTAL_SECONDS>s` (`<TOTAL_FRAMES>` frames)
- **Transition Overlap Rule:** Account for every `<TransitionSeries>` overlap frame (`sum(sceneFrames) - sum(overlapFrames) === totalFrames`) before locking timing.

---

## Scene Timing Summary

| # | Scene ID | Title | Start (`s`) | Duration (`s` / `f`) | Source Assets / Recordings | Transition Out |
|---|---|---|---:|---:|---|---|
| 01 | `Scene01_Hook` | `<OPENING_HOOK_TITLE>` | `0.00` | `<DUR_S>s` (`<F>f`) | Vector / Motion Graphics | `<CrossFade / Wipe / Cut>` (`<O>f`) |
| 02 | `Scene02_Problem` | `<PROBLEM_FRICTION_TITLE>` | `<T2>` | `<DUR_S>s` (`<F>f`) | Illustrations + Typography | `<CrossFade / Wipe / Cut>` (`<O>f`) |
| 03 | `Scene03_Turn` | `<PRODUCT_SHIFT_TITLE>` | `<T3>` | `<DUR_S>s` (`<F>f`) | `<rec01>` or UI Demo | `<CrossFade / Wipe / Cut>` (`<O>f`) |
| 04 | `Scene04_DeepDive` | `<CORE_MECHANISM_TITLE>` | `<T4>` | `<DUR_S>s` (`<F>f`) | `<rec02>` + Annotations | `<CrossFade / Wipe / Cut>` (`<O>f`) |
| 05 | `Scene05_Trust` | `<SAFETY_VERIFICATION_TITLE>` | `<T5>` | `<DUR_S>s` (`<F>f`) | `<rec03>` + Callout | `<CrossFade / Wipe / Cut>` (`<O>f`) |
| 06 | `Scene06_Proof` | `<PROOF_OUTCOME_TITLE>` | `<T6>` | `<DUR_S>s` (`<F>f`) | `<rec04>` + `<SourceMagnifier>` | `<CrossFade / Wipe / Cut>` (`<O>f`) |
| 07 | `Scene07_Close` | `<BRAND_TAKEAWAY_TITLE>` | `<T7>` | `<DUR_S>s` (`<F>f`) | Brand Lockup + Architecture | Fade / Hold |

---

## Per-Scene Beat Sheet

### Scene 01 — `<OPENING_HOOK_TITLE>` (`<DUR_S>s`, `<F>f`)
- **Narrative Goal:** `<WHAT_THE_VIEWER_FEELS_OR_LEARNS_IN_THE_FIRST_3_SECONDS>`
- **Narration (`vo_01`):** `"<LINE>"` (VO duration: `<VO_S>s`, tail buffer: `<TAIL_S>s`)
- **Visual Beats (Relative `0s` -> `<DUR_S>s`):**
  - `0.0s–1.5s`: `<ENTRANCE_ANIMATION>`
  - `1.5s–<END>s`: `<HERO_MOTION_AND_CAPTION_SYNC>`
- **Camera / Framing:** `<STATIC | SLOW_PUSH | PAN>`
- **SFX / Music Cue:** `<MUSIC_ENTRY + SFX_CUES>`

### Scene 02..N — Repeat per Scene
- **Narrative Goal:** `<GOAL>`
- **Narration (`vo_XX`):** `"<LINE>"` (measured VO duration `<VO_S>s`, + pre/post breathing room `<PAD_S>s`)
- **Footage Slice (if live recording):** `<recXX.mp4>`, `trimBeforeSeconds=<START_S>`, `playbackRate=<RATE>`, `sourceWidth=<SRC_W>`, `sourceHeight=<SRC_H>`
- **Tracked Annotations / Magnifier:** Native source-pixel coordinates `(x, y, width, height)` inside `(sourceWidth × sourceHeight)` measured from `inspect_media.py --grid` at `<T_SAMPLE>s` (`startFrame` -> `endFrame`, `~1.0–1.7s` visibility window)
- **Honest Claim Check:** `<WHICH_EXACT_BEHAVIOR_ON_SCREEN_BACKS_THIS_LINE?>`
