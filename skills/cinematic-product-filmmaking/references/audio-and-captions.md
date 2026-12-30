# Sound Direction, Audio Mixing & Caption Synchronization

## Purpose
Direct audio as half of the film—supporting narration-led, music-led, documentary/ambient, and silent productions with strong dynamic contrast, truthful acoustic assessment, clean licensing, and mathematically synced captions.

## Activation Conditions
Load whenever a production includes voiceover, music, foley/SFX, ambient audio, intentional silence, loudness mastering, or captions/subtitles.

## Required Inputs
- Audio driver from brief (`narration_led`, `music_led`, `documentary_ambient`, `live_demo`, or `muted_first_silent`).
- Raw speech/music/SFX assets, license terms, target delivery duration, and caption/accessibility profile.

## Decision Framework

### 1. Choose the Audio Architecture Honestly (Never Force VO or Music)
- **Narration-Led (Explainers, Hackathons, Launches) — DIALOGUE FOREGROUND LAW:** Whenever narration carries essential information, speech intelligibility takes strict priority over background music, SFX, and ambience (**target `+8 to +12 dB` active-speech dialogue-to-music ratio** via isolated-stem measurement + phrase-aware ducking: `80–150 ms` pre-speech ramp, steady phrase hold without word pumping, `400–800 ms` recovery into speech-free music, plus `2–4 dB` `900–3600 Hz` vocal-pocket carve). Music regains prominence only in speech-free beats unless the brief explicitly specifies otherwise. Run a **Narration-First Gate** on Standard/Premium films.
- **Music- & Foley-Led (Motion Design, Teasers, Brand Anthems):** Do **not** force voiceover or dialogue-first ducking. Let musical structure (pulse, build, silence brake, drop, tail resolve) and tactile foley govern cut timing.
- **Documentary / Live-Demo Led:** Prioritize authentic room tone, real speech, and subtle diegetic sound over glossy commercial scores.
- **Silence-First / Muted Social:** Do **not** force background music where stark quiet, ambient room tone, or muted-autoplay visual clarity serves the story better.

### 2. Film Sound Craft (Walter Murch Principles)
- **Diegetic vs. Non-Diegetic Play:** Blend in-world sound (keystrokes, wind, mechanical detents, UI clicks) with non-diegetic score/VO deliberately to anchor realism or signal shifts into system/mental space.
- **Strategic Silence & Dynamic Contrast:** Constant loudness destroys impact. Dropping energy by `18–30 dB` (a `0.4–1.2 s` acoustic breath before a decisive reveal, retaining subtle room tone or tail decay rather than harsh digital dead-cut) lends authority that brickwalled audio never achieves.
- **Audiovisual Sync & Audio Transitions:** Lock sharp physical impact SFX within **`±1` frame** of visual contact for perceptual binding, while leading editorial scene cuts by `1–3` frames (`0.15–0.40 s` **J-cuts**) and carrying ambient/chord tails (`0.3–1.0 s` **L-cuts**) across scene boundaries.
- **Continuous Master Bus:** For selective multi-segment video rendering, mux the continuous `48 kHz` mastered audio in **one uninterrupted pass** (`-c:v copy` video concat + AAC) so video boundaries never create audio splice clicks.

### 3. Unified Loudness & Mastering Profiles (ITU-R BS.1770-5 / EBU R128 v5.0)
Choose an explicit configurable profile in `video_skills/audio_profiles.py` (never assume one loudness target fits every delivery destination):

