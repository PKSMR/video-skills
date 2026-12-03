# Creative Direction Brief — `<PROJECT_NAME>`

- **Target Aspect & Resolution:** `<WIDTH> × <HEIGHT> @ <FPS> fps` (example: `1920 × 1080 @ 30 fps`, or `1080 × 1920 @ 30 fps`)
- **Production Mode:** `Express | Standard | Premium`
- **Visual Aesthetic Archetype:** `<ARCHETYPE_NAME>` (avoid generic dark-mode neon/AI clichés; choose deliberately — e.g. Editorial Tech / Tactile Craft, High-Contrast Technical Cartography, Warm Documentary Craft, *The Human Interface* optional preset, or Crisp Geometric Motion)
- **Target Duration:** `<DURATION_SECONDS>s` (paced tightly to narration + breathing room; zero filler)

---

## 1. Core Concept & Emotional Arc

- **The Human Problem (Before):** `<WHAT_FRICTION_OR_INEQUALITY_EXISTS_FOR_REAL_USERS?>`
- **The Product Shift (Turn):** `<ONE_CONCRETE_MECHANISM_THAT_CHANGES_THE_WORKFLOW>`
- **The Proof (During):** `<WHAT_THE_VIEWER_DIRECTLY_SEES_HAPPEN_ON_SCREEN>`
- **The Honest Boundary (Trust):** `<WHAT_REMAINS_UNDER_HUMAN_CONTROL_LOCAL_OR_SCOPE_BOUNDED>`

## 2. Visual System Tokens

| Token Role | Value | Usage Rule |
|---|---|---|
| Primary Canvas | `<#HEX>` | Dominant background; maintain >= 4.5:1 text contrast |
| Secondary / Card Surface | `<#HEX>` | Elevated containers, device/UI bezels, callout cards |
| Primary Ink | `<#HEX>` | Headlines, primary UI labels, crisp geometric strokes |
| Secondary / Muted Ink | `<#HEX>` | Subtitles, metadata captions, hairlines |
| Primary Accent | `<#HEX>` | Key focal highlights, active states, kinetic underlines |
| Semantic Highlight / Alert | `<#HEX>` | Corrections, invalidations, state changes, verified checks |
| Grid / Texture | `<GRID_RULE / OPACITY>` | Subtle surface grounding without noisy visual static |

## 3. Typography & Localization

- **Display / Headline Font:** `<FONT_FAMILY>` (weights: `<WEIGHTS>`, tracking: `<TRACKING>`)
- **Body / UI Font:** `<FONT_FAMILY>` (weights: `<WEIGHTS>`)
- **Monospace / Telemetry Font:** `<FONT_FAMILY>` (for logs, commands, badges)
- **Non-Latin / Multilingual Scripts (if applicable):** `<SCRIPT_AND_LOCAL_FONT_PATH>` — bundle local `.ttf`/`.woff2` or verified CSS imports and check ligature/vowel shaping on Windows Chromium before assembly.

## 4. Motion & Composition Rules

- **Signature Motif:** `<RECURRING_VISUAL_METAPHOR>` (for example: editorial pen underline, dependency node chain, tactile physical card flip, isometric blueprint trace)
- **Easing Language:** Crisp snap-settle cubic curves and spring physics tuned to `useCurrentFrame()` and `fps` — never CSS `transition` or `animate-*` classes.
- **CPU Budget (Windows / Laptop Safe):** Zero CSS `blur()`, zero 3D CSS `preserve-3d` transforms, pre-baked grain textures rather than animated per-frame SVG `feTurbulence`, and `<OffthreadVideo>` / `<Video>` playback isolated behind leaf components wrapped with `<Freeze>` where static hold frames appear.
- **What Is Strictly Excluded:** `<ANTI_SLOP_EXCLUSIONS>` (for example: no stock AI brain/glowing circuit clichés, no fake dashboard mockups claiming unbuilt features, no floating illegible badges).
