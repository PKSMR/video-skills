# Creative Critique & Targeted Revision Intelligence

## Purpose
Evaluate actual rendered video outputs with disciplined, evidence-based creative critique and execute minimal, dependency-aware revisions that fix root causes while preserving approved work.

## Activation Conditions
Load whenever reviewing a draft cut, responding to user feedback, diagnosing why a technically clean render feels weak, or planning a targeted revision.

## Required Inputs
- Actual rendered output artifacts (contact sheet, boundary/midpoint full-res stills, technical QA JSON, and audio telemetry or human listening notes).
- Original creative brief, Claim-Evidence Registry, and project-local Creative Production Memory (`creative_memory` in `film.project.json` or project notes).

## Decision Framework

### 1. Epistemic Honesty Before Critique
- **Inspect Actual Outputs First:** Never critique an unrendered script as if it were rendered footage, and never claim to have watched continuous motion or heard audio unless that modality was actually inspected.
- **Separate Three Distinct Tiers:**
  1. **Objective Technical / Factual Defects** (must fix): broken sync, 1-frame flashes, clipped audio, unreadable/colliding text, off-center alignment bugs, unverified or forbidden claims, missing license attributions.
  2. **Structural Creative Weaknesses** (high-value fixes): unclear narrative spine, stagnant dead holds where momentum is needed, unreadable dense UI, mismatched tone vs brief, audio burying dialogue or lacking dynamic contrast.
  3. **Subjective Aesthetic Preferences** (confirm with user or follow brief): warmer vs cooler palette, serif vs grotesque display font, music genre preference, calm vs brisk voice energy.
- **No Fabricated Quality Scores:** Never invent arbitrary numerical creative ratings (e.g., *"Creative Score: 8.7/10"*). Describe strengths, specific defects, and concrete evidence plainly.

### 2. Twelve-Dimension Creative Critique Rubric
Evaluate only the dimensions relevant to the brief (marking uninspected modalities explicitly):
1. **Brief Adherence** (audience, goal, platform, duration cap)
2. **Narrative Clarity** (is the thesis / ABT / transformation legible without explanation?)
3. **Originality** (earned domain visual metaphor vs generic AI/template tropes)
4. **Composition** (framing, focal hierarchy, balance, safe-area clearance)
5. **Typography** (legibility, contrast, widow avoidance, reading-time adequacy)
6. **Visual Continuity** (eye-trace, polarity transitions, zero 1-frame flashes)
7. **Motion Quality** (motivated easing, weight, intentional stillness vs stagnation)
8. **Editorial Rhythm** (shot pacing aligned with genre and emotional arc)
9. **Sound Design** (intelligibility, dynamic contrast, strategic silence, sync — note telemetry vs actual listening honestly)
10. **Accessibility** (caption readability CPS/line limits, contrast, flash heuristic hygiene)
11. **Emotional or Intellectual Impact** (does the opening hook and closing seal land?)
12. **Factual & Licensing Integrity** (100% verified claims, honest synthetic/conceptual labels, complete attributions)

### 3. Mandatory 7-Part Critique Format (For Every Actionable Finding)
Every proposed critique item MUST specify all seven fields before editing code or regenerating assets:
1. **Specific Problem:** Concrete visual, temporal, narrative, or audio flaw.
2. **Available Evidence:** Exact frame number, PNG path, timestamp, QA metric, or user quote.
3. **Why It Matters:** Impact on comprehension, trust, rhythm, or brief alignment.
4. **Affected Scene / Dependency:** Exact `scene_id`, asset, transition overlap window, or global audio track.
5. **Proposed Correction:** Smallest targeted change that resolves the root cause.
6. **Verification Method:** Exact still frames, pixel/audio check, or listening test proving the fix worked.
7. **Approved Work Preserved:** Explicit list of unaffected scenes/approvals/artifacts that must NOT be altered.

### 4. Bounded Targeted Revision Strategy
- **Never regenerate an entire film when a targeted revision suffices.**
- **When `video_skills` runtime is available:**
  1. Update only the affected scene/asset in `ProjectStore` (`video_skills/state.py`).
  2. Check `evaluate_approval_status()` to confirm **only** affected targets became `stale_dependencies_changed` while unaffected approved scenes remain `valid`.
  3. Re-render **transition-bounded dirty segments** (including adjacent overlap frames so cross-scene transitions remain seamless) while reusing SHA-256-verified cached segments (`LocalArtifactCache`) for unaffected ranges.
  4. Mux continuous global audio in a single uninterrupted pass (`-c:v copy` video concat + AAC audio) to guarantee zero audio splice seams.
- **When running without `video_skills`:** Still preserve prior milestone cuts in separate versioned output directories before editing, isolate changes to the target scene/component, and re-verify adjacent transition boundaries.
- **Bounded Repair Limit:** Halt and consult the user rather than looping endlessly if two targeted repair passes fail to resolve a structural brief mismatch (e.g., whole-film runtime or concept overhaul needed).