| Profile ID | Target / Ceiling | Authority & Applicability |
|---|---|---|
| `general_web_video` | `-14.0 LUFS` (`±1.5`), `-1.0 dBTP`, `LRA 11` | Platform playback normalization guidance (YouTube/web ceiling; NOT a formal broadcast standard) |
| `dialogue_explainer` | `-16.0 LUFS` (`±1.0`), `-1.7 dBTP`, `LRA 14` | Spoken-word delivery convention with post-AAC true-peak headroom (`<= -1.0 dBTP`) & linear voice-first dynamic preservation |
| `social_media` | `-14.0 LUFS` (`±1.5`), `-1.0 dBTP`, `LRA 8` | Mobile portrait/square feed recommendation (noisy environments; avoid brickwall distortion) |
| `broadcast_ebu_r128` | `-23.0 LUFS` (`±0.5`), `-1.0 dBTP`, `LRA 11` | EBU R128 v5.0 (Nov 2023) / ITU-R BS.1770-5 target alignment only (NOT full EBU Tech 3341–3344 certification) |
| `music_led` | `-14.5 LUFS` (`±1.5`), `-1.0 dBTP`, `LRA 14` | Wider dynamic range preserving musical builds, quiet brakes, and resolves |
| `custom` | User-defined | Explicit project-specific parameters |

Mix relative to measured levels—never blind guessed gain multipliers:

| Bus / Element | Target Level | Guidance |
|---|---|---|
| **Narration (`vo_*.wav`)** | `-16.0 LUFS` integrated, `-1.5 dBTP` (`±1.5 LU` across clips) | Two-pass linear via `scripts/normalize_vo.py --profile dialogue_explainer` (`48 kHz`). Reports `normalization_mode` (`linear` / `dynamic` / `short_clip_rms_fallback`), DC offset, and `sample_peak_dbfs` vs `out_tp_dbtp`. Use `--skip-if-normalized` to prevent compounding degradation. |
| **Live Demo Speech (`.mp4`)** | Match narration (`-16.0 to -16.5 LUFS`) | Measure isolated speech LUFS; set `<Video volume={Math.pow(10, (-16.0 - L_clip) / 20)} />`. Keep `0.3–0.6 s` guard from VO. |
| **Music Under Speech — Phrase-Aware Vocal-Pocket Ducking** | Target **`+8 to +12 dB` active-speech DMR** (`-6 to -10 dB` phrase-held BGM dip + `-2 to -4 dB` carve at `900–3600 Hz`, `80–150 ms` pre-ramp, `400–800 ms` recovery) | Run `render_audio_timeline_mix()` with `ducking_profile="phrase_vocal_pocket"` (pure FFmpeg) and verify isolated stems via `python -m video_skills qa <video> --voice-stem <v.wav> --music-stem <m.wav> --check-stereo`. Merge gaps `< 0.55 s` so music never pumps between words while blooming in speech-free sections. Overall `-16 LUFS` compliance alone NEVER proves dialogue is unmasked. |
| **Music Under Speech — Flat-Gain Fallback** *(Express / Inline Remotion)* | `-32 to -36 LUFS` (`16–20 LU` below VO) | `v_duck = 10 ** ((-34 - L_bgm) / 20)`. Fast fallback; watch that music does not vanish completely on energetic cuts. |
| **Foley / UI SFX** | Peaks `12–18 dB` below primary bus | Restrained punctuation; never stack identical SFX inside `0.1 s` or collide with consonant transients. |
- **Final Delivery Master (Post-Encode Mandatory):** Profile-driven, `<= -1.0 dBTP`, `0` clips. Master pre-encode WAVs to `-1.6..-1.8 dBTP` so lossy AAC encoding (`+0.2..0.5 dBTP` inter-sample overshoot) stays safely compliant. Always measure the **delivered MP4** via `verify_render.py --measure-loudness --lufs-min ... --lufs-max ... --max-tp ... --no-clipping`, reading **`measured_integrated_lufs` / `input_i`** — **NEVER** FFmpeg `loudnorm`'s simulated `output_i` preview! Measured loudness never certifies perceived intelligibility or musical quality.

