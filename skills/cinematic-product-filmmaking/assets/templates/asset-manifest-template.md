# Asset Manifest & Claim-Evidence Registry — `<PROJECT_NAME>`

Track every required asset, license/provenance, data transparency status, and verified factual claim before final render.

## 1. Screen Recordings & Automated Captures (`public/recordings/`)

| File | Scene | Capture Method | Verified Dims | Usable Window (`s`) | Hygiene Audited? (Scrollbar / Toast / PII) |
|---|---|---|---|---|---|
| `rec01_<slug>.mp4` | `Scene03` | `raw_trimmed \| playwright_dpr2` | `<SRC_W>×<SRC_H> @ <FPS>` | `<S_START>–<S_END>` | `yes \| no` |
| `ui_dom_boxes.json` | `Scene04` | `playwright getBoundingClientRect()` | `<SRC_W>×<SRC_H>` | `N/A` | `yes` |

## 2. Narration (`public/audio/voiceover/`)

| File | Track / Scene | Status | Raw Dur (`s`) | Master Dur (`s`) | Pacing / Tempo | Loudness | Source / Voice |
|---|---|---|---:|---:|---|---|---|
| `vo_01.wav` | `Scene01` | `raw \| normalized \| paced` | `<RAW_S>` | `<OUT_S>` | `1.00× \| 1.18× RB` | `-16.0 LUFS / -1.5 dBTP` | `<VOICE_OR_SPEAKER>` |

## 3. Music & Procedural SFX (`public/audio/music/`, `public/audio/sfx/`)

| File | Role | Provenance & Verified License | On-Screen Credit Required? | Mix Strategy |
|---|---|---|---|---|
| `<studio_score.mp3>` | Multi-movement underscore | `<COMPOSER — CC-BY 4.0 / CC0 / LICENSED URL>` | `yes (exact credit string) \| no` | Vocal-pocket duck (`-7 dB` broad + `-3.5 dB` `900–3600 Hz`) |
| `ui-confirm.wav` | Focal accents & transitions | Generated (`scripts/generate_procedural_assets.py`) | `no` | Peaks `12–18 dB` below speech |

## 4. Brand, Fonts, Geospatial / Datasets & Visual Plates (`public/assets/`)

| File / Dataset | Category | Provenance & License | Data Status (`Real \| Historical \| Synthetic \| Conceptual`) | Attribution Included? |
|---|---|---|---|---|
| `<font.woff2>` | Local Typography | `SIL OFL 1.1 / Apache-2.0` | `N/A` | `yes` |
| `<dataset_or_plate>` | Geospatial / Documentary Plate | `<SOURCE / DOI / LICENSE>` | `<REAL / SYNTHETIC / CONCEPTUAL>` | `yes` |

## 5. Claim-Evidence & Forbidden-Claims Registry

| ID | Proposed Claim / Metric | Source File / Live Proof Artifact | Commit / Date | Verified? | Limitations / Required Qualifier | Status |
|---|---|---|---|---|---|---|
| `C1` | `<EXACT_METRIC_OR_CAPABILITY>` | `<path/to/code_or_benchmark.json>` | `<SHA>` | `Yes` | `<SYNTHETIC_DEFAULTS / TEST_SUITE_SCOPE>` | **APPROVED** |
| `F1` | `<UNVERIFIED_OR_STALE_CLAIM>` | `<origin_doc>` | `<SHA>` | `Refuted` | `<WHY_FORBIDDEN>` | **FORBIDDEN** |
