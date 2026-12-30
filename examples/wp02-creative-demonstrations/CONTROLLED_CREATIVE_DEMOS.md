# WP02 Controlled Creative Demonstrations (3 Distinct Genres)

> **Attribution & Scope Disclaimer:** These three controlled creative demonstrations were authored by the **WP02 implementation agent** (NOT independent blind benchmark agents) to prove concretely how WP02's adaptive routing, 10-field concept architecture, 11 narrative strategies, creative memory, and progressive reference loading diverge across genuinely different briefs, compared side-by-side against frozen **v1.3 (`6ce6a63`)** behavior. They are development demonstrations—not independent behavioral benchmark scores and not the full WP08 showcase program.

---

## Side-by-Side Routing & Context Efficiency Summary

| Dimension | Demo A — Authentic Software Product Launch (*TraceGrid*) | Demo B — Evidence-Led Scientific Explainer (*AquiferBalance*) | Demo C — Music-Led Abstract Motion Film (*Resonance Study 04*) |
|---|---|---|---|
| **Primary Driver** | `live_demo_led` + `narration_led` | `discovery_abt` + `narration_led` | `music_led` (**zero voiceover**) |
| **Narrative Structure** | Demonstration-Led + Problem-Solution | Evidence-Led Scientific + ABT (*And–But–Therefore*) | Music-Led Visual Metaphor (Pulse → Brake → Release → Stillness) |
| **Duration / Aspect / FPS** | `45.000 s` (`1350f`), `16:9`, `30/1` fps | `60.000 s` (`1440f`), `16:9`, `24/1` fps | `20.000 s` (`600f`), `9:16` vertical, `30/1` fps |
| **Visual System** | Daylight alabaster UI macro (`250%` micro-crops) + obsidian terminal proof | Warm archival drafting paper + Tufte small multiples (`Lie Factor = 1.0`) + honest synthetic/real badges | High-contrast obsidian → vermilion kinetic acoustics + symmetrical breathing grid |
| **Motion Language** | Crisp anchored `1.00→1.10` UI pushes, zero fake camera shake, `0.25 s` detent reveals | Measured `3.5–6.0 s` comprehension holds, gentle editorial ease-out, sequential layering (Mayer) | Beat-locked `1–2f` pre-transient geometric snaps braking into `3.2 s` intentional closing stillness |
| **Sound Strategy** | Voice-only preview gate → `-16 LUFS` founder VO + vocal-pocket ducked score (`900–3600 Hz`) + crisp UI clicks | Calm documentary VO (`-16 LUFS`) + warm sub-600 Hz ambient bed + `0.8 s` pre-reveal quiet breath | Pure `48 kHz` rhythmic score + tactile foley (`-15.5 LUFS`), `24 dB` pre-climax drop, **no VO bus** |
| **WP02 References Loaded** | `SKILL.md` (`~1,586` tok) + `workflow-routing`, `creative-direction`, `annotation-tracking`, `audio-and-captions` (`~9,842` est. tok total) | `SKILL.md` (`~1,586` tok) + `creative-direction`, `cinematography-and-editing`, `product-verification`, `audio-and-captions` (`~10,605` est. tok total) | `SKILL.md` (`~1,586` tok) + `creative-direction`, `cinematography-and-editing`, `audio-and-captions` (`~8,541` est. tok total; skips narration/UI tracking/hackathon rules) |
| **Frozen v1.3 (`6ce6a63`) Contrast** | Loaded `3,065` tok `SKILL.md` + pushed broad hackathon/cinema tropes without separating live-demo vs hackathon proof depth | Pushed `1.5–3.0 s` energetic development cadence & banned gradients universally; lacked ABT + Tufte `Lie Factor = 1.0` rules | Still steered Standard/Premium films toward Narration-First Gate + `"Anti-Slop"` universal bans rather than native music-led structure |
| **Canonical Project Proof** | [`demo_a_software_launch.project.json`](demo_a_software_launch.project.json) | [`demo_b_scientific_explainer.project.json`](demo_b_scientific_explainer.project.json) | [`demo_c_music_motion.project.json`](demo_c_music_motion.project.json) |

