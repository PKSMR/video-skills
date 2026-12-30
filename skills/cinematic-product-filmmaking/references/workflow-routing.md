# Adaptive Workflow Routing & Creative Production Memory

## Purpose
Map any incoming video or filmmaking request to the smallest effective workflow, stage set, and creative driver—keeping simple requests simple while giving complex productions appropriate creative depth.

## Activation Conditions
Load when the user's request involves choosing a production workflow, scoping an ambiguous brief, selecting creative stages (treatment, storyboard, animatic, full render), or managing project-local creative memory across revisions. Skip for narrow technical commands (e.g., running `normalize_vo.py` on one file).

## Required Inputs
Inspect what is already provided before asking questions:
- Communication objective, intended audience, distribution platform, target duration, and aspect ratio.
- Available assets (footage, screenshots, audio, music, fonts, code repo, data, references) and product maturity.
- Brand/creative constraints, accessibility requirements, factual/licensing boundaries, and available compute/tools.

**Clarification Restraint:** Ask clarifying questions **only** when missing information materially changes the output (e.g., unknown hard duration cap on a competition submission, missing core footage with unclear capture permission, or contradictory brief goals). Otherwise state concise defaults and proceed.

## Decision Framework

### 1. Request-Type Routing Matrix
| User Intent | Primary Driver | Required Stages | Load References |
|---|---|---|---|
| **Technical video processing only** (trim, normalize, align captions, verify MP4) | Tooling | Execute script/command + deterministic verification | Only relevant technical ref (`audio-and-captions.md` or `cpu-windows-optimization.md`) |
| **Targeted scene / audio / caption revision** | Revision | Inspect existing state/cut → 7-part critique → update dirty target only → verify boundaries | `creative-critique-and-revision.md` + affected craft ref |
| **Treatment, script, or storyboard only** | Pre-production | Brief interpretation → concept(s) → narrative/shot plan (no rendering) | `creative-direction.md`, optional `reference-intelligence.md` |
| **Social advertisement (15–35 s, 9:16/1:1)** | Visual / muted-first | Tight hook + single transformation → rapid assembly → caption & safe-area QA | `creative-direction.md`, `cinematography-and-editing.md` |
| **Software walkthrough / live demo** | Live-demo led | Forensic footage scan (`inspect_media.py`) → micro-crop staging → clear pacing & audio | `annotation-tracking.md`, `cinematography-and-editing.md`, `audio-and-captions.md` |
| **Competitive technical hackathon** | Evidence + demo led | Claim-evidence audit → authentic UI + distributed architecture proof → tight deadline QA | `product-verification.md`, `creative-direction.md`, `creative-critique-and-revision.md` |
| **Product launch / commercial film** | Narrative or visual led | Divergent concept check → energy profile & beat sheet → audio spotting → integrated rough cut → critique pass | `creative-direction.md`, `cinematic-energy-direction.md`, `cinematography-and-editing.md`, `audio-creative-direction.md`, `audio-and-captions.md` |
| **Technical explainer / scientific / educational** | Discovery / ABT led | Claim-evidence audit → beat sheet & voice/music spotting → visual proof → clear captions/VO | `product-verification.md`, `creative-direction.md`, `cinematic-energy-direction.md`, `cinematography-and-editing.md`, `audio-creative-direction.md` |
| **Documentary film** | Observation led | Field/source verification → authentic voice/ambient sound → measured editorial rhythm | `creative-direction.md`, `cinematic-energy-direction.md`, `cinematography-and-editing.md`, `audio-creative-direction.md`, `audio-and-captions.md` |
| **Quiet / intimate brand or portrait film** | Visual / ambient led | Concept + restrained Energy Profile 1 beat sheet → measured camera & sparse acoustic score (**do NOT force hype or dense VO**) | `creative-direction.md`, `cinematic-energy-direction.md`, `cinematography-and-editing.md`, `audio-creative-direction.md` |
| **Multilingual / localized explainer** | Narration + caption led | Script localization & pronunciation dictionary → RTL/complex-script font bundling → per-language ASR/caption readability QA | `audio-and-captions.md`, `cinematography-and-editing.md`, `product-verification.md` |
| **Music-led motion piece / experimental film** | Music or visual led | Music-first composition & beat grid (**do NOT force narration**) → kinetic visual choreography → audio-sync QA | `creative-direction.md`, `cinematic-energy-direction.md`, `cinematography-and-editing.md`, `audio-creative-direction.md` |

