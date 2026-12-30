# Audio Creative Direction, Voice Casting, Music Supervision & Sound Design

## Purpose
Elevate film audio from a flat, technical afterthought to a full creative half of the film—guiding spotting sheets, expressive voice direction, genuinely musical scoring, intentional Foley, psychoacoustic mixing, and license-clean provider selection without mandating heavy model dependencies.

## Activation Conditions
Load whenever designing a film's sonic identity, writing a spotting sheet, casting or directing voiceover, composing/selecting music, designing Foley/ambience, choosing local audio models vs licensed assets, or diagnosing why a technically loud soundtrack still feels emotionally flat.

## Required Inputs
- Visual timeline / scene beat map with exact durations and emotional turning points.
- Film brief: emotional objective, audience, playback environment (laptop/mobile/theater/muted-feed), commercial vs research context, and user-provided audio assets (if any).
- Local hardware profile (`video_skills doctor`: CPU vs discrete GPU VRAM, disk space, optional local providers).

## Decision Framework

### 1. Audio Creative Direction & Spotting Plan (Before Generating a Single Note)
Answer nine questions before creating stems:
1. **Emotional objective** (intimate, analytical, awe-struck, kinetic, playful, solemn?)
2. **Narrative progression** (where does tension build, peak, pause, and resolve?)
3. **Dominant audio strategy** (`narration_led`, `music_led`, `visual_led`, `documentary_ambient`, `muted_first`) — never force narration onto a hardware/kinetic film, and never starve a complex scientific documentary of clear human/neural speech when narration genuinely helps.
4. **Audience & playback environment** (phone speakers need upper-mid clarity and mono-safe low end; studio/headphones reward stereo movement and subtle room air).
5. **Sonic identity** (specific timbral palette — e.g., *felt piano + brushed aluminum* vs *nylon guitar + cotton paper* — never interchangeable generic beds).
6. **Audio-visual relationship** (counterpoint, editorial audio-leads-cut anticipation `1–3` frames / `0.15–0.40 s` J-cut, or tight `±1` frame physical impact lock).
7. **Foreground hierarchy — Walter Murch's *Rule of Two-and-a-Half* & *Dense Clarity*:** Human cognition tracks at most **two primary foreground events** cleanly (plus a trace of a third); past that, competing sounds collapse into clutter. Keep *encoded* dialogue dead-center and clear, let *embodied* music carry emotion around it, and place *sonic-centaur* Foley strictly where physical motion motivates it.
8. **Strategic silence:** Plan explicit `0.4–1.2 s` acoustic breaths or hard rhythmic brakes (letting natural reverb tails decay rather than harsh digital dead-cuts) before decisive reveals.
9. **Spotting sheet:** Record exact `[start_s, end_s]` cue times for every voice phrase, musical movement change, Foley hit, and silence drop before rendering.

### 2. Expressive Voice Direction & Casting
- **Human Narration Is First-Class:** Always prioritize clean human-recorded voiceover when provided.
- **Direct the Performance, Not Just the Pronunciation:** Before synthesis, define (1) **speaker persona** (e.g., sharp systems engineer vs curious field naturalist vs calm documentary host), (2) **audience relationship** (peer-to-peer, guide-to-explorer), and (3) **emotional intention per phrase**. Write active, spoken, conversational lines—cut textbook exposition, vary sentence lengths (short punchy hooks paired with flowing explanations), leave deliberate pauses before revelations, and let visuals explain concepts independently when narration would otherwise suffocate the track.
- **Multi-Take Auditioning & Provider Selection:** Generate 2–3 targeted takes (varying phrasing, punctuation, or subtle speed `0.94–1.08×`) for hero hooks and payoffs rather than accepting the first synthesis blindly. Never use heavy pitch shifting, time stretching, or crushing compression to fake vocal acting.
  - **Kokoro-82M (`kokoro-onnx`, MIT wrapper; Apache-2.0 weights; transitive `GPL-3.0-or-later` `espeakng-loader`/`eSpeak NG` & `phonemizer-fork` runtime deps):** Best practical **CPU-fast** local TTS (`~0.45–0.65×` RTF on laptop CPUs, `~350 MB`; outputs `24 kHz`—always resample cleanly to `48 kHz`). Local audio synthesis uses Apache-2.0 weights, while **redistributing** a bundled Python/eSpeak NG runtime triggers `GPL-3.0` obligations. Supports distinct voice casting and continuous voice blending; shape energy through script rhythm, casting, punctuation, and pauses (never invent unsupported `[excited]`/`[whisper]` tags).
  - **GPU-Gated Expressive Models (`Chatterbox` MIT, `Orpheus` Llama-3B):** Stronger emotional exaggeration/conversational range when discrete GPU VRAM is available; impractical on CPU-only laptops. **Piper (MIT)** is ultra-lightweight for edge CPUs but noticeably flatter. **Microsoft VibeVoice** carries research-use restrictions—never assume commercial clearance or recover withdrawn models.
  - If only basic OS/robotic TTS is available, label it explicitly as **scratch narration**—never premium VO.
