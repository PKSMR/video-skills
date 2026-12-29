# Voiceover & Caption Script — `<PROJECT_NAME>`

- **Narration-First Gate:** Lock segmented standalone **voice-only** masters (`raw/` preserved untouched, `masters/` normalized to `-16.0 LUFS / -1.5 dBTP`, `48 kHz` mono WAV) + one continuous **voice-only combined listening preview** before building heavy multi-scene visuals.
- **Voice Character & Pacing Direction:** `<TONE_SPEED_DELIVERY_NOTES>` (example: articulate founder-documentary cadence, crisp clarity, natural energy variations across stakes -> reveal -> technical proof -> human close; zero corporate hype)
- **TTS / Recording Setup:** `<HUMAN_MIC | PROVIDER_AND_VOICE_PRESET>`
- **Pacing Adjustment Policy:** Shorten verbose passages via stronger writing first. If locked approved voice masters must fit a tighter ceiling without re-recording, apply breath-safe internal pause capping (`--max-internal-pause 0.22–0.34`) and optional formant-preserving `librubberband` (`--tempo 1.12–1.24`, slower on hooks/closings, snappier on technical sections), then re-verify 100% verbatim dialogue via ASR + direct listening and rebuild all captions.

---

## Track-by-Track Script (Phonetic TTS vs. Canonical Display Spelling)

| Track ID | Scene | Target Window (`s`) | Master Dur (`s`) | Canonical Display / Caption Text (Exact Spelling) | TTS Phonetic Input (`tts_text`, if different) | Performance & Breathing Notes | Verified Claim ID |
|---|---|---:|---:|---|---|---|---|
| `vo_01` | `Scene01` | `0.0s–<T1>s` | `<DUR>` | `<CANONICAL_TEXT_01>` | `<PHONETIC_IF_NEEDED>` | `<TONE_AND_BREATH_AFTER>` | `C1` |
| `vo_02` | `Scene02` | `<T1>s–<T2>s` | `<DUR>` | `<CANONICAL_TEXT_02>` | `<PHONETIC_IF_NEEDED>` | `<TONE_AND_BREATH_AFTER>` | `C2` |
| `vo_03` | `Scene03` | `<T2>s–<T3>s` | `<DUR>` | `<CANONICAL_TEXT_03>` | `<PHONETIC_IF_NEEDED>` | `<TONE_AND_BREATH_AFTER>` | `C3` |

---

## Domain Vocabulary Prompt (`--asr-prompt`)

```text
<BrandName>, <TechnicalAcronym>, <ProperNoun1>, <ProperNoun2>, <DomainTerm>
```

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
      "text": "<CANONICAL_TEXT_01>",
      "emphasis": ["<KEY_WORD>"],
      "asrWords": []
    }
  ]
}
```

> Note: Populate `asrWords` from local offline ASR (`align_captions.py --transcribe-tool faster-whisper --asr-prompt "..."`) whenever available, then verify technical proper nouns against canonical spelling; otherwise use `--phrase-fallback` or inspect approximate RMS timings visually.

## Live Speech Overlap Policy

- Whenever a screen recording contains real user speech or system TTS, **mute or clear narration** across `[clipSpeechStart, clipSpeechEnd + 0.4s]` so two voices never collide.