### 4. Narration Pacing & Controlled Time-Compression Hierarchy
1. **Priority 1 — Tighten Script & Re-Record Selectively:** Always best vocal quality. Separate phonetic `tts_text` (e.g., pronunciation hints for acronyms) from `canonical_text` (exact display/caption spelling).
2. **Priority 2 — Breath-Safe Internal Pause Capping (`normalize_vo.py --max-internal-pause`):** Cap overly long internal gaps (`0.22–0.34 s`) with `>= 30 ms` speech-edge pads and `14 ms` equal-power crossfades.
3. **Priority 3 — Bounded Formant-Preserving `librubberband` (`normalize_vo.py --tempo`, `1.12×–1.24×`):** Only when a locked approved voice must fit a tighter ceiling without re-recording. Tailor per beat (calmer on hooks/closings, brisker on technical proofs), never exceed `1.25×`, and require verbatim ASR check + listening + rebuilt captions.

### 5. Music Licensing & Exact Duration Mastering
- **Four-Way License Hygiene:** Record music license (`CC0`, `CC-BY 4.0`, commercial sync, or original procedural) and exact required attribution text in `AssetProvenance` / `ASSET_MANIFEST.md`. Never use unverified copyrighted commercial music or non-commercial (`-NC`) tracks in commercial projects.
- **Prevent AAC Priming Overruns:** Render mastered `48 kHz` stereo WAV to exact `round(duration_s * 48000)` samples and mux with `-t <exact_duration_s> -shortest -movflags +faststart`.

### 6. Exact Caption Coordinate Mapping & Accessibility (`align_captions.py`)
```text
clipRelativeSec = max(0, (sourceSec - trimBeforeSec) / playbackRate)
effectiveStartF = sceneStartFrame - cumulativeTransitionOverlapFrames
captionFrame    = effectiveStartF + round(clipRelativeSec * fps)
```
- **Readability Benchmarks (Netflix TTSG / BBC Guidelines):** Aim for `<= 20 CPS` adult (`<= 17 CPS` strict), `<= 2` lines, `<= 42` chars/line (Latin; adapt for CJK/Devanagari/Arabic), cue duration `0.83–7.0 s`, SDH tags `[music]`/`[click]` where helpful, and `hideAfterFrame` clearance before closing credits.
- **ASR Alignment Priority:** (1) Local offline `faster-whisper` (`--asr-prompt` glossary; auto-decodes via FFmpeg `16 kHz f32le` PCM avoiding Windows PyAV crashes) or `whisper.cpp` → (2) explicit `--phrase-fallback` or approximate RMS energy fallback (never claimed as phoneme-accurate). Always export `.srt` and `.vtt`.

## Concrete Techniques
- **Original Archive Guard:** Keep untouched takes in `raw/` separate from `masters/`; `normalize_vo.py` refuses overwrite without `--overwrite`.
- **Multi-Movement Music Structure:** Edit 1–2 licensed tracks into clear narrative movements (pulse → silence breath → reveal → breakdown → resolve) rather than looping one static bar.
- **Deterministic Procedural SFX:** Use `scripts/generate_procedural_assets.py` for clean rights-free UI clicks/swells when subtle tactile punctuation is needed.

## Counterexamples
- *Bad:* Adding AI voiceover to a music-led visual poetry film because a template included `voiceover-script-template.md`.
- *Bad:* Claiming "the soundtrack sounds lush, warm, and emotionally balanced" when the only check run was `-15.50 LUFS / -6.41 dBTP`.
- *Bad:* Brickwalling music to `+1.48 dBTP` clipping or burying an energetic score under flat `-36 LUFS` ducking throughout a pitch.

## Failure Modes
- **Misreporting `loudnorm` `output_i` as delivered loudness:** In FFmpeg's measurement pass, `output_i` is a *hypothetical* target preview (`-16 LUFS`), NOT the file's real loudness (`input_i`). Always read `loudness.measured_integrated_lufs` / `loudness.input_i` (or independent `ebur128`) on the delivered MP4, and pass explicit `--lufs-min` / `--lufs-max` / `--max-tp` bounds!
- **AAC true-peak overshoot:** Mastering a WAV to `-1.0..-1.2 dBTP` can decode at `-0.75 dBTP` after AAC encoding; leave `-1.6..-1.8 dBTP` WAV headroom and verify post-AAC.
- Silent audio bypassing loudness bounds (`verify_render.py` fails `-inf LUFS` unless `--allow-silent-audio` is explicit).
- Caption drift caused by reusing scratch timings after final narration edits or ignoring `trim_before_s` offsets.
- AAC priming pushing a `120.000 s` hackathon export to `120.04 s` (or `-shortest` truncating the last AAC packet during `-c:v copy` audio preservation).

