# Creative Direction & Filmmaking Craft Guide

Never open a Remotion project by grabbing generic dark-mode SaaS templates, purple-blue gradients, or centered bullet slides. Every film begins from a **thesis, medium, and visual grammar** tailored to its product and audience.

---

## 1. Visual Concept & Narrative Architecture

### The Three-Part Concept Brief
1. **Human / Domain Thesis (1–2 sentences):** What real-world constraint, delay, or blindness exists before this product, and what concrete shift changes that outcome? Frame technology through *leverage and consequence*, not adjectives.
2. **Aesthetic Formula (Weighted Composition):** Pair 2–3 specific craft influences so the film has unmistakable authorship (e.g., `65% Swiss Technical Cartography + 20% Hardware Oscilloscope Trace + 15% Ink Print Grain`, or `70% Minimalist Architectural Monograph + 30% Live UI Macro`).
3. **Anti-Slop Contract (What Must Never Appear):**
   - Zero purple/cyan "AI glow" gradients, pulsing orbs, neural web clichés, or stock holographic brains.
   - Zero frosted glassmorphism cards stacked arbitrarily over blurred backdrops.
   - Zero uniform PowerPoint fade-in slide cadences (`opacity: 0 -> 1` every 3 seconds).
   - Zero fabricated UI screenshots masquerading as live recorded software behavior.

### Choosing a Narrative Structure
| Structure | Best When | Emotional / Logical Arc | Works Without VO? |
|---|---|---|---|
| **Problem -> Mechanism -> Proof -> Boundary** | Hackathons, developer tools, trust-critical software | Relatable friction -> core mechanism -> verified live behavior -> honest scope/architecture | Yes (with strong supers & UI proof) |
| **Artifact Hero -> Anatomy -> Field Use** | Consumer/hardware/design tools, flagship launches | Striking object/output first -> exploded system layers -> real human environment | Yes (ideal visual poetry) |
| **Case Chronicle (Micro Documentary)** | Civic tech, infrastructure, healthcare, industrial | Grounded real-world constraint -> field measurement -> before/after operational change | Partial (lower-thirds/title cards needed) |
| **Interactive Beat Hook (Social 9:16 / 1:1)** | Feeds, muted autoplay previews (`15–35s`) | Scroll-stopping visual delta in `0–1.5s` -> single sharp transformation -> crisp payoff | **Designed for muted first** |

---

## 2. Film Editing, Composition & Shot Continuity

- **Motivated Cuts Only:** Every transition (`wipe`, `slide`, `cut`) must advance spatial logic, cause-and-effect, or energy contrast. Cut on *action or completion* (e.g., cursor click -> immediate next state; spoken clause landing -> kinetic headline snap) rather than drifting on arbitrary clocks.
- **Foreground / Midground / Background Separation:**
  - *Background:* Architectural hairline grid, calm paper/obsidian field, subtle radial vignette or corner halftone.
  - *Midground:* Framed product viewport (`ViewportFrame`), diagram canvas, or hero SVG device.
  - *Foreground:* Crisp focal kinetic type, restrained corner-bracket highlights, inset zoom loupes, and protected bottom caption bar.
- **Polarity & Visual Contrast:** Alternate light and dark stages across consecutive acts (`light paper -> obsidian stage -> crisp off-white`) rather than leaving all scenes the same value.
- **Camera Language & Scale Restraint:** Favor intentional subtle camera pushes (`1.00 -> 1.08–1.14`) anchored on the active control rather than restless zooming. Two clean camera keyframes beat five disorienting shakes.
- **Safe-Area Framing Across Aspect Ratios:** Always compute layout coordinates from `getSafeArea(width, height)` (`designTokens.ts`):
  - **Landscape (`16:9`):** Wide asymmetric `7:5` or `6:4` splits (viewport left/right, narrative headline opposite).
  - **Portrait (`9:16`):** Vertical top/bottom staging — headline strip top `18%`, `ViewportFrame` center band `52%`, caption + safe padding bottom `22%`.
  - **Square (`1:1`):** Compact hero band top + crisp single-column or `ViewportFrame` focal card.

