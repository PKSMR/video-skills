# Contributing to `video-skills`

Contributions that improve reliability, cross-agent compatibility, media tooling accuracy, or reusable Remotion primitives are welcome.

---

## Setup & Local Verification

Before submitting a pull request, run the bundled verification suite inside `skills/cinematic-product-filmmaking/`:

```powershell
# 1. Agent Skills metadata, link integrity, portability & Python regression tests
python -m unittest discover -s skills/cinematic-product-filmmaking/tests -p "test_*.py" -v

# 2. Evaluation manifest schema checks
python skills/cinematic-product-filmmaking/evals/check_evals.py

# 3. Optional TypeScript + 3-aspect Remotion smoke checks (requires an initialized Remotion project)
$env:REMOTION_WORKSPACE = "<path-to-remotion-project>"
$env:REMOTION_SMOKE = "1"
python skills/cinematic-product-filmmaking/tests/run_remotion_qa.py
```

---

## Contribution Guidelines

### 1. Fixing Script or Annotation Defects
- Include a failing regression test inside `skills/cinematic-product-filmmaking/tests/` using tiny **synthetically generated** fixtures at test runtime (never commit `.mp4`, `.wav`, `.png`, or large binary fixtures).
- Preserve non-destructive defaults (`--overwrite` required for preexisting destinations, atomic temporary writes, no `shell=True`).

### 2. Proposing Filmmaking Techniques or Visual Archetypes
- Cite concrete production evidence (failure mode, decision criteria, CPU/frame-rate tradeoffs) rather than generic stylistic adjectives.
- Explicitly classify additions inside `references/lessons-learned.md` under **Verified / Tested** vs. **Experimental / Untested** — never mark conceptual ideas as production-tested.

### 3. Submitting Reusable Remotion Components
- Use `FilmTheme` (`designTokens.ts`), `getSafeArea(width, height)` (`landscape`, `portrait`, `square`), and `secToFrames(seconds, fps)`.
- Avoid project-specific colors, fonts, or fixed `1920 × 1080` / `30 fps` assumptions, and follow Remotion ESLint rules (zero CSS `backgroundImage: url()`, JSX `objectFit` props on `<Video>`, unique `useId()` SVG definitions).

### 4. Adding a New Independent Skill
Place new independent skills under `skills/<skill-name>/` with valid Agent Skills `SKILL.md` frontmatter (`name` matching folder name, concise trigger `description`), portable relative references, `tests/`, and zero duplicated copies of existing skills.
