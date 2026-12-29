# Final Production Report — `<PROJECT_NAME>`

## 1. Deliverable Summary
- **Primary Deliverable:** `<OUT_VIDEO_PATH>` (`SHA-256: <HASH>`)
- **Preserved Fallback Cut(s):** `<PREVIOUS_VERSION_PATH_OR_NONE>`
- **Specs Verified:** `<WIDTH> × <HEIGHT>`, `<FPS> fps`, `<DURATION_S>s` (`<FRAMES>` frames; Video `<V_DUR>s`, Audio `<A_DUR>s`), `<VIDEO_CODEC>` (`<COLOR_SPACE>`), `<AUDIO_CODEC>`, `<FILE_SIZE_MB> MB`
- **Production Mode & Venue:** `<Express | Standard | Premium>` · `<Launch | Technical Hackathon | Documentary>`
- **Visual Direction:** `<ARCHETYPE_NAME>`

## 2. Narrative, Product & Engineering Highlights
- **Core Story Arc:** `<PROBLEM> -> <MECHANISM> -> <VERIFIED_PROOF> -> <ARCHITECTURE_AND_BOUNDARY>`
- **Cumulative Architecture / Technical Proof Screen Time *(if hackathon/technical)*:** `<SECONDS>s` (`<PERCENT>%`, distributed across scenes `<LIST>`)
- **Verified Claims & Evidence:**
  - `<CLAIM_1>` — verified via `<CODE_BENCHMARK_OR_SANITIZED_LIVE_PROOF>`
  - `<CLAIM_2>` — verified via `<RECORDING_OR_TEST_SUITE>`
- **Data Provenance & Disclosures:** `<REAL_VS_SYNTHETIC_VS_CONCEPTUAL_SUMMARY>`

## 3. Audio, Music & Caption Summary
- **Voiceover Source & Processing:** `<SOURCE>`, `<PACING_OR_1.0X>`, normalized to `<MEASURED_LUFS> LUFS` / `<MEASURED_TP> dBTP`
- **Music & License:** `<TRACK_AND_LICENSE>`, mixing method (`vocal-pocket ducking` / `flat-gain`), on-screen credit verified
- **Caption Timing Method & Exports:** `<faster-whisper / WhisperX | --phrase-fallback | RMS approx>`, `.srt`/`.vtt` exported, spelling verified

## 4. Technical & Visual-Density Verification Results
- `verify_render.py`: `EXIT 0` · Decode: `<PASS>` · Loudness: `<LUFS / dBTP / 0 clips>` · Color: `<bt709>` · Black frames: `<NONE>`
- **Every-Frame Flash Audit (`--check-flashes`):** `<0 white flashes, 0 unintended spikes>`
- **Visual Pacing Audit (`--check-pacing`):** `<N>` major shifts (`<RATE>/min`, avg `<INTERVAL>s`), mean MAD `<VAL>`, static holds `<COUNT>` (`<TOTAL_S>s`, `<PCT>%`)
- **Human Visual & Listening Inspection:** Pre-render QA stills inspected (`<COUNT>` frames) + final encoded-MP4 contact sheet & boundary frames inspected; audio slices directly auditioned (`<LIST_OR_NOT_AUDITIONED>`)

## 5. Known Limitations / Follow-Ups
- `<LIST_ANY_EXPLICIT_CAVEATS_OR_UNVERIFIED_ITEMS>`
