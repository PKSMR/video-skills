# Changelog

## v2.0.0 — Adaptive Filmmaking Intelligence, Optional Canonical Runtime & Cross-Platform Verified Audio/QA

Stable release promoting `v2.0.0-rc.1` through `v2.0.0-rc.6` after passing the complete 6-job cross-platform GitHub Actions matrix (`ubuntu-latest`, `macos-15-intel`, and `windows-latest` on Python `3.10` and `3.13`, in both bare zero-dependency Python and Pillow-enabled configurations).

### Summary of Major Additions (`v1.3.0 → v2.0.0`)
- **Runtime-Optional Adaptive Filmmaking Intelligence:** Genre-adaptive direction system covering 11 narrative structures, Cinematic Energy Direction (9 energy profiles + portable Audiovisual Beat Sheet), audio creative direction & spotting, dialogue-first mixing hierarchy, modality-honest critique, and leaner progressive disclosure (`SKILL.md` usable with zero local dependencies).
- **Optional Python 3.10+ Stdlib Canonical Runtime (`python -m video_skills`):** Opt-in deterministic production CLI (`doctor`, `init`, `ingest`, `inspect`, `validate`, `plan`, `status`, `render`, `resume`, `diff`, `qa`, `repair`, `export`) with exact rational timing (`Fraction`), locked crash-recoverable state, streaming SHA-256 content-addressed segment caching, dependency-aware selective rendering, fail-closed approval boundaries, and a documented OpenTimelineIO subset exporter.
- **Dialogue-First Audio & Stem QA:** Pure-FFmpeg phrase-aware vocal-pocket ducking (`phrase_vocal_pocket`), explicit stem-coverage & timeline alignment validation, narration-intent vs. detected-activity separation, true-stereo energy-domain per-phrase DMR and mono-compatibility checks (`--check-stereo`), and `-1.7 dBTP` / `LRA 14` post-AAC mastering headroom.
- **Hardened Media, Security & Cross-Platform CI Fixes (`F-CI-01`–`F-CI-05`):**
  - Bounded streaming subprocess execution with wall-clock deadlines and process-tree cleanup, bounded PNG decoding, explicit packet-inspection truncation semantics, local visual-field flash diagnostics (`INCONCLUSIVE` on HDR), and authorized bitstream-level BT.709 color repair.
  - Cross-platform containment and CLI fixes verified in GitHub Actions: Windows 8.3 short-path alias expansion (`GetLongPathNameW`) and `cp1252` JSON stdout ASCII escaping (`ensure_ascii=True` on non-UTF-8 pipes), macOS `/var → /private/var` top-down parent root-alias normalization (preserving internal symlink/traversal guards), CI concurrency deduplication, and SHA-256-verified static FFmpeg/FFprobe `9.1` installation on `macos-15-intel`.

### Known Limitations
- Automated QA (`verify_render.py`, `video_skills qa`, flash/pacing diagnostics, and broadband RMS DMR) provides technical diagnostics only—not certified WCAG/broadcast compliance or certified speech intelligibility; always inspect stills and final MP4 playback by ear and eye.
- GitHub Actions verified macOS on `macos-15-intel` (`x86_64`) due to hosted `arm64` runner pool capacity constraints; `Optional Remotion TypeScript Check` is `workflow_dispatch`-only (verified locally); live controlled A/B/C LLM comparative benchmarks remain **`DEFERRED_ISOLATION_UNAVAILABLE`**; and final human creative sign-off on showcase deliverables remains pending user review.

## v2.0.0-rc.6 — External RC5 Review Corrections (Stem Alignment, Narration Intent & Stereo-Safe Streaming DMR)

Focused corrective update addressing external review findings on `v2.0.0-rc.5` (`3fbcc2c`, preserved as a checkpoint):