- **Complete Phrases + Zero-Overlap Timing:** Synthesize complete natural clauses (never disconnected words). Maintain explicit **pronunciation dictionaries** for domain terms (`p99 -> "P ninety-nine"`, `SQL -> "S Q L"`, `vadose -> "vay-dose"`, brand names). Never time-stretch speech aggressively (`> 1.10×`) to cram long sentences into short beats—**rewrite tighter phrasing** and enforce a hard non-overlap guard (`prev_end + 0.25..0.55 s <= next_start`) so dialogue breathes naturally.

### 3. Groove-Driven Musical Arrangement & Sourcing (Retire Flat Loops)
Treat music as a **living performance and dramatic arrangement**, never a static 4-bar chord pad:
- **Arrangement Architecture:** Build deliberate progression across applicable sections—*Hook → Establishment → Development → Build → Break → Climax → Resolution*—plus memorable sonic branding where appropriate. Change instrumentation, rhythmic density, bass movement, and register between acts so the listener feels forward momentum.
- **Groove & Expressive Performance (Especially for MIDI / SoundFont Scoring):**
  - Use **syncopated basslines, active percussion layers, rhythmic ghost notes, countermelodies, pre-transition fills, risers, and real breakdowns** (dropping drums/bass cleanly before a climax).
  - Apply **musical velocity shaping** (strong downbeats, ghosted off-beats, phrasing swells via `CC11` expression & `CC64` sustain) and **controlled micro-timing** (`±4–12 ms` pocket/swing on human instruments—never random jitter that breaks the groove).
- **Choose the Right Music Source for Hardware & Rights (`video_skills.audio_profiles.select_audio_provider`):**
  1. **User-Provided Music / Stems:** First-class priority; edit strictly on musical phrase/bar boundaries.
  2. **Verified Licensed Production Music (`CC0`, `CC-BY 4.0`, cleared commercial sync):** Prefer a great licensed studio track whenever it elevates the film more than bespoke MIDI, verifying sync/modification/redistribution/commercial rights separately per track.
  3. **Expressive Multi-Sampled SoundFont Scoring (`FluidSynth` LGPL-2.1 + MIT `MuseScore_General.sf2` / `GeneralUser GS` / `CC0` acoustic samples):** Ideal on CPU-only laptops for frame-exact bespoke arrangements synchronized to specific cuts, reveals, and Foley—paired with punchy layered percussion, stereo spatialization, and studio convolution reverb.
  4. **Local Neural Music Generation (`ACE-Step 1.5`, MIT code & weights):** High-fidelity `48 kHz` stereo scoring when discrete GPU VRAM `>= 4–8 GB` is available (`~7.5–8 GB` download); **impractical on CPU-only laptops**.
  5. **Deliberate Electronic / Hybrid Synthesis:** Pair analog-modeled kicks/snares/sub-bass glides/sidechain-pumped synths with acoustic instruments for modern kinetic and tech scores.
