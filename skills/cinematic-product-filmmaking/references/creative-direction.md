# Concept Generation, Narrative Strategy & Art Direction

## Purpose
Guide agents in inventing original, brief-grounded film concepts, selecting an appropriate narrative structure, and establishing a coherent visual identity—using contextual filmmaking judgment instead of rigid style prohibitions or generic templates.

## Activation Conditions
Load when creating a visual treatment, pitching creative directions, choosing a narrative arc, writing a script/outline, or establishing color, typography, and design tokens for a film.

## Required Inputs
- Brief summary: objective, audience, venue/platform, duration ceiling, aspect ratio, available real assets, brand/accessibility constraints, and factual/licensing boundaries.
- Optional reference findings (`references/reference-intelligence.md`) and project `creative_memory` (`references/workflow-routing.md`).

## Decision Framework

### 1. Concept Generation (When to Explore vs. Commit)
- **Single Focused Concept:** Use when brand direction is locked, time is urgent (Express), or the brief already defines the creative metaphor.
- **2–3 Divergent Concepts:** Use for flagship launches, open-ended briefs, or creative resets. Concepts must differ in **narrative perspective, visual metaphor, emotional tone, and pacing**—never merely swapping accent colors or fonts on the same layout.

Every full concept specification contains **10 fields**:
1. **Central Creative Thesis** (1–2 sentences framing leverage, truth, or tension—not marketing adjectives)
2. **Audience Promise** (what the viewer understands, feels, or trusts by the final frame)
3. **Narrative Perspective** (observer, builder, user, system-level, or abstract visual essay)
4. **Visual Metaphor** (domain-authentic governing visual idea that cannot be transplanted onto any random product)
5. **Emotional Tone** (e.g., restrained documentary gravity, crisp tactile precision, playful momentum)
6. **Design Language** (surface polarity, grid system, typography pairing, photographic/UI/vector blend)
7. **Motion Language** (physical character: spring detents, lyrical glides, hard rhythmic cuts, stepped collage)
8. **Sound Language** (voice register or non-narrated music/foley/silence architecture)
9. **Production Feasibility** (assets on hand, compute/CPU budget, licensing readiness)
10. **Potential Weaknesses** (honest risks—e.g., dense UI legibility, music licensing dependency, duration tightness)

### 2. Adaptive Narrative Strategy (11 Structures — Choose, Don't Force)
| Structure | Best Fit | Core Progression | Narration Required? |
|---|---|---|---|
| **Problem & Solution** | Utility products, B2B tools, hackathons | Concrete operational friction → mechanism → verified outcome | Optional |
| **Demonstration-Led** | Live software walkthroughs, developer tools | Immediate real workflow → focused proof moments → boundary/takeaway | Optional |
| **Discovery & Explanation (ABT)** | Technical explainers, educational, science | **And** (shared baseline) → **But** (contradiction/constraint) → **Therefore** (evidence/insight) | Usually yes (or clear supers) |
| **Character-Led** | Human impact, customer stories, civic tech | Real person/context → obstacle → lived change | Voice / interview |
| **Transformation** | Before/after workflows, design/hardware tools | Raw input state → decisive process → tangible artifact | No (highly visual) |
| **Evidence-Led Scientific** | Research, climate, medical, algorithmic systems | Physical constraint → transparent methodology & honest baselines → verified result + limits | Usually yes |
| **Documentary Observation** | Field stories, craftsmanship, authentic operations | Grounded real-world audio/footage → observed tension → unhurried resolution | Minimal / observational |
| **Emotional Commercial** | Flagship launches, brand positioning | Visceral opening hook → human resonance → signature artifact reveal | Optional |
| **Visual Metaphor** | Conceptual systems, abstract software ideas | Governing physical/mechanical analogy translating invisible logic into sight | Optional |
| **Music-Led Structure** | Motion reels, teasers, brand anthems, art pieces | Musical movements (pulse → tension → silence drop → release → resolve) driving cuts | **No (do not force VO)** |
| **Nonlinear / Experimental** | Festivals, art films, provocative teasers | Associative montage, parallel timelines, or structural inversions | Optional |