### Key Fixes (`v2.0.0-rc.5 → v2.0.0-rc.6`)
- **Complete Audio Stem Coverage & Timeline Alignment (`video_skills/audio_profiles.py`, `video_skills/cli.py`):**
  - Replaced silent `min(len(d_win), len(m_win))` truncation in `analyze_stem_overlap_and_masking()` with explicit timeline alignment checking against both stem durations and optional `expected_duration_s` (derived automatically by `video_skills qa` from `--project` or the delivered artifact's duration), honoring configurable `duration_tolerance_s` (default `0.15 s`) and opt-in `allow_silence_padding` (`--allow-silence-padding`) only when `t=0` alignment is established. Empty stems and unaligned duration mismatches now return explicit `INCONCLUSIVE` results with `stem_coverage` telemetry and actionable findings rather than silently truncating evidence.
- **Narration Intent vs. Detected Signal Activity Separation (`video_skills/audio_profiles.py`, `video_skills/cli.py`):**
  - Separated creative `narration_intent` (`narrated` | `music_led` | `unknown`, inferred from `FilmProject.creative_brief.driver` / QA profile or passed via `--narration-intent`) from `speech_activity_detected`. Expected narration stems with silence/under-level speech now emit `fail_no_detected_narration` (`AUDIO_EXPECTED_NARRATION_MISSING_OR_SILENT`), unknown intent with no speech returns `inconclusive_no_detected_speech_unknown_intent`, and only explicitly `music_led` deliverables receive `not_applicable_music_led`.
- **Adjacent Audio Correctness & Fail-Closed QA Propagation (`video_skills/audio_profiles.py`, `video_skills/quality.py`, `video_skills/cli.py`, `.github/workflows/validate.yml`):**
  - Replaced temp-file stem decoding with zero-disk bounded streaming FFmpeg stereo WAV pipes (`open_streaming_subprocess` + `_iter_wav_pcm_chunks`), using stereo channel power `0.5 * (L^2 + R^2)` so phase-inverted stereo beds cannot cancel to fake `+163 dB` DMR (while flagging `AUDIO_STEM_STEREO_PHASE_CANCELLATION`).
  - Added strict finite/range parameter validation, short masking window visibility (`short_masking_windows_count`, `short_masking_total_s`), explicit disclosures that SFX/ambience beds and waveform equality to the delivered MP4 are unverified and broadband RMS is not certified speech intelligibility, and fail-closed `UnifiedQualityReport` / CLI QA propagation so inconclusive audio checks never pass (`ok=False`, Layer 4 `INCONCLUSIVE`, nonzero exit).
  - Hardened `.github/workflows/validate.yml` with `pull_request` `EVENT_REF` fetch fallback and `timeout-minutes: 25` for reliable Ubuntu/macOS/Windows CI execution.

### Known Limitations
- Verified locally on Windows across genuine Python `3.10.21` (bare), `3.12.14` (bare), `3.13.15` (full & stripped Remotion FFmpeg), and `3.14.6` (full); **Linux, macOS, and remote GitHub Actions CI remain `NOT_EXECUTED`**; controlled A/B/C LLM superiority over `v1.3.0` remains **`DEFERRED_ISOLATION_UNAVAILABLE`**; `gh` CLI is unsigned locally; and final human listening/viewing sign-off on the five preserved v4/v5 showcase films remains pending user review.

## v2.0.0-rc.5 — Final Independent System Audit, Portable Audio Runtime & Supply-Chain Hardening

Final pre-publication system audit and remediation pass starting from `v2.0.0-rc.4` (`5bcec34`), fixing all confirmed `P0`, `P1`, and high-leverage `P2` defects across subprocess safety, portable audio capability transfer, licensing accuracy, CI supply-chain pinning, template generalization, and progressive disclosure, while preserving `origin/main` (`6ce6a63`) and `rc.1`–`rc.4`.

### Key Additions & Fixes (`v2.0.0-rc.4 → v2.0.0-rc.5`)
- **Bounded Streaming Subprocess Hardening (`video_skills/media_utils.py`, `video_skills/temporal_qa.py`):**
  - Replaced the remaining unbounded raw `subprocess.run()` calls in `compare_audio_pcm_equivalence()`, `extract_downsampled_rgb_frames_with_pts()`, and `analyze_loop_seam()` with `open_streaming_subprocess` enforcing wall-clock deadlines, process-tree cleanup, and `O(1)` streaming PCM hashing / head-tail buffering.
- **Portable Phrase-Aware Vocal-Pocket Ducking, Energy-Domain DMR & Stereo Compatibility (`video_skills/audio_profiles.py`, `video_skills/cli.py`, `scripts/verify_render.py`):**
  - Implemented pure-FFmpeg `ducking_profile="phrase_vocal_pocket"` in `render_audio_timeline_mix()` (auto-detecting speech phrase spans with gap merging `< 0.55 s` or accepting explicit `phrase_spans`, smooth `pre_ramp_s`/`recover_s` gain automation, and dynamic `900–3600 Hz` vocal-pocket EQ carve during speech) and aligned `dialogue_explainer` to `-1.7 dBTP` / `LRA 14` for post-AAC headroom and linear voice-first preservation.
  - Upgraded `analyze_stem_overlap_and_masking()` to true energy-domain active RMS (`10 * log10(mean(x^2))`), added per-phrase `per_phrase_dmr` + `worst_phrase_dmr_db` diagnostics, added `math.isfinite()`/`bool` guards to `evaluate_dialogue_foreground_balance()`, wired `--voice-stem`, `--music-stem`, `--brief-allows-music-dominant`, and `--check-stereo` into `python -m video_skills qa` (and Layer 4), and added pure-stdlib streaming `--check-stereo` (`stereo_correlation`, `mono_sum_loss_db`) to `scripts/verify_render.py`.
- **Read-Only Local Audio Provider & VRAM Discovery (`video_skills/doctor.py`):**
  - Extended `run_doctor()` read-only (zero installs/downloads) to probe `ebur128` and `equalizer` FFmpeg filters, optional `kokoro_onnx`/`mido`/`soundfile`/`scipy` packages, `fluidsynth` + `.sf2` SoundFont / Kokoro model paths (`KOKORO_ONNX_PATH`, `KOKORO_VOICES_PATH`, `FLUIDSYNTH_BIN`, `SOUNDFONT_PATH`), and read-only `nvidia-smi` VRAM (`resources.gpu_vram`, keeping `gpu_acceleration: not_verified`).
- **Schema Validation & Motion Primitives (`video_skills/schema.py`, `assets/remotion-primitives/animationPrimitives.ts`, `scripts/generate_procedural_assets.py`):**
  - Hardened `SceneSpec.beats` and `GlobalAudioTrack` against `NaN`/`Inf`, `bool`, partial timing, and out-of-scene `end_s > duration.seconds` values; added deterministic `whipEase`, `anticipationSnap`, and `beatPulse` to `animationPrimitives.ts`; updated `generate_procedural_assets.py` default `--sample-rate` to `48000` Hz.
- **Licensing Accuracy & CI Supply-Chain Pinning (`video_skills/audio_profiles.py`, `references/product-verification.md`, `.github/workflows/validate.yml`):**
  - Disclosed `kokoro-onnx`'s transitive `GPL-3.0-or-later` (`espeakng-loader`/`eSpeak NG` & `phonemizer-fork`) runtime redistribution boundary vs Apache-2.0 audio weights, Remotion's source-available dual license (`<= 3` vs `> 3` people), and FFmpeg `LGPL` vs `GPL` builds.
  - Pinned third-party GitHub Actions in `.github/workflows/validate.yml` to verified 40-char commit SHAs (`actions/setup-python@a26af69...`, `actions/setup-node@49933ea...`) and added a bare zero-dependency Python (no-Pillow) CI validation step prior to Pillow installation.
- **General-Purpose Templates, Progressive Disclosure & Evals (`assets/templates/`, `SKILL.md`, `references/`, `evals/task_evals.json`):**
  - Added portable `assets/templates/audiovisual-beat-sheet-template.md`, generalized `creative-direction-template.md`, `storyboard-template.md`, and `audio-design-template.md` across all genres, split `SKILL.md` technical rows for leaner progressive disclosure, pruned duplicate mixing prose, promoted Camera-HUD Decoupling & Canvas Overscan into `cinematography-and-editing.md`, clarified repo-root `examples/vertical-slice-vernier/` references for standalone skill installs, balanced genre examples beyond the 5 WP08 showcases, and expanded `evals/task_evals.json` to 13 scenarios (fixing the `music_led` LUFS conflict).

### Known Limitations
- Verified locally on Windows across genuine Python `3.10.21` (bare), `3.12.14` (bare), `3.13.15` (full & stripped Remotion FFmpeg), and `3.14.6` (full); **Linux, macOS, and remote GitHub Actions CI remain `NOT_EXECUTED`**; controlled A/B/C LLM superiority over `v1.3.0` remains **`DEFERRED_ISOLATION_UNAVAILABLE`**; `gh` CLI is not signed in locally; and final human listening/viewing sign-off on showcase deliverables remains pending user review.

## v2.0.0-rc.4 — Dialogue Foreground Law & Isolated-Stem DMR Verification

Focused audio mixing intelligence update following human listening review of the v4 cinematic showcases (strong energy, but background music competed with narration), while preserving `rc.1` (`849324c`), `rc.2` (`5d487c4`), and `rc.3` (`b2ffc52`) as checkpoints.

### Key Additions & Fixes (`v2.0.0-rc.3 → v2.0.0-rc.4`)
- **Dialogue Foreground Law (`references/audio-creative-direction.md`, `references/audio-and-captions.md`, `references/creative-critique-and-revision.md`, `references/lessons-learned.md`):**
  - Codified the adaptive **DIALOGUE FOREGROUND LAW**: whenever narration carries important information, speech intelligibility takes strict priority over background music, SFX, and ambience (**target `+8 to +12 dB` active-speech Dialogue-to-Music Ratio**), while music regains full prominence during intentionally speech-free sequences and non-narrated music-led films remain exempt.
  - Documented isolated-stem level measurement, phrase-aware ducking (`80–150 ms` pre-speech ramp, steady phrase hold merging `< 0.5 s` gaps to eliminate word-to-word pumping, `400–800 ms` recovery), `2–4 dB` `900–3600 Hz` vocal-pocket carve, gentle broadcast vocal leveling/de-essing, and why overall `-16 LUFS` compliance alone never proves dialogue intelligibility.
- **Runtime DMR Evaluator & Regression Test (`video_skills/audio_profiles.py`, `tests/test_v2_audio_intelligence.py`):**
  - Added `evaluate_dialogue_foreground_balance()` to classify buried dialogue, weak separation, passing dialogue-foreground mixes with speech-free music recovery, and non-narrated music-led exemptions, verified by a focused regression test.

### Known Limitations
- Same platform/CI caveats as `rc.3`: Linux, macOS, Python `3.10`, and GitHub Actions CI have not yet been executed on `v2.0.0-rc.4`; controlled A/B/C superiority over `v1.3.0` remains `DEFERRED_ISOLATION_UNAVAILABLE`; final human listening sign-off on the three voice-foreground v5 films (`TRACEGRID`, `AQUIFER`, `FIELDNOTE`) remains pending user review.

## v2.0.0-rc.3 — Cinematic Energy Direction, Beat-Driven Shot Planning & Bare-Python Compatibility

Creative direction and audiovisual integration upgrade addressing human review feedback that earlier showcase films felt like animated presentations rather than directed cinema, while preserving `v2.0.0-rc.1` (`849324c`) and `v2.0.0-rc.2` (`5d487c4`) as checkpoints.

### Key Additions & Fixes (`v2.0.0-rc.2 → v2.0.0-rc.3`)
- **Cinematic Energy Direction & Beat-Driven Planning (`references/cinematic-energy-direction.md`, `SKILL.md`, `references/workflow-routing.md`):**
  - Added `references/cinematic-energy-direction.md` introducing the 9 interacting dimensions of cinematic energy, the Contrast & Hierarchy Law (preventing constant speed/loudness fatigue), 9 adaptive Creative Energy Profiles (from *Quiet & Intimate* to *Experimental & Music-Driven* and *Epic*), shot-level Audiovisual Beat Sheets (replacing 1-composition-per-6s-scene slide thinking), and explicit audiovisual production-order selection (*Music-First*, *Narration-First*, *Visual-Action-First*, *Sound-Design-First*, *Integrated Iterative*).
- **Upgraded Motion, Editing, Voice, Groove & Critique Craft (`references/cinematography-and-editing.md`, `references/audio-creative-direction.md`, `references/creative-critique-and-revision.md`, `references/lessons-learned.md`):**
  - Expanded physical motion vocabulary (anticipation counter-move → fast acceleration → damped overshoot/settle, 2.5D parallax/perspective honesty, mask reveals, match-cuts), shot-scale variety, performing kinetic typography, expressive multi-take voice direction, groove-driven musical arrangement (humanized micro-timing/velocity, basslines, fills, risers, breakdowns, 7-section arcs), 5-layer weighted Foley anatomy, and *"Animated Presentation Syndrome"* critique diagnostics (explicitly prohibiting fake numeric energy scores).
- **Backward-Compatible Beat Planning in Canonical Schema (`video_skills/schema.py`, `video_skills/state.py`, `tests/test_v2_cinematic_energy.py`):**
  - Added optional `SceneSpec.energy_profile` and validated `SceneSpec.beats` metadata that serialize cleanly when present, omit when unset (preserving byte-identical fingerprints on existing v2 projects), and trigger selective scene-only fingerprint invalidation when beats change.
- **Optional Pillow Dependency Handling (`scripts/inspect_media.py`, `tests/test_scripts_regression.py`):**
  - Improved missing-Pillow diagnostics for `--grid` and `--contact-sheet` with clear install instructions (`pip install pillow`) and updated `test_inspect_media_bounds_stale_files_and_pts` so bare Python environments without optional Pillow pass 100% while Pillow-equipped environments continue verifying grid output end-to-end.

### Known Limitations
- Same platform/CI caveats as `rc.2`: Linux, macOS, Python `3.10`, and GitHub Actions CI have not yet been executed on `v2.0.0-rc.3`; controlled A/B/C superiority over `v1.3.0` remains `DEFERRED_ISOLATION_UNAVAILABLE`; human viewing and listening sign-off on the five rebuilt v4 cinematic showcase films remains pending user review.

## v2.0.0-rc.2 — Audio Creative Intelligence Upgrade & Post-Encode Loudness Fix

Targeted audio creative intelligence and verification upgrade addressing real playback review feedback on the WP08 showcases (flat voice/music and an under-loudness reporting defect) while preserving `v2.0.0-rc.1` (`849324c`) as a checkpoint.

### Key Additions & Fixes (`v2.0.0-rc.1 → v2.0.0-rc.2`)
- **Loudness Verification Root-Cause Fix (`scripts/verify_render.py`, `video_skills/audio_profiles.py`):**
  - Fixed a confirmed measurement bug where `verify_render.py --measure-loudness` exposed FFmpeg `loudnorm`'s simulated target preview (`output_i`/`output_tp`) at the top level of `loudness`, allowing downstream scripts to mistake simulated `-16 LUFS` targets for actual delivered loudness on `-27` to `-35 LUFS` MP4s. Moved simulated preview fields into `loudness.loudnorm_simulated_preview`, exposed explicit `measured_integrated_lufs` / `measured_true_peak_dbtp` / `measured_lra_lu` (preserving `input_i` / `input_tp`), and added an automatic quiet-audio warning below `-26.0 LUFS` even when `--lufs-min` is omitted.
  - Updated `mix_audio_timeline()` in `video_skills/audio_profiles.py` to re-measure the actual written pass-2 WAV (`verified_wav_input_i` / `verified_wav_input_tp`) and emit an explicit `post_encode_warning` reminding callers to verify the final muxed `.mp4` after AAC encoding (accounting for `+0.3` to `+0.6 dBTP` AAC overshoot).
- **Audio Creative Intelligence (`references/audio-creative-direction.md`, `SKILL.md`, `references/audio-and-captions.md`, `references/workflow-routing.md`, `references/lessons-learned.md`):**
  - Added `references/audio-creative-direction.md` covering audio spotting sheets, Walter Murch's *Rule of Two-and-a-Half* & *Dense Clarity*, voice direction/casting/pronunciation preparation, music supervision (user-supplied, licensed stems, FluidSynth + MIT SoundFont, GPU-gated ACE-Step 1.5, procedural fallback), intentional Foley, creative mixing, post-AAC true-peak headroom (`-1.5` to `-1.8 dBTP` WAV target), and a 4-way license & hardware capability matrix (strictly respecting VibeVoice's research-use boundaries and GPU requirements).
  - Updated `SKILL.md` progressive disclosure table (kept compact), `references/workflow-routing.md`, `references/audio-and-captions.md`, and `references/lessons-learned.md` with verified WP08 audio lessons.
