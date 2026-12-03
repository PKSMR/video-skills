# Voiceover & Caption Script — `<PROJECT_NAME>`

- **Voice Character & Pacing Direction:** `<TONE_SPEED_DELIVERY_NOTES>` (example: calm editorial narrator, natural cadence ~140–155 WPM, warm authority, zero hype)
- **TTS / Recording Setup:** `<HUMAN_MIC | MODEL_NAME_AND_VOICE_PRESET>`
- **Target Loudness:** `-16.0 LUFS` integrated, `-1.5 dBTP` true peak, `48 kHz` WAV (normalized two-pass via `scripts/normalize_vo.py`)

---

## Track-by-Track Script

| Track ID | Scene | Target Window (`s`) | Estimated Read (`s`) | Spoken Text (Exact Words) | Pronunciation / Emphasis Notes | Verified Fact Basis |
|---|---|---:|---:|---|---|---|
| `vo_01` | `Scene01` | `0.0s–<T1>s` | `<EST_S>` | `<SPOKEN_TEXT_01>` | `<PHONETIC_OR_PAUSE_HINT>` | `<CONCEPT_OR_DEMO_FACT>` |
| `vo_02` | `Scene02` | `<T1>s–<T2>s` | `<EST_S>` | `<SPOKEN_TEXT_02>` | `<PHONETIC_OR_PAUSE_HINT>` | `<CONCEPT_OR_DEMO_FACT>` |
| `vo_03` | `Scene03` | `<T2>s–<T3>s` | `<EST_S>` | `<SPOKEN_TEXT_03>` | `<PHONETIC_OR_PAUSE_HINT>` | `<REPO_OR_RECORDING_REF>` |
| `vo_04` | `Scene04` | `<T3>s–<T4>s` | `<EST_S>` | `<SPOKEN_TEXT_04>` | `<PHONETIC_OR_PAUSE_HINT>` | `<REPO_OR_RECORDING_REF>` |
| `vo_05` | `Scene05` | `<T4>s–<T5>s` | `<EST_S>` | `<SPOKEN_TEXT_05>` | `<PHONETIC_OR_PAUSE_HINT>` | `<REPO_OR_RECORDING_REF>` |
| `vo_06` | `Scene06` | `<T5>s–<T6>s` | `<EST_S>` | `<SPOKEN_TEXT_06>` | `<PHONETIC_OR_PAUSE_HINT>` | `<REPO_OR_RECORDING_REF>` |

---

## Caption Alignment Manifest Input (`captions_manifest.json`)

```json
{
  "fps": 30,
  "sources": {
    "vo_01": { "path": "public/audio/voiceover/vo_01.wav" }
  },
  "clauses": [
    {
      "source": "vo_01",
      "scene_start_frame": 12,
      "cumulative_overlap_frames": 0,
      "trim_before_s": 0.0,
      "playback_rate": 1.0,
      "t0": 0.0,
      "t1": 3.4,
      "text": "<SPOKEN_TEXT_01>",
      "emphasis": ["<KEY_WORD>"],
      "asrWords": []
    }
  ]
}
```

> Note: Populate `asrWords` (`[{ "word": "...", "start": 0.0, "end": 0.25 }]`) from WhisperX / forced alignment whenever available; otherwise `scripts/align_captions.py` falls back cleanly to RMS acoustic energy envelope segmentation (verify timing by eye on active dialogue boundaries).

## Live Speech Overlap Policy

- Whenever a screen recording contains real user speech or system TTS (such as live voice input), **mute or clear narration** across `[clipSpeechStart, clipSpeechEnd + 0.4s]` so two voices never collide.