### 5. Concise 10-Step Agent Critique Protocol & Genre-Weighted Priorities
When reviewing any real rendered artifact, follow this exact sequence — never issue generic advice (*"make it more cinematic"*, *"add more motion"*, *"improve typography"*), and do not invent flaws when a film already serves its brief:
1. Read the current creative brief.
2. Identify the intended audience and emotional/intellectual outcome.
3. Inspect the actual rendered artifact (record explicitly which frames/audio were observed vs uninspected).
4. Name what is already working and must be preserved.
5. Identify the highest-impact weaknesses.
6. Cite concrete timestamps, frame indices, or visual/audio evidence.
7. Separate objective technical defects from subjective creative preferences.
8. Propose targeted, minimal changes (never broad destructive rewrites).
9. Explain specifically why each change improves communication or craft.
10. Confirm successful creative decisions and approved artifacts remain untouched.

| Genre | Primary Creative Priorities |
|---|---|
| Product Launch | Clarity, differentiation, coherent visual identity |
| Documentary | Authenticity, narrative continuity, emotional truth |
| Technical Explainer | Comprehension, pacing for reading time, verified evidence |
| Music-Led Film | Audiovisual rhythm, visual expression, atmosphere & dynamic contrast |
| Social Advertisement | Audience relevance, rapid legible framing, concise communication |
| Brand Film | Emotional identity, tonal discipline, visual cohesion |

## Concrete Techniques
- **Before/After Frame Pairing & Energy Diagnostics:** Extract the exact same milestone frames before and after a targeted revision (`draft_v1_f300.png` vs `final_v2_f300.png`) and pair contact sheets with diagnostic motion/audio telemetry (shot duration distribution, global vs local pixel change, audio onset density, voice pause ratio, dynamic range) strictly to catch blind spots like *"Animated Presentation Syndrome"* (`> 85%` near-static frames on an energetic brief or `1–2` unchanged shot scales across 30+ s). **Never combine these diagnostics into a fake "cinematic energy score" or optimize toward maximum motion, cut frequency, or loudness.**
- **Recording Revision Rationale:** Log every accepted critique and rejected alternative into `creative_memory.revision_rationale` / `feedback_history` so subsequent turns respect user decisions.
- **Overhaul vs. Targeted Edit Gate:** If a technically clean cut fails structurally across most scenes (e.g., wrong narrative focus, `> 30%` unintended static holds across the whole film, or flat uninspired music), preserve the passing cut as a fallback, diagnose root causes explicitly, and seek user alignment before a full structural rebuild.

## Counterexamples
- *Bad:* "Overall quality is 8.5/10; let's regenerate all 6 scenes from scratch to make it punchier." (Fabricated score, vague diagnosis, destroys approved work.)
- *Bad:* Editing Scene 2 and re-rendering only Scene 2's interior `[195, 420)` without re-rendering overlapping transitions `[180, 195)` and `[420, 435)`, causing jarring visual pops at both cuts.
- *Bad:* Claiming "audio sounds warm and balanced" based solely on `-15.5 LUFS` telemetry without actually listening.
- *Bad:* Assuming `verify_render.py` `ok: true` or `-16 LUFS` compliance guarantees a defect-free film—automated encode/loudness/flash checks never detect buried narration (`0` to `-4 dB` active-speech DMR masked by dense BGM), overlapping UI rows, clipped card borders, orphan caption wraps, caption-to-visual label lags, or uncalibrated chart scales (`Lie Factor != 1`). Always check isolated-stem Dialogue-to-Music Ratio (`+8 to +12 dB` target on narrated films) and listen to decoded post-AAC playback.

## Failure Modes
- Overwriting a working fallback build during late deadline revisions.
- Silently invalidating or breaking an adjacent scene's transition overlap during selective re-render.
- Treating a user's contradiction of an earlier aesthetic preference as an error instead of updating `creative_memory` cleanly.

## Verification Approach
Verify every critique includes all 7 parts, confirm `evaluate_approval_status()` preserves unaffected approved scenes, inspect before/after target stills + adjacent transition frames, and confirm human approval stays explicitly `PENDING` until the user reviews the final output.

## Relevant Examples
- **VERNIER *(repo-level example `examples/vertical-slice-vernier/`)*:** Draft 1 visual inspection found 3 specific Scene 02 defects (off-center caliper badge at `x=345`, widow wrap in `30000/1001` card, `6.5 s` post-lock static hold) → fixed strictly in `Scene02Rational.tsx` (`revised_v2`) → preserved `seg_01_clean` and `seg_03_04_clean` via cache (`2` hits, `1` miss; `2.306×` faster than clean full render; `max MAD 0.1555/255` across `720/720` frames).

## Source References
- Runtime modules: `video_skills/quality.py` (layered diagnostic QA & approval evaluation), `video_skills/temporal_qa.py` (local visual-field luminance/flash diagnostics), `video_skills/repair.py` (bounded allowlisted repairs), and repo-level `examples/vertical-slice-vernier/` (transition-bounded selective revision proof).
- `references/lessons-learned.md`: Lessons 13, 22, H-01, H-08, H-09.
