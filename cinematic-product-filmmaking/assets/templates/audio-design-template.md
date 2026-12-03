# Audio & Sound Design Plan — `<PROJECT_NAME>`

## 1. Loudness & Mixing Architecture

| Bus / Stem | Canonical Target (Matches `references/audio-and-captions.md`) | Rules |
|---|---|---|
| Narration (`vo_*.wav`) | `-16.0 LUFS` integrated, `-1.5 dBTP` peak (`48 kHz`) | Two-pass linear normalization via `normalize_vo.py` (`--overwrite` required to replace existing); preserve natural pauses |
| Live Recording Speech | Match narration at `-16.0 to -16.5 LUFS` during spoken region | Measure raw clip loudness first; compute `volume = 10 ** ((-16.0 - L_clip) / 20)`. Mute VO over `[clipStart - 0.3s, clipEnd + 0.5s]` |
| Music Bed (Under Speech) | `-32 to -36 LUFS` effective (`16–20 LU` below narration) | Measure raw music `L_bgm` first (`volume = 10 ** ((-34 - L_bgm) / 20)`). Ramp down `0.35s` pre-VO |
| Music Bed (Instrumental Gaps) | `-24 to -28 LUFS` (`8–12 LU` below speech) | Ramp up over `0.55s` in gaps >= `0.7s`; fade to silent over `1.2–2.0s` before closing frame |
| Procedural / UI SFX | Peaks `12–18 dB` below speech (~`0.16–0.32` gain on normalized pack) | Never stack identical hits within `0.1s`; align cleanly away from hard consonant plosives |

---

## 2. Music Cue Map

- **0.0s – `<INTRO_END>`:** `<INSTRUMENTAL_ENTRANCE_CHARACTER>` (soft pulse, low percussion density while title breathes)
- **`<BUILD_START>` – `<CLIMAX_END>`:** `<RHYTHMIC_MOMENTUM_SHIFT>` (subtle harmonic lift through problem -> mechanism demo)
- **`<OUTRO_START>` – `<END>`:** `<RESOLUTION_CADENCE>` (`1.2s–2.0s` smooth tail fade, never abrupt cut)

## 3. SFX Event Table

| Frame / Global Time (`s`) | File | Event Trigger | Gain |
|---:|---|---|---:|
| `<T1>` | `wipe-whoosh.wav` | `<SCENE_TRANSITION_OR_CARD_SWEEP>` | `0.18` |
| `<T2>` | `card-pop.wav` | `<BADGE_OR_ANNOTATION_POP>` | `0.16` |
| `<T3>` | `ui-confirm.wav` | `<APPROVAL_OR_VERIFIED_STATE>` | `0.24` |

## 4. Caption & Timing Sync Source

- **Primary Source:** `asrWords` from WhisperX / forced alignment when generated.
- **Fallback Source:** Acoustic RMS envelope segmentation via `scripts/align_captions.py` (disclose as approximate when reviewing; visually inspect active word highlight timing on key phrase transitions).