- **Provider-Independent Audio Selection & Regression Tests (`video_skills/audio_profiles.py`, `tests/test_v2_audio_intelligence.py`):**
  - Added `AudioProviderSpec`, `AUDIO_PROVIDERS`, and `select_audio_provider()` (prioritizing user-provided audio, respecting narration-free films, guarding commercial builds against research-only models, gating GPU-heavy models on CPU hardware, and reporting unsupported emotion/control flags honestly).
  - Added 8 focused regression tests covering actual vs simulated loudness separation, quiet-file warnings, post-encode WAV re-measurement warnings, audio-only `-c:v copy` bit-exact video preservation, provider selection & guards, and `audio-creative-direction.md` structural completeness.

### Known Limitations
- Same platform/CI caveats as `rc.1`: Linux, macOS, Python `3.10`, and GitHub Actions CI have not yet been executed on `v2.0.0-rc.2`; controlled A/B/C superiority over `v1.3.0` remains `DEFERRED_ISOLATION_UNAVAILABLE`; human listening sign-off on the five re-scored WP08 audio-v3 films remains pending user review.

## v2.0.0-rc.1 — Adaptive Creative Intelligence, Optional Production Runtime & Multi-Genre Verification

Local release candidate consolidating Video Skills 2.0 foundation stabilization, canonical runtime, adaptive creative intelligence, independent source-review remediations, Windows lock-init fixes, and multi-genre showcase dogfooding. Controlled live A/B/C benchmark comparison vs. `v1.3.0` remains **`DEFERRED_ISOLATION_UNAVAILABLE`**; remote CI, Linux, macOS, and Python `3.10` runtime execution are not yet verified on this `rc.1` commit.