---

## Demo A — Authentic Software Product Launch (*TraceGrid*: Local-First Distributed Trace Inspector)

- **Brief:** 45 s `16:9` launch video for senior backend engineers; real 1080p UI capture + real p99 latency CSV (`median tie: 14.2 ms vs 14.3 ms; p99 win: 22 ms vs 68 ms`).
- **10-Field Concept:**
  1. *Central Thesis:* Tail-latency bugs hide inside averaged dashboards; TraceGrid exposes the exact `p99` span locally in one click.
  2. *Audience Promise:* Engineers verify real UI speed and honest `p99` proof—zero hype.
  3. *Narrative Perspective:* Working engineer inspecting a live production trace.
  4. *Visual Metaphor:* Vernier oscilloscope lock—zooming from noisy cluster timeline straight into one rogue `68 ms` span.
  5. *Emotional Tone:* Sharp, respectful, unhurried confidence.
  6. *Design Language:* Product's authentic light-mode UI (`#F8FAFC` / `#0F172A`) paired with dark terminal trace proof; zero neon glow clichés.
  7. *Motion Language:* Anchored `1.00 → 1.10` macro UI pushes + `SourceMagnifier` `2.5×` loupe; zero fake camera wobble.
  8. *Sound Language:* Founder-clear VO (`-16 LUFS`) locked via Narration-First Gate + subtle percussion score with `900–3600 Hz` vocal-pocket carve + restrained click foley.
  9. *Production Feasibility:* 100% feasible on 16 GB CPU laptop (`Playwright` DPR 2 capture + `ViewportFrame` + `verify_render.py`).
  10. *Potential Weaknesses:* Dense waterfall UI becomes unreadable unless micro-cropped to `>= 220%` focal regions.
- **4-Scene Shot Plan (`45.000 s` exact @ `30/1` fps, `15f` overlaps):**
  - `s01_hook [0, 315)` (`10.5 s`): Split-screen honest benchmark—median tie (`14.2 ms` vs `14.3 ms`) explicitly shown beside `p99` spike (`68 ms`).
  - `s02_live_trace [300, 765)` (`15.5 s`): Authentic UI recording inside `ViewportFrame` (`chrome="minimal"`) + `SourceMagnifier` isolating exact blocking DB lock span.
  - `s03_architecture [750, 1125)` (`12.5 s`): Active local-first query flow (`StagePipeline` with moving optical trace pulse) + sanitized CLI verification output.
  - `s04_close [1110, 1350)` (`8.0 s`): Calm light-canvas lockup with exact install command and honest scope note.

---

## Demo B — Evidence-Led Scientific / Technical Explainer (*AquiferBalance*: Satellite-Informed Groundwater Recharge)

- **Brief:** 60 s `16:9` explainer for hydrology policy reviewers & researchers; combines real GRACE satellite anomaly curves with clearly labeled *illustrative* basin recharge projections.
- **10-Field Concept:**
  1. *Central Thesis:* **And** surface reservoirs look healthy after wet monsoons, **But** deep aquifers continue declining silently below detection, **Therefore** pairing satellite gravity anomalies with borewell telemetry reveals the true recharge deficit before wells run dry.
  2. *Audience Promise:* Policy reviewers can distinguish observed satellite measurements from modeled projections at a glance.
  3. *Narrative Perspective:* Clear-eyed scientific investigator.
  4. *Visual Metaphor:* Cross-sectional geological ledger—surface water line above, quiet subterranean balance sheet below.
  5. *Emotional Tone:* Grounded, transparent, authoritative calm.
  6. *Design Language:* Archival warm stone (`#F5F3EE`) + slate ink (`#1C242B`) + Tufte high data-ink small multiples (`Lie Factor = 1.0`, zero-anchored Y-axes, direct curve labels, explicit `OBSERVED` vs `ILLUSTRATIVE MODEL` pills).
  7. *Motion Language:* Measured editorial ease-out (`3.5–6.0 s` comprehension holds honoring Mayer Segmenting & Coherence—no artificial `2 s` jump cuts).
  8. *Sound Language:* Unhurried documentary VO (`-16 LUFS`) + warm sub-600 Hz cello/room-tone ambience + `0.9 s` strategic silence drop right before the deficit curve crosses zero.
  9. *Production Feasibility:* Pure 2D SVG/Remotion data graphics + static verified elevation plates—renders fast on CPU without WebGL.
  10. *Potential Weaknesses:* Risk of viewer conflating modeled scenario with observed measurements if `ILLUSTRATIVE` badges are too subtle (mitigated via persistent corner provenance pill).
