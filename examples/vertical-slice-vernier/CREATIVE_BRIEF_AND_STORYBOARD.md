# WP01.5 Vertical Slice — Creative Brief, Visual Treatment & Storyboard

## 1. Creative Brief
- **Title:** **VERNIER** — *Precision Time & Geometry Instrument* (fictional original open-source creative-engineering tool)
- **Format:** `1920 × 1080` (`16:9`), exact `30/1` fps, `24.000 s` (`720` frames), `48 kHz` stereo audio (`1,152,000` exact samples), `bt709`
- **Workflow Driver:** `music_led` / `visual_led` (instrumental multi-movement score + tactile sound design + architectural typography; zero synthetic TTS narration)
- **Core Creative Thesis:** Floating-point approximations silently fracture creative timelines over time; exact rational geometry and fingerprint-verified scenes turn revision from a destructive gamble into precision craft.
- **Rights & Provenance:** 100% original procedural SVG geometry, React/Remotion motion choreography, system geometric typography, and original Python-synthesized stereo score + foley SFX (`MIT`, zero third-party or private assets).

---

## 2. Visual Treatment
- **Aesthetic Formula:** `60% Swiss Watchmaker Optical Reticle + 25% Brushed Graphite & Burnished Brass Instrument Dial + 15% High-Contrast Editorial Typography`
- **Color Polarity & Arc:**
  - *Act I (`0.0–6.0 s`, Obsidian `#0C1016`):* Deep dark optical instrument field; brass `#D99B26` reference vs vermilion `#E04F33` drift trace — creates immediate visual tension.
  - *Act II (`6.0–14.0 s`, Architectural Ivory `#F3EFE6`):* Clean daylight drafting shift (`15 f` optical shutter wipe) proving mathematical clarity as brass caliper jaws snap onto exact half-open `[start, end)` rational intervals (`30000 / 1001`).
  - *Act III (`14.0–19.5 s`, Deep Slate `#11161F`):* Studio engineering stage (`15 f` vertical curtain) showing selective fingerprint seals: `S01` and `S03` remain emerald-locked (`#22A06B`) while `S02` recomputes in brass.
  - *Act IV (`19.5–24.0 s`, Obsidian `#0C1016`):* Concentric engraved reticle convergence (`15 f` shutter lock) resolving into the `VERNIER` wordmark and quiet final breath.
- **Motion Physics:** Mechanical precision springs (`damping: 20, stiffness: 260`) paired with crisp cubic-bezier baseline masks (`cubic-bezier(0.16, 1, 0.3, 1)`). Zero CSS `blur()`, zero generic purple-cyan gradients, zero stock card grids.

---

## 3. Storyboard & Shot Plan (`720` Frames Exact = `195 + 255 + 180 + 135 - 45` Overlap)

| Scene ID | Global Frames `[start, end)` | Dur (`s`/`f`) | Out Overlap | Visual Action & Composition | Audio / Rhythm Cue |
|---|---:|---:|---:|---|---|
| `scene_01_drift` | `[0, 195)` | `6.5 s` (`195 f`) | `15 f` (`0.5 s`) wipe | Left `55%`: Engraved 120-tick watchmaker dial + coupled reference/drift phase waveforms separating (`0.00 ms -> +36.04 ms`). Right `45%`: Staggered baseline-masked thesis `FLOAT DRIFTS. FRAMES SLIP.` + live drift readout. | Analog 120 BPM clock detents + warm detuned A-minor tension drone; shutter riser at `5.6 s`. |
| `scene_02_rational` | `[180, 435)` | `8.5 s` (`255 f`) | `15 f` (`0.5 s`) curtain | Daylight ivory drafting table. Center-left: Animated brass caliper jaws closing onto exact `30000 / 1001` lattice with locked dual sine trace (`0.000 ms ERROR`). Right: `EXACT RATIONAL TIME.` + half-open `[start, end)` proof bar. | Crisp mechanical detent at `6.0 s`; bright harmonic arpeggio locking to grid + caliper snap accents. |
| `scene_03_selective` | `[420, 600)` | `6.0 s` (`180 f`) | `15 f` (`0.5 s`) shutter | Asymmetric top thesis `CHANGE ONE SCENE. PRESERVE THE REST.` over 3-module editorial rail (`S01 VERIFIED`, `S02 RECOMPUTED`, `S03 PRESERVED`) with flowing optical packets and fingerprint hash badges. | Polyrhythmic studio pulse + brass chime when S02 seal locks into S01/S03 chain. |
| `scene_04_lock` | `[585, 720)` | `4.5 s` (`135 f`) | `0 f` | Concentric 4-quadrant brass reticle converges into central optical crosshair; tracked `VERNIER` lockup + hairline rule + `ZERO DRIFT · EXACT RATIO` resolves into calm `0.6 s` tail. | Resonant open-fifth brass chord resolving cleanly to exact digital zero at sample `1,152,000`. |