- **Emotional Energy Map:** Plot intensity (`0–10`) per beat so music transforms harmonically and rhythmically with the story (e.g., muted tension pulse → beat drop at culprit reveal → full harmonic lift at resolution).

### 4. Weighted Multi-Layer Sound Design & Physical Foley
Give meaningful visual motion physical mass, material truth, and spatial depth. For hero visual actions, layer selectively from five components (never piling all five onto every minor UI tick):
1. **Anticipation sound:** subtle pre-motion breath, intake, friction slide, or rising filter (`2–6` frames before impact).
2. **Primary transient:** crisp material click, snap, knock, or strike locked within `±1` frame of the visual hit.
3. **Material body & low-end weight:** resonant aluminum/wood/paper thump or controlled sub-bass punch giving perceived mass.
4. **Secondary detail:** mechanical settle, spring click, page rustle, water trickle, or harmonic shimmer trailing the hit.
5. **Environmental decay:** matched room reverb or outdoor acoustics binding Foley into the same virtual space as the score.
- **Restraint Over Clutter:** Avoid generic whooshes on every slide cut or constant ticking clocks over technical narration. Use negative space and transitional sound bridges (J/L-cuts) so every prominent SFX earns its place.

### 5. DIALOGUE FOREGROUND LAW & Portable Local Provider Discovery
**DIALOGUE FOREGROUND LAW (Adaptive — Narrated Films Only):**
Whenever narration or dialogue carries important information, **speech intelligibility takes strict priority over background music, sound effects, and ambience**. Music may dominate only during intentionally speech-free moments (openings, visual dives, discovery breaks, transitions, closings) or when the creative brief explicitly requires another hierarchy. **Never impose dialogue-first ducking on non-narrated, music-led films.**

- **Full Mixing, Mastering & Post-AAC Mechanics:** See `references/audio-and-captions.md` (single source of truth for `+8 to +12 dB` isolated-stem DMR, phrase-aware ducking `ducking_profile="phrase_vocal_pocket"`, `900–3600 Hz` vocal-pocket carve, `-1.7 dBTP` WAV headroom / `LRA >= 14`, `verify_render.py --check-stereo`, and `python -m video_skills qa --voice-stem ... --music-stem ...`).
- **Portable Local Provider Discovery & Configuration (Zero Bundled Weights):** Run `python -m video_skills doctor --json` to inspect `local_audio_providers`, `resources.gpu_vram`, and FFmpeg `ebur128`/`equalizer` filters read-only. Never hardcode machine paths; configure optional local providers via standard workspace folders (`models/`, `soundfonts/`, `tools/fluidsynth/`) or environment variables: `KOKORO_ONNX_PATH`, `KOKORO_VOICES_PATH` (always resample Kokoro `24 kHz` output to `48 kHz`), `FLUIDSYNTH_BIN`, and `SOUNDFONT_PATH`.

## Concrete Techniques
- **4-Way Audio License Check:** Verify (1) inference code license, (2) model weights license, (3) generated output rights, and (4) third-party SoundFont/Foley/music asset licenses separately. **VibeVoice** carries explicit Microsoft research-use/out-of-scope restrictions—never assume commercial clearance or recover withdrawn models.
- **Audio-Only `-c:v copy` Revisions:** Keep approved visuals bit-exact (`-map 0:v:0 -map 1:a:0 -c:v copy -c:a aac -b:a 192k -ar 48000 -t <exact_dur> -movflags +faststart`) and verify identical compressed video stream SHA-256 before/after.
- **Two-Pass Iterative Audio Critique:** After Pass 1, inspect VO phrase bounds, spectral balance, stereo correlation, post-AAC true peak, and real listening impressions; fix overlapping cues, awkward acronym pronunciations, heavy sub-bass, or harsh Foley in a targeted Pass 2.

