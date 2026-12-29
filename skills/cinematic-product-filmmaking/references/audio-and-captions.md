# Narration, Audio Mixing, Timeline Sync & Captions

## 1. Unified Loudness & Gain-Staging Policy (Single Source of Truth)

Every track is mixed cleanly in **EBU R128 LUFS** relative to measured source levels — never via blind guessed gain numbers (`volume={0.14}`).

| Bus / Element | Target Level | Rules |
|---|---|---|
| **Narration (`vo_*.wav`)** | `-16.0 LUFS` integrated, `-1.5 dBTP` ceiling (`±1.5 LU` tolerance across segments) | Two-pass linear normalization via `scripts/normalize_vo.py` (`48 kHz`, standalone voice-only masters). Check `normalization_mode === "linear"` vs `"dynamic"`. |
| **Live Demo Speech (captured in `.mp4`)** | Match narration at `-16.0 to -16.5 LUFS` during spoken region | Measure isolated speech segment LUFS via FFmpeg `loudnorm`; set `<Video volume={Math.pow(10, (-16.0 - L_clip) / 20)} />`. Never overlap VO with live speech (`0.3–0.6s` breathing guard). |
| **Music Under Speech — Frequency-Aware Vocal-Pocket Option *(Recommended for Energetic Scores)*** | Illustrative starting point: moderate broadband duck (`-6 to -9 dB`) + midband carve (`-3 to -4 dB` around `900–3600 Hz`, tuned by ear to narrator pitch & instrumentation) | Keeps bass, percussion, and harmonic highs alive while voice slices cleanly through. Implement via Python/SciPy split-band envelope or portable full FFmpeg `equalizer` + `sidechaincompress`. |
| **Music Under Speech — Simple Flat-Gain Fallback *(Express / Remotion Inline)*** | `-32 to -36 LUFS` (`16–20 LU` below narration) | Compute `v_duck = 10 ** ((-34 - L_bgm) / 20)` from measured raw track loudness `L_bgm`. Safe fallback when no frequency-selective ducking is available, though watch that music does not disappear completely on energetic cuts. |
| **Music in Instrumental Gaps (`>= 0.7s`) / Outro Swell** | `-20 to -26 LUFS` (`4–10 LU` below speech) | Ramp down over `0.25–0.35s` before speech entry; recover crisply over `0.35–0.55s` after speech completes; smooth `1.2–2.0s` fade-out before final frame. |
| **Procedural / UI SFX** | Peaks `12–18 dB` below speech (~`0.16–0.32` relative to normalized SFX pack) | Never stack identical SFX inside `0.1s` or land hard impacts across key consonant transients. |
| **Final Master Render (`verify_render.py`)** | `-14.0 to -17.5 LUFS` integrated (recommended `-14.0 to -15.5 LUFS` competitive web/hackathon), `<= -1.0 dBTP`, `0` clipped samples | Enforce via `scripts/verify_render.py --measure-loudness --lufs-min -18 --lufs-max -13 --max-tp -1.0 --no-clipping`. |

*(Projects **without narration** simply omit the VO bus and hold instrumental music steadily at `-18 to -22 LUFS`, ducking cleanly `-4 to -6 LU` only around prominent live product audio or heavy SFX.)*

---

## 2. Narration-First Production Gate & Voice Workflow

1. **Discover Current Options First:** Never lock workflows to one hardcoded model/voice. Query or ask the user for preferred narrator voice, accent, language, and register (`human recording`, `neural TTS`, `authorized reference-conditioned voice`, or `silent caption-led film`).
2. **Decouple Standalone Voice-Only Production (Standard/Premium Gate):**
   - Generate/record segmented clips (`vo_01..vo_N.wav`, one coherent narrative beat each) so weak sections can be refined individually without re-generating the entire film.
   - Keep individual narration masters **100% voice-only** (zero music, wind, or SFX baked in) for full downstream editability.
   - Assemble one continuous **combined narration-only listening preview** with natural beat spacing and get approval *before* authoring heavy multi-minute scenes.
3. **Separate Phonetic TTS Input From Canonical Display / Caption Text:**
   - Maintain both `tts_text` (e.g., phonetic spelling for acronyms, solver names, or place names so TTS pronounces them cleanly) and `canonical_text` (exact proper spelling used in SRT/VTT/on-screen captions).
   - Keep tone/pacing stage directions strictly outside the spoken payload so notes are never read aloud.
4. **Protect Originals:** Always archive untouched raw takes (`raw/`) separately from processed masters (`masters/`). `scripts/normalize_vo.py` refuses path collisions and overwrites unless `--overwrite` is explicitly passed.

---

## 3. Narration Pacing & Controlled Time-Compression Hierarchy

