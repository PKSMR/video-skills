# Cinematic Product Filmmaking (`v1.3.0`)

An end-to-end, MIT-licensed Agent Skills toolkit for directing, editing, animating, narrating, subtitling, and deterministically exporting Remotion product films, launch videos, hackathon demos, social reels, and technical explainers.

---

## Directory Overview

- `SKILL.md` — Progressive-disclosure workflow orchestrator (`Express`, `Standard`, and `Premium` modes; repo-optional, VO-optional, and footage-optional).
- `references/` — Single-source-of-truth engineering & craft guides:
  - `creative-direction.md` — Dual-Channel Split Principle, contextual visual-density & hackathon proof balance, multi-archetype `FilmTheme` systems, rough animatics & creative overhaul protocol.
  - `motion-techniques.md` — Remotion, SVG, deterministic 3D SVG, offline 3D camera tracks, Fixed Map Plates, `@remotion/gsap`, active architecture pulses, and flash-free sequence patterns.
  - `annotation-tracking.md` — Source-pixel projection math, Playwright HiDPI capture + DOM boxes, recording scrollbar/toast hygiene, dense label collision prevention, and `SourceMagnifier` sync.
  - `audio-and-captions.md` — Narration-first gate, 3-tier pacing hierarchy (script edit -> pause cap -> bounded `librubberband`), multi-movement studio music + vocal-pocket ducking, exact sample-count mastering, and ASR/SRT/VTT pipeline.
  - `cpu-windows-optimization.md` — Remotion 4.x markup rules, CPU/iGPU WebGL guardrails, portable project-local full FFmpeg RGB `gbrp` finishing, batch `@remotion/renderer` QA stills, and Windows/PowerShell workarounds.
  - `product-verification.md` — Claim-Evidence & Forbidden-Claims Registry, synthetic/conceptual disclosure, sanitized live deployment proof, third-party skill/model-weight vetting, and forensic `.mp4` audit.
  - `lessons-learned.md` — Multi-generation production retrospective clearly tagged **Verified / Tested** vs. **Experimental**.
- `scripts/` — Hardened Python CLI utilities (atomic outputs, overwrite protection, structured JSON errors):
  - `inspect_media.py`, `normalize_vo.py` (with optional `--max-internal-pause` & bounded `--tempo`), `align_captions.py` (with `--asr-prompt` & FFmpeg PCM decode), `verify_render.py` (with `--check-flashes`, `--check-pacing`, `--expected-color-space`, and AAC overrun check), `generate_procedural_assets.py`.
- `assets/remotion-primitives/` — Resolution- and FPS-agnostic React/Remotion components (`designTokens.ts` with `LIGHT_EDITORIAL_PRESET`, `ViewportFrame.tsx` with `chrome` modes, `SourceMagnifier.tsx`, `TrackedAnnotation.tsx`, `WordCaptionBar.tsx` with `floating` & `hideAfterFrame`, `StagePipeline.tsx` with `showDataPulse`, `ArchitecturalGrid.tsx`, `PaperGrainOverlay.tsx`, `KineticLine.tsx`, `animationPrimitives.ts`).
- `assets/templates/` — Pre-production & QA templates.
- `examples/` — Minimal runnable multi-aspect (`16:9`, `9:16`, `1:1`) Remotion composition example.
- `tests/` — Reproducible unit, synthetic-media integration, and multi-aspect Remotion smoke render suite.
- `evals/` — Agent Skills trigger accuracy & representative task evaluation harness.

---

## Dependencies & Compatibility

| Dependency | Version / Scope | Notes |
|---|---|---|
| Node.js + Remotion | Remotion `4.x`, React `18/19`, TypeScript `5.x` | Uses `@remotion/media` (`<Video trimBefore playbackRate>`). Check `remotion.dev/license` for commercial thresholds. |
| Python | `3.10+` | Zero third-party deps required for `generate_procedural_assets.py`, `normalize_vo.py`, `align_captions.py`, `verify_render.py`. |
| Pillow *(optional)* | `pip install pillow` | Needed only for `--grid` overlay and `--contact-sheet` in `inspect_media.py`. |
| FFmpeg & FFprobe | Full FFmpeg OR Remotion `@remotion/compositor-*` binaries | Pass `--ffmpeg-dir` or run from a Remotion workspace with `node_modules/@remotion/compositor-*`. |
| Offline ASR *(optional)* | `faster-whisper`, `whisperx`, or `whisper.cpp` | Never auto-installed or auto-downloaded; invoke explicitly with local pre-cached models or provide `asrWords` JSON. |

---

## Validation Commands

```powershell
# 1. Run Python unit + synthetic media + failure-mode + overwrite-protection regression tests
python -m unittest discover -s tests -p "test_*.py" -v

# 2. Run Remotion TypeScript check & optional multi-aspect smoke renders (pass REMOTION_SMOKE=1 inside a Remotion workspace)
$env:REMOTION_WORKSPACE="<path/to/remotion-project>" ; $env:REMOTION_SMOKE="1"
python tests/run_remotion_qa.py
```

---

## Upgrade & Rollback

1. **Before upgrading globally:** Copy the active global folder (`~/.gemini/config/skills/cinematic-product-filmmaking/`) to a timestamped backup outside `~/.gemini/config/skills/`.
2. **Validate in staging first:** Run the full `tests/` suite and `evals/check_evals.py` on an isolated copy.
3. **Install or Rollback:** Atomically swap or restore the prior backed-up version (e.g., `cinematic-product-filmmaking.zip` for v1.0.0) into `~/.gemini/config/skills/cinematic-product-filmmaking/`.
4. **Never auto-modify globally:** Keep post-project refinements in proposal notes until reviewed and approved by the user.

---

## License

Released under the [MIT License](LICENSE).

