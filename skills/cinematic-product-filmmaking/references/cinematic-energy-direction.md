# Cinematic Energy Direction, Beat-Driven Planning & Audiovisual Integration

## Purpose
Prevent technically clean videos from feeling like static animated slide decks by directing **cross-dimensional energy, shot-level audiovisual beats, and synchronized production order**—adapting naturally from quiet intimate films to bold high-impact campaigns without mistaking speed, loudness, or visual chaos for cinematic energy.

## Activation Conditions
Load when planning a film's pacing, emotional arc, shot-level beat sheet, or audiovisual production order, or when diagnosing why a well-designed film still feels flat, restrained, or disconnected between picture and sound. Skip for narrow technical utility commands or minor single-caption edits.

## Required Inputs
- Creative brief (audience, communication objective, platform, duration, tone/stakes).
- Chosen visual direction (`references/creative-direction.md`) and available assets/audio providers.

## Decision Framework

### 1. The Nine Dimensions of Cinematic Energy & the Contrast Law
Direct every film as an intentional interplay across nine distinct energy dimensions:
1. **Emotional energy** (tension, curiosity, intimacy, awe, urgency, relief)
2. **Narrative energy** (hook, escalation, turn, revelation, payoff)
3. **Visual energy** (shot scale shifts, lighting contrast, camera velocity, graphic transformation)
4. **Musical energy** (groove, harmonic tension, arrangement density, risers, drops, resolution)
5. **Vocal energy** (conversational conviction, cadence contrast, emphasis, purposeful silence)
6. **Rhythmic energy** (editorial cut cadence, off-beat accents, anticipation-and-release phrasing)
7. **Information density** (cognitive load of on-screen text, charts, UI, or spoken concepts)
8. **Sound design energy** (weighted Foley transients, spatial textures, negative space)
9. **Audience attention** (single clear focal anchor per beat)

**The Contrast & Hierarchy Law:** Never peak all nine dimensions simultaneously. Constant maximum speed, loudness, and animation density produces fatigue, not cinema.
- A quiet, low-density beat amplifies the subsequent reveal far more than relentless noise.
- A visual hold or wide breath allows a musical phrase or emotional chord to take the lead.
- A sudden reduction in music (strip-back or reverb-tail brake) gives a spoken revelation immediate authority.
- High-information technical proof beats require lower visual/musical clutter so comprehension stays effortless.

### 2. Nine Creative Energy Profiles (Allow Hybrids & Progression)
Select a profile—or a multi-act progression across profiles—that matches the brief. **Never impose high-energy commercial conventions onto contemplative documentaries, calm tutorials, or quiet emotional pieces.**

| Profile | Core Feel & Contrast Strategy | Typical Editorial & Sonic Signature |
|---|---|---|
| **1. Quiet & Intimate** | Micro-details, acoustic breath, spacious pacing | Long tactile holds, close textures, sparse acoustic motifs, generous room tone |
| **2. Premium & Confident** | Sculptural poise, macro-to-wide reveals, assured momentum | Anticipation-and-release choreography, evolving minimalist groove, weighted mechanical Foley |
| **3. Curious & Exploratory** | Discovery momentum, guided eye-trace, visual questions | Vertical/spatial camera dives, revealing diagrams, expressive conversational narration, organic percussion |
| **4. Intelligent & Precise** | Urgent clarity, cause-and-effect lock-ons, zero fluff | Dynamic UI reframing/close-ups, driving controlled electronic pulse, crisp discovery drops |
| **5. Playful & Expressive** | Tactile bounce, witty timing, visual delight | Spring overshoot, hand-crafted transforms, rhythmic acoustic grooves, lively Foley accents |
| **6. Urgent & Dramatic** | High stakes, escalating compression, sharp turns | Accelerating shot cadence, rising tension beds, stark tonal shifts, decisive breaks |
| **7. Bold & High-Impact** | Strong graphic contrast, punchy payoffs, memorable hooks | Full-frame typographic statements, kinetic whip/match-cuts, impactful bass/transient hits |
| **8. Experimental & Music-Driven** | Pure audiovisual choreography led by composition | Music-first structure, syncopated shape morphs, visual counterpoint, architectural silence brakes |
| **9. Epic & Emotionally Expansive** | Scale progression from intimate detail to vast payoff | Broad spatial pullbacks, swelling orchestral/hybrid arrangements, sustained emotional resolution |

### 3. Beat-Driven Shot Planning (Replace Slide-Per-Scene Thinking)
A `6 s` scene is **not** six seconds of one static layout with minor element fades. Retain the canonical `FilmProject` scene model (`video_skills/schema.py`, optional advisory `SceneSpec.beats` and `SceneSpec.energy_profile`) while planning each scene through an **Audiovisual Beat Sheet** (`assets/templates/audiovisual-beat-sheet-template.md`) before rendering:

For every meaningful beat, specify:
- **Timing (`[start, end)` exact rational time)** — varied durations driven by emotion and reading time, never uniform `4.0 s / 4.0 s / 4.0 s` blocks.
- **Narrative purpose & target feeling** — what shifts in the viewer's understanding or emotion.
- **Shot scale & perspective** — *Wide establishing*, *Medium*, *Close-Up*, *Extreme Macro detail*, *Alternate angle*, *Subjective view*, or *Pullback reveal*.
- **Visual focus & physical motion behavior** — single attention anchor; anticipation, trajectory, deceleration/settle, camera move, or motivated stillness.
- **Voice intention** — spoken emphasis, speed/cadence shift, or deliberate voice-free breath (`none`).
- **Musical behavior** — section role (*Hook / Establishment / Development / Build / Break / Climax / Resolution*), groove/instrumentation change.
- **Sound effects** — specific material Foley or transitional bridge (never generic click spam).
- **Bridge to adjacent beats** — match-cut, whip-pan, mask reveal, J-cut (audio leads cut), or L-cut (audio carries across cut).

