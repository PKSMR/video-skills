# Production Storyboard — `<PROJECT_NAME>`

- **Composition:** `<COMPOSITION_ID>` (`<WIDTH> × <HEIGHT>`, `<FPS> fps`)
- **Primary Driver & Energy Profile:** `<narration_led | music_led | visual_led | live_demo_led | documentary_ambient | muted_first>` / `<ENERGY PROFILE(S)>`
- **Exact Total Duration:** `<TOTAL_SECONDS>s` (`<TOTAL_FRAMES>` frames)
- **Transition Overlap Rule:** Account for every transition overlap (`sum(sceneFrames) - sum(overlapFrames) === totalFrames`; half-open `[start, end)` intervals in `video_skills/timing.py`).

---

## Scene Timing Summary (Adapt Scene Count to Brief — Never Force Fixed Templates)

| # | Scene ID | Title | Start (`s`) | Duration (`s` / `f`) | Shot Scale Progression | Source Assets / Media | Transition Out |
|---|---|---|---:|---:|---|---|---|
| 01 | `scene_01` | `<ACT_OR_BEAT_TITLE>` | `0.00` | `<DUR_S>s` (`<F>f`) | `<e.g. Extreme Macro -> Medium>` | `<Footage / Procedural / 3D / Typography>` | `<Cut / Match-Cut / Whip / J-Cut>` (`<O>f`) |
| 02 | `scene_02` | `<ACT_OR_BEAT_TITLE>` | `<T2>` | `<DUR_S>s` (`<F>f`) | `<e.g. Close-Up -> Wide>` | `<...>` | `<...>` (`<O>f`) |
| .. | `scene_NN` | `<RESOLUTION / CLOSE>` | `<TN>` | `<DUR_S>s` (`<F>f`) | `<e.g. Hero Pullback -> Hold>` | `<...>` | Hold / Resolve |

---

## Per-Scene Shot & Beat Breakdown *(Pair with `audiovisual-beat-sheet-template.md`)*

### Scene `NN` — `<TITLE>` (`<DUR_S>s`, `<F>f`)
- **Narrative / Emotional Goal:** `<WHAT SHIFTS IN VIEWER UNDERSTANDING OR FEELING>`
- **Voice / Narration *(optional — write `none` for music-led/visual-led/silent films)*:** `"<LINE>"` (duration: `<VO_S>s`, breathing pad: `<PAD_S>s`)
- **Visual Beats (Relative `0.0s` -> `<DUR_S>s`):**
  - `0.0s–<T1>s`: `<SHOT SCALE + SINGLE FOCAL ANCHOR + PHYSICAL MOTION>`
  - `<T1>s–<END>s`: `<DEVELOPMENT / CAMERA MOVE / SETTLE>`
- **Live Footage / UI Tracking *(only if live capture used)*:** `<clip.mp4>`, `trimBeforeSeconds=<START_S>`, `playbackRate=<RATE>`, native `(sourceWidth × sourceHeight)` coordinates from `inspect_media.py --grid`
- **Music & Material Foley Cues:** `<MUSICAL SECTION CHANGE, RISER/BREAK, MATERIAL SFX, J/L-CUT>`
- **Claim-Evidence Check *(if factual claims appear)*:** `<EXACT VERIFIED SOURCE OR SYNTHETIC/ILLUSTRATIVE DISCLOSURE>`
