# Narration, Audio Mixing, Timeline Sync & Captions

## 1. Unified Loudness & Gain-Staging Policy (Single Source of Truth)

Every track is mixed cleanly in **EBU R128 LUFS** relative to measured source levels — never via blind guessed gain numbers (`volume={0.14}`).

| Bus / Element | Target Level | Rules |
|---|---|---|
| **Narration (`vo_*.wav`)** | `-16.0 LUFS` integrated, `-1.5 dBTP` ceiling (`±1.5 LU` tolerance across segments) | Two-pass linear normalization via `scripts/normalize_vo.py` (`48 kHz`, zero time-stretch/pitch-shift). Check `normalization_mode === "linear"` vs `"dynamic"`. |
| **Live Demo Speech (captured in `.mp4`)** | Match narration at `-16.0 to -16.5 LUFS` during spoken region | Measure isolated speech segment LUFS via FFmpeg `loudnorm`; set `<Video volume={Math.pow(10, (-16.0 - L_clip) / 20)} />`. Never overlap VO with live speech (`0.3–0.6s` breathing guard). |
| **Background Music Underscore (under speech)** | **-32 to -36 LUFS** (`16–20 LU` below narration) | Compute `v_duck = 10 ** ((-34 - L_bgm) / 20)` from measured raw track loudness `L_bgm`. Guarantees crisp speech legibility on laptop/mobile speakers. |
| **Background Music (instrumental gaps >= 0.7s / outro swell)** | **-24 to -28 LUFS** (`8–12 LU` below speech) | Ramp down over `0.35s` before speech entry; ramp up over `0.55s` after speech completes; smooth `1.2–2.0s` fade-out before final frame. |
| **Procedural / UI SFX** | Peaks **12–18 dB** below speech (~`0.16–0.32` relative to normalized SFX pack) | Never stack identical SFX inside `0.1s` or land hard impacts across key consonant transients. |
| **Final Master Render (`verify_render.py`)** | `-14.0 to -17.5 LUFS` integrated (recommended `-14 to -16 LUFS` web/hackathon), `<= -1.0 dBTP`, `0` clipped samples | Enforce via `scripts/verify_render.py --measure-loudness --lufs-min -18 --lufs-max -13 --max-tp -1.0 --no-clipping`. |

*(Projects **without narration** simply omit the VO bus and hold instrumental music steadily at `-18 to -22 LUFS`, ducking cleanly `-4 to -6 LU` only around prominent live product audio or heavy SFX.)*

---

## 2. AI TTS & Human Narration Workflow

1. **Discover Current Options First:** Never lock workflows to one hardcoded model/voice. Query or ask the user for preferred narrator voice, accent, language, and register (`human recording`, `neural TTS`, or `silent caption-led film`).
2. **Separate Style Direction from Literal Text:** Keep tone/pacing cues outside the spoken payload so stage notes are never read aloud.
3. **Protect Originals:** Store raw narration backups before running `scripts/normalize_vo.py` (which refuses path collisions and destination overwrites by default unless `--overwrite` is explicitly given).
4. **Drive Editing From Measured Audio Duration:** Record/generate VO before locking final scene lengths in Standard/Premium modes; add breathing padding cleanly around sentences rather than compressing spoken words.

---

## 3. Exact Timeline Coordinate Mapping (`align_captions.py`)

Captions must account for source trimming, playback speed multipliers, scene entrance offsets, and `<TransitionSeries>` overlaps:

```text
clipRelativeSec  = max(0, (sourceSec - trimBeforeSec) / playbackRate)
effectiveStartF  = sceneStartFrame - cumulativeTransitionOverlapFrames
captionFrame     = effectiveStartF + round(clipRelativeSec * fps)
```

- Validate every timing manifest strictly: no negative times, no reversed intervals (`end <= start`), no intervals past measured media duration, and no empty tokens on repeated spaces.
- **`align_captions.py` lazy audio rule:** Sources used exclusively by pre-computed `asrWords` clauses never trigger FFmpeg audio extraction.

---

## 4. Caption Alignment Hierarchy & Accessibility

1. **Priority 1 — Word-Level Forced Alignment / Local ASR (`faster-whisper`, `whisperx`, `whisper.cpp`):** Extract verified word timestamps locally using pre-downloaded models (never auto-downloading multi-GB weights without user consent), then verify technical/multilingual proper nouns manually.
2. **Priority 2 — Clause / Phrase-Level Captions (`--phrase-fallback`) OR Approximate RMS Acoustic Fallback:**
   - When real ASR isn't installed locally, `scripts/align_captions.py` blends `10ms` acoustic speech energy with Unicode/syllable weighting to estimate highlight sweeps — **strictly an approximate fallback**, never claimed as true phoneme recognition. Visually inspect word transitions or use `--phrase-fallback` for dense non-Latin / fast multilingual clauses where clean phrase cards read better than rough word hops.
3. **Accessibility & Exports:**
   - `<WordCaptionBar>` sets `role="region"`, `aria-live="polite"`, `dir="auto"`, `unicodeBidi="plaintext"`, wraps long phrases safely within `getSafeArea()`, and scales height/font cleanly across `16:9`, `9:16`, and `1:1`.
   - Export standard sidecar `--srt` and `--vtt` subtitles alongside Remotion captions (`scripts/align_captions.py --srt ... --vtt ...`) for YouTube/GitHub/player accessibility.