### Key Additions & Hardening (`v1.3.0 → v2.0.0-rc.1`)
- **Optional Canonical Runtime (`video_skills/`, Python `3.10+` stdlib):** Unified CLI (`python -m video_skills` with `doctor`, `init`, `ingest`, `inspect`, `validate`, `plan`, `status`, `render`, `resume`, `diff`, `qa`, `repair`, `export`), exact rational timing (`RationalTime`, fractional FPS, VFR metadata handling), canonical `FilmProject` v2 schema, `CreativeMemory` with current-brief precedence, cross-process locked atomic state, bounded streaming SHA-256 cache publication, transition-bounded selective rendering, ASWF OpenTimelineIO subset export, canonical multi-bus audio timeline (`adelay` `S`-suffix exact sample placement), bounded allowlisted repairs, and cross-platform privacy scanning.
- **Adaptive Creative Intelligence (`SKILL.md`, `references/`):** Compact progressive-disclosure entry point routing across 10+ production intents (`workflow-routing.md`), modality-honest multi-reference conflict resolution (`reference-intelligence.md`), 10-field divergent concept generation & 11 narrative structures (`creative-direction.md`), perception-grounded cinematography/editing (`cinematography-and-editing.md`), sound/caption craft across narrated, music-led, documentary, and muted-first modes (`audio-and-captions.md`), and 12-dimension / 7-part critique (`creative-critique-and-revision.md`).
- **Correctness, Security & Concurrency Fixes:** Fixed `SourceMagnifier` trim/playback sync, trimmed-source caption RMS offset, silent-audio loudness bypass, PCM/RIFF validation, streaming audio memory, subprocess deadlines & `StreamingSubprocessSession` (covering wall-clock wait + concurrent bounded stderr draining + process-tree cleanup), honest local approval trust boundaries (preventing forged self-declared human approvals), ownership-scoped temp-file cleanup, bounded PNG decoding, packet-limit truncation metadata, `librubberband` test decoupling, and unified unbuffered Windows byte-0 lockfile init (`os.write`) across `cache.py`, `state.py`, `executor.py`, and `repair.py`.
- **Portable Packaging & WP08 Dogfooding Hygiene:** Removed internal development-doc prose citations from skill references, fixed section ordering in `references/audio-and-captions.md`, and incorporated generalized visual-inspection lessons from 5 distinct procedural showcase films (`LUMEN`, `TRACEGRID`, `AQUIFER`, `RESONANCE`, `FIELDNOTE`) into `references/cinematography-and-editing.md`, `references/creative-critique-and-revision.md`, and `references/lessons-learned.md`.
- **Final Release Hardening (`rc.1`):** Fixed `qa --audio-profile` to automatically enable `--measure-loudness`, guarded `_renorm_audio` against `"N/A"` bitrate strings, aligned `whisperx` (`asrWords` JSON only) and `PYTHONPATH=<skill-dir>` CLI docs, added `v1.3.0 -> v2.0.0-rc.1` migration guidance, generalized multi-agent Upgrade & Rollback paths, and updated `.github/workflows/validate.yml` to auto-detect SHA-1/SHA-256 object format with `GITHUB_TOKEN` auth.