### 3. Contextual Art Direction (Zero Universal Style Bans)
Select visual identity from the **product's real medium, audience, and emotional truth**:
- **Do NOT blindly enforce or universally ban aesthetics:** Minimalism, dark interfaces, light editorial palettes, gradients, glass/translucency, serif editorial type, or tactile collage can *each* be right when motivated by the subject—and wrong when pasted unthinkingly as generic "AI video" defaults (such as unmotivated neon purple/cyan glows or uniform PowerPoint fade slides).
- **Respect Authentic Product Polarity:** A daylight/light-mode application should look natural in light or alternating dark→light acts rather than forced into dark-mode styling.
- **Maintain Coherence Across the Film:** Define explicit `FilmTheme` tokens (`assets/remotion-primitives/designTokens.ts`) covering canvas polarity, primary/secondary ink, signal accent (`<= 12–15%` focal area when high-chroma), display/body/mono typefaces, and surface treatment.
- **Dual-Channel Split (Mayer Coherence & Redundancy):** For narrated explainers and launches, let spoken voice carry stakes and causality while visuals and concise supers carry concrete numbers and live UI proof—avoid narrating dense slide text verbatim (exception: instructional walkthroughs intentionally naming clicked UI controls).

### 4. Competitive Technical Hackathon & Engineering Film Standards
When judging emphasizes engineering depth rather than cinema alone:
- **Authentic Functionality First:** Never fabricate UI behavior, scientific metrics, user testimonials, or unimplemented architecture. Build and obey a **Claim-Evidence & Forbidden-Claims Registry** (`references/product-verification.md`).
- **Weave Architecture Into Live Product Flows:** For cloud/systems hackathons, distributing roughly `15–25%` of cumulative screen time across real UI interactions (showing actual request/compute/storage/audit execution and sanitized live deployment proof such as `HTTP 200`, redacted logs, or IaC excerpts) is a strong contextual starting range—adjust upward for infrastructure tracks or downward for pure UX tracks.
- **Show Honest Boundaries & Baselines:** Demonstrating refusal/infeasibility guardrails and fair baselines builds far more credibility than perfection claims.

## Concrete Techniques
- **Weighted Aesthetic Formula:** State a 2–3 part craft blend (e.g., `65% Swiss Watchmaker Optical Reticle + 25% Technical Blueprint + 10% Oscilloscope Telemetry`) so visual choices stay disciplined across every scene.
- **Theme Parameterization in Remotion (`designTokens.ts`):**
  ```tsx
  import { ViewportFrame, LIGHT_EDITORIAL_PRESET } from "./primitives";
  const THEME = { ...LIGHT_EDITORIAL_PRESET, accentPrimary: "#0F766E", accentSecondary: "#0284C7" };
  <ViewportFrame videoSrc="recordings/flow.mp4" label="LIVE FLOW" chrome="minimal" width={1080} height={640} sourceWidth={1920} sourceHeight={1080} theme={THEME} />
  ```
- **Active Visual Events Over Slide Decks:** Turn rhetorical questions, equations, and architectures into live comparisons, shifting constraints, or moving signal flows rather than static bulleted cards.

## Counterexamples
- *Bad:* Pitching three "divergent" concepts that are identical 3-card slide decks in blue, green, and purple.
- *Bad:* Forcing a "Problem → Solution" SaaS narration template onto a 20-second music-led motion design piece.
- *Bad:* Banning subtle gradients or translucent HUD captions even when the brand's actual glassmorphic OS interface requires visual continuity with its real UI.

## Failure Modes
- Generic AI visuals detached from the real product's visual language or data.
- "And, And, And" (AAA) exposition lists lacking conflict or consequence.
- Overcrowding frames with multiple competing charts, badges, and paragraphs.
- Confusing cinema polish with engineering proof in technical hackathons.

## Verification Approach
Check every concept against the 10-field checklist, verify narrative structure matches audience/brief without unnecessary narration, confirm all claims trace to evidence (`references/product-verification.md`), and inspect early draft frames for visual coherence.

## Relevant Examples
- **Software launch (demo-led):** Crisp light-canvas micro-crops + live latency proof + restrained typographic hierarchy.
- **Scientific explainer (ABT):** Physical constraint → transparent methodology & honest comparative multiples → verified limits.
- **Music-led motion *(repo-level example `examples/vertical-slice-vernier/`)*:** Swiss optical reticle visual metaphor, dark→light→dark polarity rhythm, zero voiceover.

## Source References
- Primary references: Richard E. Mayer (*Cognitive Theory of Multimedia Learning*), Bruce Block (*The Visual Story*), Randy Olson (*Houston, We Have a Narrative* — ABT structure), Josef Müller-Brockmann (*Grid Systems*), and Robert Bringhurst (*The Elements of Typographic Style*).
- `references/lessons-learned.md`: Lessons 3, 13, 17, 18, H-01, H-02, H-07.