### 4. Choose the Right Audiovisual Production Order
Stop defaulting to "render silent visuals first, slap music/VO on afterward." Choose the primary driver from the brief:
- **Music-First:** Best for rhythmically choreographed motion design, experimental films, and brand montages. Compose/lock the full multi-section score and extract exact bar/onset timestamps *before* keyframing visual transformations.
- **Narration-First:** Best for documentary, educational, and story-driven explainers. Lock conversational voice takes and natural breathing pauses first so visuals never rush or crowd speech—and reduce narration density whenever visuals can carry a concept alone.
- **Visual-Action-First:** Best for hardware choreography and live software demos where physical kinematics or real UI events govern timing; lock key visual hit-frames, then spot music accents and weighted Foley tightly to those exact frames.
- **Sound-Design-First:** Best for tactile sensory pieces or suspense openers where physical/environmental audio defines the spatial world before imagery enters.
- **Integrated Iterative:** Best for complex multi-element launch films—draft the beat sheet together, build a synchronized rough cut (audio + low-res/preview motion), critique both picture and sound together, then refine in one substantive pass.

## Concrete Techniques
- **Perceptual Binding & Anticipation Timing:** Place sharp visual impacts within `±1` frame of primary SFX/musical transients for tight perceptual binding; give major reveals a `2–4` frame visual anticipation cue (pullback, compression, light swell) or J-cut audio lead-in (`0.15–0.40 s`) so cuts feel propelled rather than abrupt.
- **Off-Beat & Counterpoint Choreography:** Do not snap every motion to quarter-note beats (which feels mechanical). Combine on-beat structural hits with off-beat secondary follow-through, delayed typographic resolutions, and moments where picture slows while music accelerates (or vice versa).
- **Diagnosing "Animated Presentation Syndrome":** If a film has `> 80%` near-static frames across an energetic brief, only `1–2` shot scales across 24–48 s, identical transitions between acts, or non-stop voiceover with zero breaths, fix the **beat sheet and shot plan**—never just crank speed or volume.

## Counterexamples
- *Bad:* Cranking BPM to 150, adding rapid glitch cuts every 0.4 s, and compressing audio to `-10 LUFS` on a calm architectural hardware film to "add energy."
- *Bad:* Designing a 36-second technical film as four 9-second full-screen dashboard slides with identical fade-ins and monotonous narration.
- *Bad:* Forcing 10 tightly packed spoken captions into 44 seconds of a 48-second science film when 6–7 breathing beats let the animated cross-sections tell part of the story visually.

## Failure Modes
- Creating a competing timeline schema instead of storing lightweight optional `beats` / `energy_profile` metadata on canonical `SceneSpec` entries.
- Optimizing toward maximum pixel-change (`MAD`), cut frequency, or loudness as a fake "energy score"—destroying readability and intentional stillness.
- Ignoring platform readability (mobile `9:16` safe margins, reading time floors) during energetic typography choreography.

## Verification Approach
1. Review the Audiovisual Beat Sheet before full-res rendering to confirm varied shot scales, explicit energy contrast (builds + breaths), and clear audiovisual production order.
2. Pair rendered contact sheets / key action frames (`read_file`) with decoded post-AAC audio listening (`read_file(AudioOptions=...)` when available, or explicit `LISTENING_NOT_EXECUTED`).
3. Use diagnostic metrics (shot duration distribution, global vs local motion, audio onset distribution, dynamic range, delivered `ebur128` loudness) strictly to spot blind spots—never as an automated creative quality score.

## Relevant Examples (Generalized Genre Patterns)
- **Quiet & Intimate Brand Film (Profile 1):** Tactile macro material openings → unhurried daylight holds → sparse acoustic motif + generous acoustic breaths (zero hype cuts or forced voiceover).
- **Real Live-Captured Software Walkthrough (Profile 4):** Crisp problem hook → anchored zoom into authentic live UI (`ViewportFrame` + `SourceMagnifier`, cropped chrome) → brief discovery drop → verified real outcome proof.
- **Curious Scientific / Field Documentary (Profile 3):** Measured breathing narration + continuous spatial dive/cross-section + verified data/field plates + synchronized accessible captions.
- **Multilingual / Vertical Social Explainer (Profile 5 / 7, 9:16):** Muted-first mobile-safe kinetic hook (`getSafeArea`) + tactile visual transitions + localized caption typography (`dir="auto"`, `unicodeBidi="plaintext"`).
- **Bold Music-Driven Kinetic Piece (Profile 8):** Music-first multi-section groove + breakdown/reverb-tail silence brake + drop driving frame-exact shape morphs and match-cuts (zero narration).

## Source References
- Primary craft references: Walter Murch (*In the Blink of an Eye*, *Dense Clarity – Clear Density*), Bruce Block (*The Visual Story*), Frank Thomas & Ollie Johnston (*The Illusion of Life*), studio motion craft analyses (BUCK, ManvsMachine, Ordinary Folk, Giant Ant, Territory Studio, Tendril, FutureDeluxe, Vox visual journalism), and audiovisual perceptual binding literature.
- Companion guides: `references/cinematography-and-editing.md`, `references/audio-creative-direction.md`, `references/creative-critique-and-revision.md`.