### Known Limitations
- Flash/pacing diagnostics remain heuristics (not certified WCAG 2.3.1 / PSE compliance or creative quality scores); local approval records reflect unverified local acknowledgments rather than cryptographic human authentication.
- OTIO export covers a dependency-free subset (not verified against native commercial NLE apps); real-speech ASR quality and multilingual glyph shaping depend on optional locally installed tools and fonts.
- Linux, macOS, Python `3.10`, and GitHub Actions CI have not yet been executed on `v2.0.0-rc.1`; controlled A/B/C superiority over `v1.3.0` is not claimed (`DEFERRED_ISOLATION_UNAVAILABLE`).

## v1.3.0 — Production-Driven Pacing, Hackathon Proof, Vocal-Pocket Audio & Every-Frame QA

Evolved from a multi-iteration, hard-capped technical hackathon film production (including full creative overhaul, narration-first production gate, and competitive engineering architecture passes) while preserving all prior v1.0–v1.2 capabilities and backward compatibility.

### Verification & Script Capabilities (`scripts/`)
- **`scripts/verify_render.py`**:
  - Added single-pass, O(1)-memory, stripped-FFmpeg-safe **`--check-flashes`** (`--white-thresh`, `--black-thresh`, `--spike-thresh`, `--fail-on-flashes`, bounded 50-item sample lists with exact totals) to diagnose 1-frame white/dark flashes and abrupt luminance spikes missed by sparse still sampling, with explicit diagnostic disclaimers (not certified WCAG 2.3.1 / PSE compliance).
  - Added **`--check-pacing`** (`--pacing-fps`, `--pacing-shift-thresh`, `--static-hold-thresh`, `--static-hold-s`) reporting diagnostic visual-activity `MAD`, major shift frequency per minute, average shift interval, and long static-hold ratio (with explicit non-creative-metric disclaimers).
  - Added optional **`--expected-color-space`** (e.g., `bt709`) enforcement plus separate `video_duration_s` / `audio_duration_s` reporting with AAC priming overrun warnings and strict numeric argument validation.
