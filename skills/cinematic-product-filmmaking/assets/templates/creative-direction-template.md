# Creative Direction Brief — `<PROJECT_NAME>`

- **Target Aspect & Resolution:** `<WIDTH> × <HEIGHT> @ <FPS> fps` (e.g., `1920 × 1080`, `1080 × 1920`, or `1080 × 1080`)
- **Production Mode:** `Express | Standard | Premium | Treatment-Only`
- **Genre & Primary Driver:** `<Product Launch | Software Demo | Technical Hackathon | Documentary | Scientific Explainer | Brand Film | Social Ad | Music-Led / Experimental>` — Driver: `narration_led | music_led | visual_led | live_demo_led | documentary_ambient | muted_first`
- **Narrative Structure:** `<Select from 11 structures in references/creative-direction.md — e.g. ABT, Problem-Insight-Proof, Case Chronicle, Visual Inquiry, Musical Movement Arc>`
- **Energy Profile(s):** `<Select from 9 Energy Profiles in references/cinematic-energy-direction.md — e.g. Profile 1 Quiet & Intimate -> Profile 2 Premium & Confident>`
- **Target Duration:** `<DURATION_SECONDS>s` (hard ceiling if any: `<MAX_S>s`, exact frame count `<FRAMES>f`)

---

## 1. Ten-Field Concept Specification

1. **Core Premise & Emotional Objective:** `<ONE SENTENCE: WHAT THE VIEWER FEELS AND REMEMBERS>`
2. **Primary Audience & Viewing Context:** `<WHO WATCHES, ON WHAT DEVICE, SOUND ON OR MUTED-FIRST>`
3. **Visual Metaphor & Signature Motif:** `<RECURRING GRAPHIC, OPTICAL, OR SPATIAL THREAD>`
4. **Narrative Arc / Beat Progression:** `<HOOK -> DEVELOPMENT -> TURN/CONTRAST BREATH -> PAYOFF -> RESOLVE>`
5. **Dual-Channel / Sensory Split:** `<WHAT PICTURE CARRIES vs WHAT SOUND/VOICE/TYPE CARRIES — NEVER REDUNDANT SLIDE READING>`
6. **Evidence & Truthfulness Scope:** `<WHAT IS REAL OBSERVED PROOF vs SYNTHETIC/ILLUSTRATIVE vs HONEST BOUNDARY>`
7. **Audiovisual Production Order:** `Music-First | Narration-First | Visual-Action-First | Sound-Design-First | Integrated Iterative`
8. **Camera & Motion Character:** `<PHYSICAL WEIGHT, SHOT-SCALE RANGE, MOTIVATED CAMERA vs CLEAN STILLNESS>`
9. **What Is Deliberately Excluded (Anti-Cliché Guard):** `<SPECIFIC TROPES/EFFECTS FORBIDDEN FOR THIS FILM>`
10. **Project-Local Creative Memory Notes:** `<APPROVED DECISIONS, REJECTED CONCEPTS, OVERRIDABLE PREFERENCES>`

---

## 2. Visual System Tokens

| Token Role | Value | Usage Rule |
|---|---|---|
| Primary Canvas | `<#HEX>` | Dominant surface; match authentic product/genre polarity |
| Secondary / Elevated Surface | `<#HEX>` | Cards, bezels, plates, or depth planes |
| Primary Ink | `<#HEX>` | Headlines, primary strokes; verify perceptual contrast (`yuv420p` safe) |
| Secondary / Muted Ink | `<#HEX>` | Metadata, subtle rules, captions |
| Primary Accent | `<#HEX>` | Single hero focal accent |
| Semantic Highlight / Alert | `<#HEX>` | Corrections, verified checks, boundaries (if applicable) |
| Surface Texture / Lighting | `<RULE>` | Motivated material grounding (optional — omit when clean vector serves better) |

---

## 3. Typography, Localization & Accessibility

- **Display / Headline Font:** `<FONT_FAMILY>` (`tabular-nums` for metrics)
- **Body / UI / Caption Font:** `<FONT_FAMILY>`
- **Monospace / Telemetry Font *(if needed)*:** `<FONT_FAMILY>`
- **Multilingual / RTL / Complex-Script Support *(if applicable)*:** `<SCRIPT, LOCAL FONT PATH UNDER public/assets/fonts/, dir="auto" + unicodeBidi="plaintext">`
- **Safe Margins & Readability:** Respect `getSafeArea(width, height)` (`designTokens.ts`), `~0.35–0.45 s/word` reading floor, and screen-space HUD decoupling from tilted/zoomed camera canvases.