## Counterexamples
- *Bad:* Passing `-34.6 LUFS` whisper-quiet sine-wave audio as `-16.6 LUFS` because a script read FFmpeg `loudnorm`'s hypothetical `output_i` instead of `input_i`.
- *Bad:* Cramming 20-word sentences into `4 s` windows and stretching speech `1.35×` until adjacent phrases collide.
- *Bad:* Putting identical cartoon clicks and whooshes on every chart transition, or defaulting to a looping sine pad on a hardware film.
- *Bad:* Installing an `8 GB` GPU diffusion model on a CPU-only laptop without checking VRAM first, or bundling third-party `.sf2` / `.onnx` weights inside a public skill repo.

## Failure Modes
- Reporting `loudnorm` simulated `output_i` instead of actual delivered `input_i` / `ebur128`.
- Overlapping VO phrases or awkward pronunciation of acronyms (`IDs` read as `I-D-S`, `p99`, `vadose`) when no pronunciation dictionary or zero-overlap guard is enforced.
- AAC inter-sample true-peak overshoot pushing a `-1.2 dBTP` WAV master to `-0.75 dBTP` in the final MP4.
- Excessive uncorrelated reverb collapsing stereo warmth when summed to mono on phone speakers.

## Verification Approach
1. **Deterministic Post-Encode Telemetry (`verify_render.py` + `ebur128`):** Confirm delivered `measured_integrated_lufs` (`input_i`), `measured_true_peak_dbtp` (`<= -1.0 dBTP`), `0` clipped samples, exact audio/video duration parity, `stereo_correlation`, `mono_sum_loss_db`, spectral band balance, zero unintended silence runs, and bit-exact video stream SHA-256 preservation on audio-only revisions.
2. **Real Perceptual Listening (When Available):** Decode the final MP4's AAC track and listen directly for voice naturalness, pronunciation, overlap/breathing, musical cohesion, Foley restraint, and emotional arc. If audio listening is unavailable, explicitly report `LISTENING_NOT_EXECUTED`—never fabricate listening impressions or MOS scores.

## Relevant Examples (Generalized Genre Patterns)
- **Quiet / Intimate Brand Film (Non-Narrated or Sparse Voice):** Felt acoustic piano or nylon guitar + warm room tone + subtle material Foley (paper, ceramic, wood) + generous `1.0–1.5 s` acoustic breaths (`dialogue_explainer` or `music_led`, wide LRA).
- **Live-Captured Software Demo (Narrated):** Crisp dead-center human or local neural voice + restrained rhythmic pulse ducked cleanly to `+8..+12 dB` active DMR (`ducking_profile="phrase_vocal_pocket"`) + silent break during key UI proof + selective subtle confirmation cue.
- **Scientific / Field Documentary (Narrated):** Measured conversational narrator with domain pronunciation dictionary + chamber acoustic arrangement + natural environmental ambience + captions synced cleanly to visual diagram reveals.
- **Multilingual / Localized Explainer (Narrated):** Separate language-native voice takes (never stretched across mismatched cadence), per-language phrase-ducking envelopes, and verified RTL/complex-script captions.
- **Music-Led Kinetic / Experimental Piece (Zero VO):** Music-first multi-section groove (build → reverb-tail silence brake → drop → harmonic resolve) governing frame-exact visual choreography without forced narration.

## Source References
- Primary sources: Walter Murch (*Dense Clarity – Clear Density*, *Rule of Two-and-a-Half*), EBU R128 v5.0 & EBU Tech 3341/3342, Audio Engineering Society (AES) dialogue intelligibility principles, FFmpeg Filters documentation (`loudnorm`, `ebur128`, `sidechaincompress`), Kokoro-82M (`hexgrad/Kokoro-82M`, Apache-2.0) & `kokoro-onnx` (MIT), ACE-Step 1.5 (`ACE-Music/ACE-Step-1.5`, MIT), Microsoft VibeVoice (`microsoft/VibeVoice`, research-use guidance), FluidSynth (LGPL-2.1) & `MuseScore_General.sf2` (MIT).
- Companion guides: `references/audio-and-captions.md` (technical loudness/caption sync), `video_skills/audio_profiles.py` (`MASTERING_PROFILES`, `AUDIO_PROVIDERS`, `select_audio_provider`).