## Verification Approach
Distinguish all three inspection tiers honestly in reports:
1. **Deterministic Telemetry:** `verify_render.py --measure-loudness --no-clipping`, exact sample count (`48 kHz`), AAC duration parity, caption monotonic/bounds checks.
2. **Visual Audio Inspection:** Waveform / spectrogram inspection (`showspectrumpic` if full FFmpeg available) for silence gaps, clicks, or harsh treble buildup.
3. **Actual Human / Multimodal Listening:** Required before certifying perceived vocal naturalness, musical emotion, or mix warmth—if unavailable, state explicitly that audio was NOT listened to.

## Relevant Examples
- **Narrated vocal-pocket mix (Gen 2):** Licensed multi-movement score + `900–3600 Hz` vocal-pocket carve (`-14.50 LUFS`, `-1.20 dBTP`, `0` clips) preserving both score energy and speech clarity.
- **Music-led zero-VO mix *(repo-level example `examples/vertical-slice-vernier/`)*:** Original 4-movement `48 kHz` stereo score + optical-shutter foley mastered two-pass to `-15.50 LUFS`, `-6.41 dBTP`, exact `1,152,000` samples (`24.000 s`).

### 7. Sound Design Intelligence & Contrasting Brief Examples
Treat sound effects, texture, room tone, and silence as narrative choices—never decorative noise:
- **Motivated SFX & Anticipation:** Place tactile cues strictly where visible mass/mechanics or meaning justify them (avoid generic whooshes and repetitive UI clicks on every slide). Use subtle anticipation swells before a physical reveal and crisp decay rather than stacked hits.
- **Alignment & Transcript Integrity:** Preserve exact `alignment_source` (`user_transcript`, `asr_generated`, `forced_alignment`, `rms_estimated`, `phrase_fallback`, `manually_corrected`, `unverified`). Never fabricate confidence scores or silently overwrite uncertain scientific terms, numbers, or negations.
- **Contrasting Creative Sound Strategies:**
  1. *Restrained Technical Documentary:* Real room tone + clear dialogue (`dialogue_explainer` `-16 LUFS`), minimal sparse ambient bed ducked gently under speech, zero cartoon clicks, intentional `0.6–1.2 s` breaths over key data reveals.
  2. *Energetic Product Launch:* Beat-synced pulse + concise punchy narration + sculpted vocal-pocket ducking (`sidechaincompress`) + 2–3 signature tactile transition foley accents (not 40 clicks) -> `general_web_video` (`-14 LUFS`, `-1.0 dBTP`).
  3. *Music-Led Experimental / Motion Piece:* Zero forced narration; multi-movement score (`music_led`, wider `LRA 14`) driving editorial cuts, dynamic contrast brake into near-silence before climax, and optical/mechanical texture layers.

## Source References
- Primary standards & guidance: ITU-R BS.1770-5, EBU R128 v5.0 (Nov 2023) & Tech 3341–3344, Netflix Timed Text Style Guides, BBC Subtitle Guidelines, W3C WebVTT, Unicode UAX #29 (grapheme segmentation) & UAX #9 (bidi), SPDX & Creative Commons 4.0, C2PA 2.2 specification, and Walter Murch on film sound design, silence, and dynamic contrast.
- Companion creative guide: `references/audio-creative-direction.md` (spotting sheets, voice casting, musicality, Foley, and provider selection).
- `references/lessons-learned.md`: Lessons 5, 6, 9, 15, 16, 21, H-04, H-05, H-06.
