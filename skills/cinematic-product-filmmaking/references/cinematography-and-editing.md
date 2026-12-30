# Cinematography, Motion Choreography & Editorial Rhythm

## Purpose
Provide actionable visual grammar, cinematographic framing, data/UI staging, motion choreography, and temporal editing frameworks grounded in human perception rather than fixed aesthetic rules.

## Activation Conditions
Load when designing shot plans, framing compositions, camera/UI staging, data visualizations, motion timing, scene transitions, or diagnosing pacing and stillness issues.

## Required Inputs
- Chosen creative direction and narrative structure (`references/creative-direction.md`).
- Target aspect ratio (`16:9`, `9:16`, `1:1`), FPS, available live footage/assets, and audience reading complexity.

## Decision Framework

### 1. Visual Intensity via Contrast vs. Affinity (Bruce Block)
Control visual energy deliberately across seven visual components (*Space, Line, Shape, Tone, Color, Movement, Rhythm*):
- **Increase Contrast** (high tonal difference, bold scale shift, brisk directional motion) to **raise visual intensity** at hooks, turning points, and proofs.
- **Increase Affinity** (calm tonal range, steady camera, generous negative space) to **lower visual intensity** during complex explanations, comprehension beats, and closing seals.
- **Rejection of Fake Cinema Tropes:** Cinematic authority does **not** require film grain, 2.39:1 letterboxing, shallow depth of field, dark backgrounds, or artificial camera shake. Use those devices only when motivated by story or medium.

### 2. Cinematography, Shot Variety & Composition Grammar (Bordwell & Thompson / Müller-Brockmann)
- **Shot-Scale & Perspective Variety:** Never lock an entire 24–48 s film to one static framing. Deliberately contrast **Wide establishing**, **Medium**, **Close-Up**, **Extreme Macro / Material Detail**, **Alternate Angle / Top-Down**, **Reveal**, and **Hero Pullback** compositions so cuts carry genuine spatial progression. For procedural 2D graphics, achieve cinematic variety through framing, scale shifts, 2.5D parallax layers, perspective warps, and depth-of-field blur—without falsely claiming physically simulated 3D raytracing.
- **Screen-Recording & UI Composition:**
  - **Never force fake 3D camera wobble or restless zooming onto flat software UI.** Flat UI communicates best through motivated anchored pushes (`1.00 → 1.12–1.35` onto the culprit row or metric), clean `ViewportFrame` framing, directional whip-pans between related panels, or mathematical micro-crops (`SourceMagnifier`).
  - Crop OS/browser clutter (`16 px` scrollbars, download toasts, desktop notifications) and keep every interactive element readable at target delivery resolution (`1080p` desktop or `360px`-wide mobile phone).
- **Data & Scientific Visualization Integrity (Tufte):**
  - Maximize **data-ink ratio** (strip heavy boxes, redundant gridlines, gratuitous 3D extrusions on 2D metrics).
  - Enforce **Graphical Integrity (`Lie Factor ≈ 1.0`)**: proportional bar/area scaling, honest zero baselines or explicit axis-break labels, direct curve/bar labels over scattered legends, and **small multiples** for side-by-side comparisons.
- **Performing Typography, Color & Safe Areas (BT.709 / APCA / Bringhurst):**
  - Treat typography as a performing visual element: use deliberate word emphasis, hierarchical reveals, rhythmic entrances synced to vocal/musical accents, expressive scale contrast, and controlled negative space—without animating every word independently for no reason.
  - Pair perceptual contrast (font weight + size + polarity) with `yuv420p` reality: avoid thin saturated red/blue text over contrasting backgrounds (4:2:0 chroma subsampling causes edge bleed).
  - Respect title/action safe margins via `getSafeArea(width, height)` (`designTokens.ts`) so captions, lower thirds, and mobile platform chrome never collide.
  - **Camera-HUD Decoupling & Tilted Canvas Overscan:** Render screen-space headlines, badges, and captions in a separate non-camera HUD layer above virtual camera zooms/pans/tilts so text never slides off-frame; whenever tilting or rotating a background canvas, overscan it (`>= 1.15×`) so rotated corners never expose bare background seams.
  - Eliminate typographic widows and preserve generous functional negative space on dense technical frames (contextual starting range `~30–35%` for editorial/technical layouts; denser collages or full-bleed photography intentionally differ).

### 3. Advanced Motion Choreography (Disney Principles & Physical Weight)
Move beyond repetitive linear fades and sliding cards:
- **Staging & Hierarchy:** Only **one primary focal event** leads at a time; secondary elements follow through (`60–220 ms` overlapping stagger) so momentum reads clearly.
- **Anticipation, Release & Overshoot:** Give major movements physical weight—a brief counter-movement or compression (`3–6` frames) before launch, brisk acceleration into the move, and a controlled damped overshoot/settle appropriate to the material (tight detent spring for machined aluminum/software UI; fuller elastic bounce for playful paper cards; calm deceleration for documentary diagrams).
- **Momentum Transfer & Graphic Transformations:** Chain motion across cuts via **match-action edits**, **shape morphing**, **directional mask reveals**, **parallax depth planes**, and **motivated camera push-ins/pullbacks**—every motion must communicate causality, energy, or attention rather than filling dead pixels.