- **`scripts/normalize_vo.py`**:
  - Added pure-Python, low-memory (`array.array("h")`), breath-safe internal pause capping (**`--max-internal-pause`**, `30 ms` speech-edge safety pads + `14 ms` equal-power crossfades across capped silence seams, zero extra dependencies).
  - Added strictly bounded formant-preserving pacing (**`--tempo`** in `[0.85, 1.25]` via `librubberband`, checking exact filter availability upfront and failing cleanly with `MISSING_FILTER` on stripped FFmpeg builds).
- **`scripts/align_captions.py`**:
  - Added **`--asr-prompt`** domain vocabulary/proper-noun hinting for offline `faster-whisper` and `whisper-cpp`.
  - Added FFmpeg `16 kHz` mono `f32le` PCM pre-decoding (and empty-file validation) for `faster-whisper` to avoid Windows Python 3.13 PyAV container `metadata_errors` crashes.

### Reusable Remotion Primitives & Examples (`assets/remotion-primitives/`, `examples/`)
- **`StagePipeline.tsx`**: Added optional deterministic `showDataPulse` animated optical packets across connectors and `activeStageIndex` highlighting so architecture diagrams read as active execution flows rather than static cards.
- **`WordCaptionBar.tsx`**: Added optional `variant="floating"` translucent cinema pill styling and `hideAfterFrame` automatic cutoff to clear closing attribution credits.
- **`ViewportFrame.tsx`**: Added optional `chrome="minimal"` and `chrome="none"` modes alongside the default `"terminal"` chrome for clean light-mode and editorial UI staging.
- **`designTokens.ts`**: Added optional neutral `LIGHT_EDITORIAL_PRESET` alongside `DEFAULT_STUDIO_THEME` and `WARM_EDITORIAL_PRESET`.
- **`examples/MultiFormatDemo.tsx`**: Updated to showcase `StagePipeline` data pulses, `LIGHT_EDITORIAL_PRESET`, and adaptive floating captions across `16:9`, `9:16`, and `1:1`.

