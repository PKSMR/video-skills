# Asset Manifest — `<PROJECT_NAME>`

Track every required asset, its license/provenance, exact path under `public/`, and readiness state before final render.

## 1. Screen Recordings (`public/recordings/`)

| File | Scene | Status | Verified Source Dims | Usable Trim Window (`s`) | Audio Present? | Notes / Privacy Audited? |
|---|---|---|---|---|---|---|
| `rec01_<slug>.mp4` | `Scene03` | `pending \| inspected \| cut` | `<SRC_W>×<SRC_H> @ <FPS>` | `<S_START>–<S_END>` | `yes \| no` | `<NOTES>` |
| `rec02_<slug>.mp4` | `Scene04` | `pending \| inspected \| cut` | `<SRC_W>×<SRC_H> @ <FPS>` | `<S_START>–<S_END>` | `yes \| no` | `<NOTES>` |

## 2. Narration (`public/audio/voiceover/`)

| File | Track / Scene | Status | Raw Duration (`s`) | Normalized Loudness | Trim Bounds | Source / Voice |
|---|---|---|---:|---|---|---|
| `vo_01.wav` | `Scene01` | `scratch \| raw \| normalized` | `<S>` | `-16.0 LUFS / -1.5 dBTP` | `<START>–<END>` | `<VOICE_OR_SPEAKER>` |
| `vo_02.wav` | `Scene02` | `scratch \| raw \| normalized` | `<S>` | `-16.0 LUFS / -1.5 dBTP` | `<START>–<END>` | `<VOICE_OR_SPEAKER>` |

## 3. Music & Procedural SFX (`public/audio/music/`, `public/audio/sfx/`)

| File | Role | Provenance / License | Target Mix Level (`dB` / Gain) |
|---|---|---|---|
| `<music_bed.wav>` | Continuous instrumental underscore | `<ROYALTY_FREE_OR_GENERATED_SOURCE>` | Compute dynamically from measured `L_bgm`: `-34 LUFS` under speech, `-26 LUFS` in breaks |
| `key-click.wav` / `wipe-whoosh.wav` / `ui-confirm.wav` | UI transitions & focal accents | Generated procedurally (`scripts/generate_procedural_assets.py`) | Peaks `12–18 dB` below speech (`~0.16–0.32` relative) |

## 4. Brand, Fonts, Textures & Vector Assets (`public/assets/`)

| File | Category | License / Attribution | Used In |
|---|---|---|---|
| `<logo.svg>` | Brand Logo | Official repo / project asset | `Scene01`, `Scene07` |
| `<font.ttf / woff2>` | Local Typography | `<OFL / SIL / Apache>` | `<CSS / font-face>` |
| `paper_grain.png` | Baked Tileable Texture | Generated (`scripts/generate_procedural_assets.py`) | `<PaperGrainOverlay>` |