Follow this strict priority order whenever narration runs slower than the target runtime or energy level:
1. **Priority 1 — Tighten the Script & Re-Record Selectively:** Shorten verbose sentences through sharper writing and regenerate only the edited segments. This always yields the highest natural vocal quality.
2. **Priority 2 — Conservative Breath-Safe Internal Pause Capping (`normalize_vo.py --max-internal-pause`):** Trim dead leading/trailing air and cap overly long internal silences (e.g., `0.22–0.34 s`) using `>= 30 ms` speech-edge safety pads and `14 ms` equal-power crossfades so breaths and plosives are never clipped.
3. **Priority 3 — Bounded Formant-Preserving Tempo Compression (`librubberband`, `1.12×–1.24×`):**
   - When an already-approved narrator/dialogue track is locked and must fit a tighter ceiling (e.g., `147 s -> 120 s`) or deliver crisper founder energy without regenerating voice, use **FFmpeg `librubberband`** (`rubberband=tempo=X:pitch=1.0:formant=preserved:transients=crisp:pitchq=quality`, available in full FFmpeg builds via `normalize_vo.py --tempo`).
   - **Tailor per narrative beat** rather than using one blind global speed: keep emotional hooks, reveals, and closings slightly calmer (`1.14×–1.18×`) and technical/product demonstrations snappier (`1.20×–1.24×`).
   - **Hard guardrails:** Never exceed `1.25×` (artifacts and unnatural rush appear quickly), never use naive pitch-shifting as a substitute for energy, and **always** verify `100%` verbatim word preservation via ASR + direct human/agent listening and rebuild all captions from the newly timed masters!

---

## 4. Music Selection, Multi-Movement Editing & Exact Duration Mastering

- **Real Licensed Studio Music Over Flat Procedural Loops:** Procedural sine/marimba beds work for short ambient textures or micro-SFX, but rarely carry enough emotional energy for a 2-minute launch or hackathon film. Prefer properly licensed studio tracks (e.g., verified `CC-BY 4.0` / `CC0` / user-licensed music — verify license terms directly on the source page and include required on-screen & `ASSET_MANIFEST.md` attribution).
- **Edit Music Structurally Across Movements:** Cut and crossfade distinct sections of 1–2 complementary tracks to match narrative turns (tension pulse -> `0.5–1.0 s` pre-reveal breath/riser -> energetic reveal drop -> tense analytical breakdown -> soaring finale + clean tail resolve) rather than dropping one unchanging loop under the whole film.
- **Prevent AAC Priming Container Overruns on Strict Runtime Caps:**
  - AAC encoders add ~19–40 ms priming padding that can push a `120.000 s` (`3,600 f`) video to `120.04 s` or fail strict platform duration checks.
  - Pre-render the mastered 48 kHz stereo WAV to the **exact target sample count** (`round(duration_s * 48000)` samples, with a short zero-tail fade) and finalize the mux with `-t <exact_duration_s> -shortest -movflags +faststart`.

---

## 5. Exact Timeline Coordinate Mapping & Caption Alignment (`align_captions.py`)

Captions must account for source trimming, playback speed multipliers, scene entrance offsets, and `<TransitionSeries>` overlaps:

```text
clipRelativeSec  = max(0, (sourceSec - trimBeforeSec) / playbackRate)
effectiveStartF  = sceneStartFrame - cumulativeTransitionOverlapFrames
captionFrame     = effectiveStartF + round(clipRelativeSec * fps)
```

- Validate every timing manifest strictly: no negative times, no reversed intervals (`end <= start`), no intervals past measured media duration, and no empty tokens on repeated spaces.
- **`align_captions.py` lazy audio rule:** Sources used exclusively by pre-computed `asrWords` clauses never trigger FFmpeg audio extraction.

### Alignment Hierarchy & Windows ASR Reliability
1. **Priority 1 — Local Offline ASR / Forced Alignment (`faster-whisper`, `whisperx`, `whisper.cpp`):**
   - Prefer lightweight CPU-friendly `faster-whisper` (`ctranslate2` INT8, zero PyTorch bloat) on 16 GB Windows laptops over heavy multi-GB PyTorch stacks unless phoneme-level Wav2Vec2 alignment is specifically required.
   - **Windows Python 3.13 PyAV Fix:** Decoding WAVs via FFmpeg directly into `16 kHz` mono `f32le` PCM (`-ar 16000 -ac 1 -f f32le -`) and passing the float32 numpy array into `faster-whisper` avoids PyAV `metadata_errors` container crashes (`scripts/align_captions.py` handles this automatically when FFmpeg + numpy are present).
   - **Domain Glossary Prompting (`--asr-prompt`):** Pass product names, acronyms, and proper nouns via `--asr-prompt` (`initial_prompt`) so ASR aligns technical terms accurately, then verify final caption text against your canonical spelling table.
2. **Priority 2 — Clause / Phrase-Level Captions (`--phrase-fallback`) OR Approximate RMS Fallback:**
   - When real ASR isn't installed locally, `scripts/align_captions.py` blends `10ms` acoustic speech energy with Unicode/syllable weighting as an **approximate fallback only** (never claimed as true phoneme recognition). Inspect transitions visually or use `--phrase-fallback` for dense non-Latin / fast multilingual clauses.
3. **Accessibility, Styling & Credit Clearance:**
   - `<WordCaptionBar>` supports both `variant="bar"` (full-width accessible dock) and `variant="floating"` (translucent cinema pill), sets `role="region"`, `aria-live="polite"`, `dir="auto"`, `unicodeBidi="plaintext"`, and accepts `hideAfterFrame` so captions automatically vanish before closing attributions/credits.
   - Always export standard sidecar `--srt` and `--vtt` subtitles alongside Remotion captions (`scripts/align_captions.py --srt ... --vtt ...`).