### Filmmaking Workflow, Reference Playbooks & Templates (`SKILL.md`, `references/`, `assets/templates/`)
- **Creative Direction & Competitive Hackathon Balance (`SKILL.md`, `references/creative-direction.md`):** Documented the Dual-Channel Split Principle, contextual anti-slideshow visual density guidance (`~1.5–3.0 s` starting range for energetic acts), competitive technical hackathon architecture balance (contextual `~15–25%` starting range distributed directly alongside live UI flows + sanitized deployment proof + honest refusal/infeasibility boundaries), and the Creative Overhaul Protocol.
- **Audio, Narration & Captions (`references/audio-and-captions.md`):** Added the decoupled Narration-First Gate (standalone voice-only masters + combined preview + phonetic `tts_text` vs canonical display spelling), replaced blanket time-stretch prohibition with a 3-tier pacing hierarchy (script edit -> pause cap -> bounded `librubberband` with mandatory ASR + listening check), added multi-movement licensed studio music + illustrative frequency-aware vocal-pocket ducking (`900–3600 Hz`, tuned by ear), and documented exact-sample-count mastering against AAC priming overruns.
- **Motion, UI Capture & CPU/Windows Rendering (`references/motion-techniques.md`, `references/annotation-tracking.md`, `references/cpu-windows-optimization.md`):** Added Playwright DPR 2 HiDPI capture + DOM bounding-box JSON extraction, recording scrollbar/toast hygiene, dedicated `<Sequence>` blocks per trimmed `<Video>` sub-clip, flash-free polarity transitions, deterministic 3D SVG projection, offline 3D pre-renders + camera track JSON, Fixed Map Plates, `@remotion/gsap` `{ dependencies }` typing, batch `@remotion/renderer` QA still rendering, and portable project-local full FFmpeg RGB `gbrp` cinema finishing.
- **Truthfulness & Security (`references/product-verification.md`):** Added structured Claim-Evidence & Forbidden-Claims Registry, real vs synthetic vs conceptual plate transparency, sanitized live deployment proof rules, and third-party skill installer / transitive non-commercial model-weight license vetting.
- **Templates, Evals & Regression Tests:** Extended pre-production/QA templates (`qa-checklist`, `asset-manifest`, `voiceover-script`, `audio-design`, `creative-direction`, `recording-guide`, `final-report`), expanded `evals/` to `10` task scenarios and `26` trigger queries with automatic version-sync verification, and added regression tests for white-flash detection, static-hold pacing analysis, BT.709 color validation, internal pause capping, tempo bounds, and cross-project portability guards.

## v1.2.1 — SHA-256 Repository CI Checkout Fix
- Updated `.github/workflows/validate.yml` to initialize Git with `--object-format=sha256` when checking out commits from this SHA-256 GitHub repository across both `ubuntu-latest` and `windows-latest`.

## v1.2.0 — Public Agent Skills Ecosystem Release

### Packaging, Distribution & Community Standards
- Moved canonical skill location to `skills/cinematic-product-filmmaking/` (`git mv`) to match standard `vercel-labs/skills` and `agentskills.io` container discovery.
- Published under the **MIT License** (`LICENSE` at both repository root and installed skill root; `license: MIT` added to `SKILL.md` frontmatter).
- Added public repository onboarding (`README.md`, `CONTRIBUTING.md`, `SECURITY.md`, GitHub issue/PR templates) and cross-platform GitHub Actions CI (`.github/workflows/validate.yml` running on `ubuntu-latest` and `windows-latest`).
- Updated `SKILL.md` with agent-agnostic tooling assumptions and first-use environment readiness discovery for greenfield vs. existing Remotion workspaces.

### Verification & Script Bugfixes
- **`scripts/align_captions.py`**:
  - Rejected negative global timeline frame offsets (`scene_start_frame - cumulative_overlap_frames < 0`).
  - Rejected words and intervals falling outside the trimmed clip range `[trim_before_s, trim_before_s + duration_s]`.
  - Rejected out-of-order clauses and multi-frame cross-clause overlaps explicitly instead of clamping backward intervals silently.