---

## 3. Visual Styles & Adaptable Design Systems

Treat *style presets* as interchangeable `FilmTheme` configurations (`assets/remotion-primitives/designTokens.ts`), never as a default house style.

| Film Archetype | Canvas / Accent Polarity | Typography System | Texture & Motion Physics |
|---|---|---|---|
| **Technical Cartography / Telemetry** | Deep slate `#0B111A` or drafting off-white `#F8FAFC` + signal cyan/amber (`12%` max area) | Geometric display + tabular `monoFont` telemetry readouts | Crisp `1px` crosshair hairlines, path-drawn signal vectors, tight damped springs |
| **Minimalist Architectural Film** | True stone `#F5F4F0` + deep carbon `#121212` + color drawn strictly from live product media | High-contrast editorial serif or Neo-Grotesque display + light tracking body | Zero drop shadows, generous negative space (`>= 35%`), long ease-out slides (`EDITORIAL_EASE`) |
| **Field / Documentary Explainer** | Warm neutral slate + earth ink `#1C1917` + single alert accent (`#DC2626` or `#D97706`) | Bold condensed title cards + high-legibility humanist sans (`>= 24px` at 1080p) | Photographic stills / live field footage frames, factual lower-thirds, measured cuts |
| **Mixed-Media / Tactile Sketch Collage** | Layered craft paper (`#F2ECE1`) + dark graphite (`#18181B`) | Display sans + handwritten/mono annotation tags | Stepped stop-motion (`steppedFrame(..., 1/15)`), hard `0px`-blur offset borders, light paper grain |
| **Optional Tested Preset: *The Human Interface*** | `#151515` charcoal + `#E8E2D3` warm paper + `#FF6328` burnt orange (`WARM_EDITORIAL_PRESET`) | Condensed bold uppercase display + grotesque sans + clean monospace | `1px` structural grids + `4–6%` grain (`10 fps` jitter) + hard offset shadows |

### Example: Switching Visual Identity via `FilmTheme`
```tsx
import { ViewportFrame, WordCaptionBar, DEFAULT_STUDIO_THEME } from "./primitives";

const TELEMETRY_THEME = {
  ...DEFAULT_STUDIO_THEME,
  canvasBg: "#F8FAFC",
  surfaceBg: "#0F172A",
  surfaceBorder: "#1E293B",
  shadowColor: "#0284C7",
  accentPrimary: "#0284C7",
};

<ViewportFrame videoSrc="recordings/telemetry.mp4" label="LIVE NODE SYNC" width={1080} height={640} sourceWidth={1440} sourceHeight={900} theme={TELEMETRY_THEME} />
```

---

## 4. Visual Metaphors, Rough Animatics & Divergent Pitches

- **Visual Metaphor Over Literal Narration:** If explaining parallel concurrency, show N independent streams resolving to one ledger line instead of pasting 5 paragraphs on screen; if explaining latency or safety rollback, animate the state split & crisp reversal visually.
- **Rough Animatic Before Full Polish (Standard & Premium Modes):** Before authoring intricate SVG illustrations or frame-locked callouts, assemble simple colored title cards + trimmed recordings + normalized voiceover + music bed in Remotion (`0.5×` render). Fix story dead weight and pacing at the *animatic stage* when edits cost minutes instead of hours.
- **Audio-Visual Rhythm:** Align visual punches cleanly `1–3 frames` ahead of peak SFX/transient hits, leave intentional quiet frames (`0.3–0.6s`) after major proof moments so complex UI deltas register, and pair muted-first social variants with tight graphic subtitles.
- **Divergent Pitches (Premium Mode):** Present `2–3` genuinely distinct aesthetic/narrative concepts (different polarity, pacing, and visual metaphor — not palette swaps of the same layout), explicitly stating how the first `3–5 seconds` hook the viewer and how real product truth anchors Act 2.
