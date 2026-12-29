# Audio & Sound Design Plan — `<PROJECT_NAME>`

## 1. Loudness, Ducking & Exact-Duration Mastering Architecture

| Bus / Stem | Canonical Target (Matches `references/audio-and-captions.md`) | Rules |
|---|---|---|
| Narration (`01_narration_stem.wav`) | `-16.0 LUFS` integrated, `-1.5 dBTP` peak (`48 kHz`) | Standalone voice-only masters via `normalize_vo.py`; preserve raw takes untouched |
| Live Recording Speech | Match narration at `-16.0 to -16.5 LUFS` during spoken region | Measure raw clip loudness first; mute VO over `[clipStart - 0.3s, clipEnd + 0.5s]` |
| Music Bed Under Speech *(Cinema Vocal-Pocket Standard)* | `-6 to -9 dB` broadband duck + **`-3 to -4 dB` carve in `900–3600 Hz`** | Keeps bass, percussion, and soaring highs alive without masking speech (or use `-32 to -36 LUFS` flat-gain fallback for simple Remotion inline mixes) |
| Music Bed (Instrumental Gaps `>= 0.7s`) | `-20 to -26 LUFS` (`4–10 LU` below speech) | Duck down `0.25–0.35s` pre-VO; recover crisply `0.35–0.55s` post-VO; smooth `1.2–2.0s` outro resolve |
| Ambience & Procedural SFX (`03/04` stems) | Peaks `12–18 dB` below speech | Never stack identical hits within `0.1s`; avoid harsh treble clutter (`> 2.5 kHz`) |
| Final Stereo Master (`00_master.wav`) | `-14.0 to -15.5 LUFS` (web/hackathon), `<= -1.0 dBTP`, `0` clips | Build to **exact** `round(duration_s * 48000)` samples; finalize MP4 with `-t <exact_dur> -shortest` to avoid AAC priming overrun |

---

## 2. Multi-Movement Licensed Music Cue Map

- **Source & Verified License:** `<TRACK_TITLE_1 / TRACK_TITLE_2>` by `<COMPOSER>` (`<LICENSE_URL>`) — verified commercial/hackathon permissible; on-screen credit string: `<EXACT_CREDIT>`
- **Movement 1 (`0.0s – <T_REVEAL>`):** `<TENSION / PULSE>` — establishes immediate stakes and momentum
- **Breath / Riser (`<T_REVEAL - 0.7s> – <T_REVEAL>`):** Brief acoustic hush/riser clearing space for the product reveal drop
- **Movement 2 (`<T_REVEAL> – <T_BREAKDOWN>`):** `<ENERGY_DROP_AND_DRIVE>` — propels product & engineering proof
- **Movement 3 (`<T_BREAKDOWN> – <T_CLIMAX>`):** `<ANALYTICAL_TENSION / PROOF_SWELL>` — underlines boundary/failure proof then builds into live architecture
- **Movement 4 (`<T_CLIMAX> – <END>`):** `<RESOLUTION_AND_TAIL>` — warm emotional lift resolving cleanly to `0` at exact final frame

## 3. SFX Event Table

| Global Time (`s`) | File | Event Trigger | Gain |
|---:|---|---|---:|
| `<T1>` | `wipe-whoosh.wav` | `<SCENE_TRANSITION_OR_RISER>` | `0.18` |
| `<T2>` | `card-pop.wav` | `<BADGE_OR_METRIC_LOCK>` | `0.16` |
| `<T3>` | `ui-confirm.wav` | `<VERIFIED_STATE_OR_EXPORT>` | `0.24` |

## 4. Verification & Direct Listening Sign-Off

- **Caption Sync Source:** `<faster-whisper / WhisperX with --asr-prompt | --phrase-fallback | RMS fallback (approx)>`
- **Direct Listening Audit Slices:** List exact audition slices verified by ear (never claim listening without playback): `<01_open_to_problem, 02_reveal_drop, 03_climax_proof, 04_outro>`