### 2. When to Use vs. Omit Production Stages
- **Visual Treatment:** Use for original films, launches, or conflicting references; omit for bug-fix revisions or quick utility processing.
- **Multiple Divergent Concepts (2–3):** Use when the brief is open-ended or flagship-stakes; omit when brand/visual direction is already locked or time is urgent.
- **Shot List / Storyboard:** Use when coordinating `>= 3` scenes, mixed media (UI + 3D + field footage), or user sign-off before coding; omit for single-shot trims or minor text edits.
- **Rough Animatic / `8–15 s` Motion Test:** Use for Standard/Premium multi-minute films to validate rhythm before expensive polish; omit for `<= 30 s` Express turnarounds.
- **Narration-First Gate:** Use for narrated Standard/Premium films so voice timing locks before heavy animation; **never** impose on music-led, silent social, or purely visual productions.
- **Sound Pass & Final Master:** Always match to delivery target (narration + music, music + foley, or deliberate silence); preserve prior milestone cuts before major overhauls.

## Concrete Techniques
- **Runtime-Optional Execution:** Every creative workflow works in pure prose/planning mode without Python, FFmpeg, Remotion, or GPUs. Invoke `video_skills` or `scripts/*.py` only when installed and beneficial.
- **Project-Local Creative Production Memory:** When iterating across revisions, store decisions locally in `film.project.json` (`creative_memory`, via `video_skills.schema.CreativeMemory`) or a compact `CREATIVE_NOTES.md` when no runtime JSON is used:
  - Approved visual direction, typography/color tokens, narrative decisions, approved scenes.
  - Project-scoped user preferences (`overridable_by_brief: true` — **never** permanent global overrides).
  - Rejected concepts with concise reasons (prevents proposing discarded ideas again).
  - Feedback history, open creative questions, and revision rationale.
- **Preference Precedence Rule:** An explicit instruction in the current brief or user feedback **always** overrides an earlier project preference or historical default.

## Counterexamples
- *Bad:* Running a 6-template pre-production pipeline + narration-first gate when the user asks to shorten one 8-second scene in an existing music-led film.
- *Bad:* Treating a past preference for dark obsidian aesthetics as permanent when the new brief asks for a bright, tactile daylight educational film.

## Failure Modes
- Over-interrogating the user with 12 boilerplate questions before doing useful work.
- Forcing narration scripts onto music-led or muted-first social briefs.
- Re-proposing a visual direction the user already rejected in an earlier turn.

## Verification Approach
Confirm that selected stages match the user's request scope, time/resource limits, and primary driver; verify `CreativeMemory` preserves approved scenes and rejects `permanent_override: true`.

## Relevant Examples
- Express technical edit: run `scripts/normalize_vo.py` + `scripts/verify_render.py` directly (0 creative docs generated).
- Music-led precision film *(optional repo-level example outside standalone skill installs)*: `examples/vertical-slice-vernier/` at repository root (treatment → storyboard → canonical `FilmProject` → draft → targeted Scene 02 revision, zero narration).

## Source References
- Primary references: Agent Skills Specification (`https://agentskills.io/specification`, progressive disclosure), `video_skills/schema.py` (`CreativeMemory`), and cognitive-load / editorial driver selection (Mayer, Murch).
- `references/lessons-learned.md`: Lessons 12, H-02, H-04, H-09.