- **`tests/run_remotion_qa.py`**:
  - Upgraded `SourceMagnifier` sync verification from static solid-color footage to frame-varying `demo_clip.mp4` frames (`frames 2` and `6` at `playbackRate=1.5` and `trimBeforeSeconds=0.1`), proving pixel-accurate frame advancement (`max_delta <= 1`).

## v1.1.0 — Independent Audit Remediation & Production Hardening

### Security, Trust Boundaries & Reliability (P0 Fixes)
- **`scripts/inspect_media.py`**:
  - Added strict validation rejecting non-finite, negative, and out-of-range `--timestamps` (optional `--allow-end-clamp`), staging extracted frames via atomic temp files with non-empty + Pillow/signature decodability verification (zero stale-file false passes).
  - Replaced `-r` synthetic frame sampling and full-res temporary PNG dumps in `--scan-motion` with `ffprobe` packet PTS extraction (`CFR` & `VFR` aware) + `scale ... rawvideo gray8` pipe scanning, keeping motion timestamps strictly within `[0, duration]` and adding `--roi` / `--roi-normalized` UI control isolation plus explicit motion scope warnings.
  - Added display rotation extraction, aspect ratio summary, audio-free stream handling, and structured JSON errors (`exit 1`).
- **`scripts/normalize_vo.py`**:
  - Enforced non-destructive defaults (refuses `input_dir == output_dir` collisions and pre-existing output overwrites unless `--overwrite` is explicitly passed) and atomic temp-file writes.
  - Added FFmpeg pre-decoding supporting 16/24/32-bit WAV and common compressed audio inputs (`.mp3`, `.m4a`, `.flac`, `.ogg`), silent/corrupt/empty detection preventing infinite `loudnorm` exceptions, configurable `--channels` (`1|2|keep`), finite-metric checks, reporting of `normalization_mode` (`linear` vs `dynamic`), and achieved LUFS/true-peak verification.
- **`scripts/align_captions.py`**:
  - Rejected negative/non-finite/reversed ASR timestamps and source-duration overruns; normalized repeated whitespace (`re.split(r"\s+", ...)` eliminating empty caption tokens); guaranteed strictly non-overlapping word frame intervals even on short clauses.
  - Added lazy source waveform loading (skips FFmpeg/WAV reads completely for ASR-only runs), explicit timeline coordinate transform metadata (`trim_before_s`, `playback_rate`, `scene_start_frame`, `cumulative_overlap_frames`), optional local ASR CLI wrapper (`--transcribe-tool` without auto-downloading weights), `--phrase-fallback`, Unicode/non-Latin word weighting, and `--srt` / `--vtt` exporters.
- **`scripts/verify_render.py`**:
  - Upgraded from metadata dumper to specification-driven validator enforcing dimensions, fractional/integer FPS, frame count, duration tolerance, video/audio codecs, `pix_fmt`, sample rate, channel count, configurable `--allow-no-audio`, LUFS window, true-peak ceiling, PCM sample clipping scan, black-frame run detection (compatible with stripped Remotion FFmpeg via rawvideo pipe), unexpected long-silence detection, and SHA-256 checksums, cleanly separating `warnings` from hard `failures` and setting `"visual_quality_verified": false`.

### Generalized Remotion Primitives & Workflow Unification
- Added `assets/remotion-primitives/designTokens.ts` (`DEFAULT_STUDIO_THEME`, optional `WARM_EDITORIAL_PRESET`, `getSafeArea`, `secToFrames`, `responsivePx`).
- Generalized all 9 components to use neutral tokens, `useId()` unique SVG IDs (`ArchitecturalGrid`), seconds-based FPS-agnostic timing, text-overflow guards, responsive portrait/square stacking (`StagePipeline`, `WordCaptionBar`), RTL `dir="auto"` + `aria-live="polite"` accessibility (`WordCaptionBar`), edge-clamped placement (`TrackedAnnotation`, `SourceMagnifier`), and full `trimBeforeSeconds` + `playbackRate` + `parentTimelineOffsetFrames` sync inside `SourceMagnifier`.
- Resolved every contradictory LUFS/coordinate/FPS/media-tag instruction across `references/` and `assets/templates/`, expanded creative & film craft guidance (`references/creative-direction.md`), and added trust boundaries & licensing guidance (`references/product-verification.md`).

### Validation, Packaging & Evaluation Infrastructure
- Added reproducible unit & synthetic-media integration tests + multi-aspect Remotion smoke render runner (`tests/`), Agent Skills activation & task evaluation suites (`evals/`), minimal runnable component example (`examples/MultiFormatDemo.tsx`), `README.md`, and upgrade/rollback protocol.

## v1.0.0 — Initial Release
- Initial extraction from a real product film production (`SKILL.md`, 7 references, 5 scripts, 9 Remotion primitives, 8 templates).
