# Creative Direction Brief — `<PROJECT_NAME>`

- **Target Aspect & Resolution:** `<WIDTH> × <HEIGHT> @ <FPS> fps` (example: `1920 × 1080 @ 30 fps`, or `1080 × 1920 @ 30 fps`)
- **Production Mode:** `Express | Standard | Premium`
- **Venue & Proof Balance:** `Commercial Launch | Technical Hackathon (e.g. ~15–25% distributed architecture + live proof, tuned to rubric) | Documentary / Explainer`
- **Visual Aesthetic Archetype:** `<ARCHETYPE_NAME>` (avoid generic dark-mode neon/AI clichés; choose deliberately — e.g. Light Editorial, Technical Cartography, Minimalist Architectural, Field Documentary, Mixed-Media Collage, or optional *The Human Interface*)
- **Target Duration:** `<DURATION_SECONDS>s` (hard ceiling: `<MAX_S>s`, exact frame count `<FRAMES>f`)

---

## 1. Core Concept, Dual-Channel Split & Emotional Arc

- **The Human Problem (Before):** `<WHAT_PHYSICAL_OR_OPERATIONAL_CONSTRAINT_EXISTS?>`
- **The Product Shift (Turn):** `<ONE_CONCRETE_MECHANISM_THAT_CHANGES_OUTCOMES>`
- **The Proof (During):** `<WHAT_THE_VIEWER_DIRECTLY_SEES_HAPPEN_ON_SCREEN>`
- **The Honest Boundary (Trust):** `<WHAT_THE_SYSTEM_REFUSES_OR_SCOPES_HONESTLY>`
- **Dual-Channel Split Rule:** Voice carries stakes, causality, and human context; screen/macro UI/supers carry concrete numbers, architecture flows, and live evidence (never read dense on-screen text verbatim).

## 2. Visual System Tokens

| Token Role | Value | Usage Rule |
|---|---|---|
| Primary Canvas | `<#HEX>` | Dominant background; match real light/dark app polarity; >= 4.5:1 contrast |
| Secondary / Card Surface | `<#HEX>` | Elevated containers, device/UI bezels, callout cards |
| Primary Ink | `<#HEX>` | Headlines, primary UI labels, crisp geometric strokes |
| Secondary / Muted Ink | `<#HEX>` | Subtitles, metadata captions, hairlines |
| Primary Accent | `<#HEX>` | Key focal highlights, active states, kinetic underlines |
| Semantic Highlight / Alert | `<#HEX>` | Corrections, invalidations, infeasibility/refusal states, verified checks |
| Grid / Texture | `<GRID_RULE / OPACITY>` | Subtle surface grounding without noisy visual static |

## 3. Typography & Localization

- **Display / Headline Font:** `<FONT_FAMILY>` (weights: `<WEIGHTS>`, `tabular-nums` for KPIs)
- **Body / UI Font:** `<FONT_FAMILY>` (weights: `<WEIGHTS>`)
- **Monospace / Telemetry Font:** `<FONT_FAMILY>` (for logs, API proofs, coordinates, badges)
- **Non-Latin / Multilingual Scripts (if applicable):** `<SCRIPT_AND_LOCAL_FONT_PATH>` — bundle local `.ttf`/`.woff2` under `public/assets/fonts/`.

## 4. Pacing, Visual Density & Motion Rules

- **Signature Motif:** `<RECURRING_VISUAL_METAPHOR>`
- **Visual Density Target:** Meaningful visual development roughly every `1.5–3.0 s` during energetic pitch/demo sequences (contextual starting range; allow deliberate holds for UI/data comprehension or calm documentaries); use `verify_render.py --check-pacing` as a diagnostic aid (e.g., investigating `< 15–20%` static-hold ratio on fast-paced pitches, not as a universal quality law). Turn rhetorical questions, math, and architecture into active visual events—never empty dark screens or static card grids.
- **CPU / iGPU Budget:** Zero CSS `blur()`, zero unstable per-frame WebGL/MapLibre `jumpTo()` across multi-minute renders; prefer offline 3D pre-renders + camera track JSON, pure-math deterministic 3D SVG, or Fixed Map Plates (`<= 4096 px`).
- **What Is Strictly Excluded:** `<ANTI_SLOP_EXCLUSIONS>` (no stock AI glow clichés, no fake dashboard mockups, no unimplemented architecture logos, no browser scrollbars/download toasts).