- **4-Scene Shot Plan (`60.000 s` exact @ `24/1` fps, `12f` overlaps):**
  - `s01_and_baseline [0, 348)` (`14.5 s`): **AND** — Surface reservoir recovery curve (`OBSERVED` badge, proportional axis).
  - `s02_but_deficit [336, 756)` (`17.5 s`): **BUT** — Cross-section lowers below surface; `0.9 s` acoustic drop reveals subterranean decline (`Tufte` small multiples across 3 basins).
  - `s03_therefore_method [744, 1188)` (`18.5 s`): **THEREFORE** — Transparent 2-source fusion (satellite anomaly + borewell sensor) with explicit uncertainty band and `ILLUSTRATIVE SCENARIO` tag.
  - `s04_limits_close [1176, 1440)` (`11.0 s`): Calm summary of verified limits + open dataset citation.

---

## Demo C — Music-Led Abstract Motion-Design Film (*Resonance Study 04*)

- **Brief:** 20 s `9:16` vertical social motion piece showcasing an acoustic synthesizer's harmonic phase engine—**zero voiceover**, pure rhythmic sound & geometric craft.
- **10-Field Concept:**
  1. *Central Thesis:* Make harmonic phase alignment visible and physical in 20 seconds without a single spoken sentence.
  2. *Audience Promise:* Immediate visceral curiosity on both muted autoplay and full-volume headphones.
  3. *Narrative Perspective:* Pure abstract instrument choreography.
  4. *Visual Metaphor:* Acoustic nodal lattice—scattered out-of-phase partials snapping into crisp standing-wave geometry on the musical drop.
  5. *Emotional Tone:* Kinetic, tactile, restrained climax.
  6. *Design Language:* Deep obsidian (`#0B0E14`) + crisp ivory hairlines + single high-chroma vermilion nodal accent (`<= 12%` frame area), built around `9:16` vertical safe-area bands.
  7. *Motion Language:* Rhythmic `120 BPM` geometric pulses landing `2 frames` ahead of percussion transients, braking cleanly via a `0.8 s` stillness drop into a `3.2 s` calm symmetrical lockup (intentional stillness, not stagnation).
  8. *Sound Language:* Pure `48 kHz` mastered stereo synth/percussion movements (`-15.5 LUFS`, `-1.5 dBTP`, `0` clips) + `24 dB` pre-drop silence vacuum; **Narration-First Gate explicitly omitted**.
  9. *Production Feasibility:* 100% deterministic SVG + Remotion (`600` frames @ `30/1` fps); renders in `< 35 s` on 16 GB CPU laptop.
  10. *Potential Weaknesses:* Vertical `9:16` platform UI chrome (bottom 22% / right edge) can clip low-positioned titles unless anchored via `getSafeArea(1080, 1920)`.
- **3-Scene Shot Plan (`20.000 s` exact @ `30/1` fps, `10f` overlaps):**
  - `s01_phase_scatter [0, 220)` (`7.333 s`): Unaligned oscillating arcs building at `120 BPM` inside vertical center band.
  - `s02_brake_and_lock [210, 440)` (`7.667 s`): `0.8 s` `24 dB` acoustic drop → vermilion nodal standing-wave snap on beat drop (`2f` visual lead).
  - `s03_still_resolve [430, 600)` (`5.667 s`): Symmetrical standing-wave mark settling into `3.2 s` intentional stillness with clean bottom-safe wordmark.
