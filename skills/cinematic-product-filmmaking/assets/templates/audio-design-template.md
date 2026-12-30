# Audio & Sound Design Plan — `<PROJECT_NAME>`

## 1. Audio Spotting Sheet (Answer Before Creating Stems)

- **Audio Driver:** `narration_led | music_led | visual_led | documentary_ambient | muted_first`
- **Emotional Arc & Sonic Identity:** `<TIMBRAL PALETTE & PROGRESSION — e.g. felt piano + aluminum detents, OR dry field room tone, OR 120 BPM syncopated electronic>`
- **Playback Environment:** `<LAPTOP / MOBILE / STUDIO / MUTED AUTOPLAY>`
- **Hardware & Provider Selection (`python -m video_skills doctor`):** `<USER RECORDING | LICENSED TRACK | KOKORO-ONNX (24->48 kHz) | FLUIDSYNTH + SF2 | GPU MODEL | PROCEDURAL>`
- **Strategic Silence / Contrast Breaths:** `<EXACT TIMESTAMPS OF 0.4–1.2 s BREATHS OR BRAKES>`

---

## 2. Loudness, Dialogue Foreground Law & Exact-Duration Mastering

> **DIALOGUE FOREGROUND LAW (Narrated Films Only):** Whenever narration carries important information, speech intelligibility takes strict priority (`+8 to +12 dB` active-speech DMR measured on isolated stems via `python -m video_skills qa --voice-stem ... --music-stem ...`). Omit dialogue-first ducking on non-narrated / music-led films.

| Bus / Stem | Target (Matches `references/audio-and-captions.md` & `video_skills/audio_profiles.py`) | Rules |
|---|---|---|
| Narration *(if narrated)* | `-16.0 LUFS` integrated, `-1.5 dBTP` (`48 kHz`) | Human recording preferred; standalone masters via `normalize_vo.py`; keep raw takes untouched; enforce zero phrase overlap |
| Live Recording Speech *(if applicable)* | Match narration (`-16.0 to -16.5 LUFS`) during spoken region | Measure raw clip loudness first; mute VO over `[clipStart - 0.3s, clipEnd + 0.5s]` |
| Music Under Speech *(Phrase-Aware Vocal-Pocket)* | Target **`+8 to +12 dB` active-speech DMR** (`-6 to -10 dB` phrase-held dip + `-2 to -4 dB` carve in `900–3600 Hz`) | Merge gaps `< 0.55 s` (zero word-to-word pumping); ramp down **`80–150 ms` pre-speech**, hold through phrase, recover **`400–800 ms`** into speech-free music (`ducking_profile="phrase_vocal_pocket"`) |
| Music (Speech-Free / Music-Led) | Matches selected profile (`music_led` `-14.5 LUFS`, `dialogue_explainer` `-16.0 LUFS`, `broadcast_ebu_r128` `-23.0 LUFS`) | Full musical energy, bass, percussion, and harmonic swells bloom naturally when narration pauses or is absent |
| Material Foley & Ambience | Peaks `12–18 dB` below primary bus | Motivated by physical motion only; never spam generic UI clicks/whooshes |
| Final Stereo Master (`48 kHz`) | Pre-encode WAV headroom **`-1.6 to -1.8 dBTP`** (linear `LRA >= 14` on voice-first mixes) so delivered AAC MP4 meets target LUFS and **`<= -1.0 dBTP`**, `0` clips | Build to **exact** `round(duration_s * 48000)` samples; mux with `-t <exact_dur> -shortest -movflags +faststart`; verify delivered MP4 `input_i` (NEVER `output_i`) + `--check-stereo` |

---

## 3. Musical Arrangement / Cue Map

- **Source & 4-Way License Record:** `<TRACK / PROVIDER>` — Code license: `<...>`, Weights/SoundFont license: `<...>`, Output/Sync rights: `<...>`, Required Credit: `<...>`
- **Act / Section Progression:** `<Hook -> Establishment -> Development -> Build -> Break -> Climax -> Resolution>` with exact timestamps `[start_s, end_s)`

## 4. Material Foley & Sound-Bridge Cue Table

| Global Time (`s`) | Sound / Material | Visual Action or Bridge Trigger | Role (`Anticipation | Transient | Body | Detail | Decay | J/L-Cut`) |
|---:|---|---|---|
| `<T1>` | `<SPECIFIC MATERIAL SOUND>` | `<PHYSICAL MOTION / CUT>` | `<ROLE>` |

## 5. Verification & Modality-Honest Sign-Off

- **Delivered MP4 Telemetry (`verify_render.py --measure-loudness --no-clipping --check-stereo`):** `measured_integrated_lufs`, `measured_true_peak_dbtp`, `clipped_samples`, `stereo_correlation`, `mono_sum_loss_db`
- **Isolated-Stem DMR (`video_skills qa --voice-stem ... --music-stem ...`):** `active_dmr_db`, `worst_phrase_dmr_db`, `speech_free_music_recovery_db` *(or `not_applicable_music_led`)*
- **Caption Sync Source *(if captioned)*:** `<faster-whisper | whisper-cpp | pre-computed asrWords | phrase_fallback | rms_estimated>`
- **Direct Listening Audit:** `<EXACT PLAYBACK SLICES AUDITIONED BY EAR — or explicit LISTENING_NOT_EXECUTED>`