### 4. Editorial Rhythm & Temporal Intelligence (Murch Rule of Six)
When choosing a cut point, prioritize: **1. Emotion → 2. Story → 3. Rhythm → 4. Eye-Trace → 5. 2D Screen Plane → 6. 3D Space.**
- **Varied Editorial Cadence (No Uniform Slide Blocks):** Avoid identical `6.0 s / 6.0 s / 6.0 s` scene blocks and identical fade transitions between every scene. Shape rhythm through strong opening hooks, contrast between wide/macro shot scales, acceleration toward climaxes, deliberate pauses/breaths, J-cuts (audio precedes cut), L-cuts (audio bridges past cut), visual callbacks, and clear endings.
- **No Universal Shot-Duration Law:** Shot duration is governed by **viewer reading time + visual complexity + emotional intent**, never an arbitrary mandatory cut frequency:
  - *Reading Time Floor:* Allow roughly `~0.35–0.45 s` per word for on-screen supers (plus `~0.5–1.0 s` orientation time for charts or unfamiliar UI states).
  - *Energetic Launch / Music-Driven Builds:* Meaningful visual events or shot changes often accelerate (`0.5–2.5 s`) into climaxes, contrasted with breathing holds.
  - *Complex UI Proofs / Documentaries / Calm Closings:* Hold deliberately (`3.5–8.0+ s`) while motivated local motion (animated water percolation, optical traces, subtle camera drift) keeps the frame alive.
- **Motivated Transitions & Flash Safety:** Every cut, wipe, directional whip, optical shutter, or match-cut must carry spatial, causal, or tonal logic. Avoid random glitch effects, meaningless floating particles, or visual overstimulation. Keep outer opaque scene backdrops solid (`opacity: 1`) across transitions to prevent 1-frame dark/white flashes.
- **Exact Timeline Coupling (When `video_skills` Available):** Express scene durations, beat windows, and transition overlaps via `RationalTime` half-open intervals `[start, end)` (`video_skills/timing.py`) so frame counts, audio samples (`48 kHz`), and selective render ranges never drift.

## Case Study: Distinguishing Intentional Stillness From Stagnant Motion (VERNIER WP01.5)
During the 24.000 s **VERNIER** vertical-slice production, `verify_render.py --check-pacing` flagged a `72.9%` low-motion hold ratio (`4` holds `>= 2.0 s`). Visual inspection of actual rendered frames revealed two completely different phenomena hidden inside the same metric:
1. **Stagnant Motion (Genuine Weakness — Act II, `7.5–14.0 s`):** After the brass caliper locked at `7.5 s`, the drafting plate froze completely for `6.5 s` with nothing advancing the viewer's eye. **Fix:** Added a motivated emerald optical vernier scan hairline and live `48 kHz` sample readout tracing the locked interval—directly reinforcing the scene's exact-timing thesis.
2. **Intentional Stillness (Strength — Act IV, `21.0–24.0 s`):** After the reticle converged on the `VERNIER` wordmark, holding calm stillness let the final visual and musical chord breathe. **Decision:** Preserved untouched.
- **Rule:** Never add decorative bounce, pulsing glows, or pointless particles merely to lower a static-hold diagnostic number. A moving element must communicate information, progress, or emotion.

## Concrete Techniques
- **Eye-Trace Continuity:** Place the focal target of Shot B near the exit focal point of Shot A (or match a horizontal horizon/axis line across the cut) so rapid transitions feel effortless.
- **Opening Hooks (`0–1.5 s`) & Closing Resolution:** Open on concrete physical/visual stakes or an unmistakable visual paradox (avoid slow "Welcome to X" title slides). Close by visually resolving the opening tension (e.g., drifting phase dial → converged locked reticle).
- **Remotion Execution Details:** When implementing in Remotion, pair this creative framework with `references/motion-techniques.md` and `references/cpu-windows-optimization.md`.

## Counterexamples
- *Bad:* Applying constant handheld camera shake and heavy film grain over a crisp SaaS invoicing screen recording to make it feel "cinematic."
- *Bad:* Adding random floating background orbs to beat a static-hold warning on a minimalist closing title card.
- *Bad:* Truncating a bar-chart Y-axis from `92%` to `96%` without disclosure to make a `3%` gain look `4×` taller (`Lie Factor >> 1`).

## Failure Modes
- Information overload: animating 4 cards, a waveform, and captions simultaneously (violates Mayer coherence & single-focal staging).
- Unreadable 4:2:0 chroma-bleeding small red/blue labels or text hidden beneath mobile UI overlays.
- 1-frame dark/white flashes on transitions due to animating outer container opacity from `0`.

## Verification Approach
Inspect rendered contact sheets plus entrance/midpoint/transition/exit full-res stills (`read_file`), cross-check with `verify_render.py --check-flashes --check-pacing` (strictly as diagnostic telemetry, never as a creative score), and confirm every text super passes reading-time and safe-area checks. Specifically inspect full-res frames for: (a) articulated object/hinge kinematics matching the silhouette geometry, (b) calibrated axes/scales across paired before/after charts (explicitly labeling log scales), (c) text-box right-edge clearance and baseline alignment on vertical `9:16` (`360px` phone-width mental model), and (d) caption flips synchronized to on-screen state labels with clean clearance before closing title seals.

## Relevant Examples
- **Precision music-led case study *(repo-level example `examples/vertical-slice-vernier/`)*:** Demonstrates dark→light→dark polarity contrast, motivated `clipPath` optical-shutter/curtain/iris transitions (`0` flashes), and honest stillness-vs-stagnation triage.

## Source References
- Primary references: Richard E. Mayer (*Cognitive Theory of Multimedia Learning*), Walter Murch (*In the Blink of an Eye*), Frank Thomas & Ollie Johnston (*The Illusion of Life*), Bruce Block (*The Visual Story*), David Bordwell & Kristin Thompson (*Film Art*), Edward Tufte (*The Visual Display of Quantitative Information*), Josef Müller-Brockmann (*Grid Systems*), Robert Bringhurst (*The Elements of Typographic Style*), and ITU-R BT.709 / APCA contrast guidance.
- `references/lessons-learned.md`: Lessons 2, 7, 13, 14, H-01, H-08.
