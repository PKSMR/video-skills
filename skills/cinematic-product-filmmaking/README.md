# Cinematic Product Filmmaking (`v2.0.0-rc.6`)

An end-to-end, MIT-licensed Agent Skills toolkit for directing, editing, animating, narrating, subtitling, and deterministically exporting Remotion product films, launch videos, hackathon demos, social reels, and technical explainers.

---

## Directory Overview

- `SKILL.md` — Compact adaptive orchestration entry point (runtime-optional—works without Python, FFmpeg, Remotion, or GPU; supports Express, Standard, Premium, and targeted workflows).
- `video_skills/` — Optional Python `3.10+` standard-library runtime (run from inside this folder or with `PYTHONPATH=<skill-dir>`: `python -m video_skills doctor|init|ingest|inspect|validate|plan|status|render|resume|diff|qa|repair|export`) providing exact rational timing (`RationalTime`), canonical `FilmProject` v2 schema, cross-process locked state, trust-aware streaming cache, selective rendering, OTIO subset export, audio/caption helpers, temporal QA, privacy scanning, and bounded repairs.
- `references/` — On-demand modular craft & engineering guides (loaded selectively per task):
  - `workflow-routing.md` — Adaptive routing across 12 request types (including quiet/intimate brand films and multilingual explainers), production-stage omission rules, and project-local `CreativeMemory`.
  - `reference-intelligence.md` — Modality-honest reference analysis, quantitative vs subjective separation, multi-reference conflict resolution, and untrusted-reference security.
  - `creative-direction.md` — 10-field divergent concept generation, 11 narrative structures (incl. ABT, demo-led, documentary, music-led, experimental), contextual art direction, and competitive hackathon balance.
  - `cinematic-energy-direction.md` — Cinematic Energy Direction across 9 interacting dimensions, 9 adaptive energy profiles (quiet/intimate to bold/music-driven), beat-driven shot planning (Audiovisual Beat Sheet), audiovisual production order selection (Music-First / Narration-First / Visual-Action-First / Integrated), and perceptual binding craft.
  - `cinematography-and-editing.md` — Visual intensity (Contrast vs Affinity), shot-scale variety, physical motion vocabulary (anticipation/overshoot/2.5D parallax), Tufte data integrity, BT.709/APCA performing typography, Murch Rule of Six, and stillness-vs-stagnation triage.
  - `audio-creative-direction.md` — Audio creative direction, spotting sheets, Murch *Rule of Two-and-a-Half* & *Dense Clarity*, voice casting & pronunciation prep, music supervision (licensed, SoundFont/MIDI, GPU-gated neural), intentional Foley, post-AAC headroom mastering, and provider/4-way license boundaries.
  - `audio-and-captions.md` — Narration-led, music-led, documentary, and silence-first sound direction, Murch strategic silence & dynamic contrast, vocal-pocket mixing, bounded `librubberband`, exact sample-count mastering, and Netflix/BBC caption sync.
  - `creative-critique-and-revision.md` — 12-dimension evidence-grounded critique (no fabricated scores), mandatory 7-part critique format, and dependency-aware selective revisions.
  - `motion-techniques.md` — Remotion, SVG, deterministic 3D SVG, offline 3D camera tracks, Fixed Map Plates, `@remotion/gsap`, active architecture pulses, and flash-free sequence patterns.
  - `annotation-tracking.md` — Source-pixel projection math, Playwright HiDPI capture + DOM boxes, recording scrollbar/toast hygiene, dense label collision prevention, and `SourceMagnifier` sync.
  - `cpu-windows-optimization.md` — Remotion 4.x markup rules, CPU/iGPU WebGL guardrails, portable project-local full FFmpeg RGB `gbrp` finishing, batch `@remotion/renderer` QA stills, and Windows/PowerShell workarounds.
  - `product-verification.md` — Claim-Evidence & Forbidden-Claims Registry, synthetic/conceptual disclosure, sanitized live deployment proof, 4-way license vetting, and forensic `.mp4` audit.
  - `lessons-learned.md` — Multi-generation production retrospective + structured hackathon knowledge recovery matrix.
- `scripts/` — Hardened Python CLI utilities (atomic outputs, overwrite protection, structured JSON errors):
  - `inspect_media.py`, `normalize_vo.py` (with optional `--max-internal-pause` & bounded `--tempo`), `align_captions.py` (with `--asr-prompt` & FFmpeg PCM decode), `verify_render.py` (with `--check-flashes`, `--check-pacing`, `--check-stereo`, `--expected-color-space`, and AAC overrun check), `generate_procedural_assets.py` (`48 kHz` default).
- `assets/remotion-primitives/` — Resolution- and FPS-agnostic React/Remotion components (`designTokens.ts` with `LIGHT_EDITORIAL_PRESET`, `ViewportFrame.tsx` with `chrome` modes, `SourceMagnifier.tsx`, `TrackedAnnotation.tsx`, `WordCaptionBar.tsx` with `floating` & `hideAfterFrame`, `StagePipeline.tsx` with `showDataPulse`, `ArchitecturalGrid.tsx`, `PaperGrainOverlay.tsx`, `KineticLine.tsx`, `animationPrimitives.ts` with `whipEase`, `anticipationSnap`, and `beatPulse`).
- `assets/templates/` — Genre-agnostic pre-production & QA templates (including `audiovisual-beat-sheet-template.md`, `creative-direction-template.md`, `storyboard-template.md`, and `audio-design-template.md`).
- `examples/` — Minimal runnable multi-aspect (`16:9`, `9:16`, `1:1`) Remotion composition example.
- `tests/` — Reproducible unit, synthetic-media integration, and multi-aspect Remotion smoke render suite.
- `evals/` — Agent Skills trigger accuracy & representative task evaluation harness.

---

## Dependencies & Compatibility

| Dependency | Version / Scope | Notes |
|---|---|---|
| Node.js + Remotion | Remotion `4.x`, React `18/19`, TypeScript `5.x` | Uses `@remotion/media` (`<Video trimBefore playbackRate>`). Source-available dual license (free for individuals, teams `<= 3` people, non-profits; paid Company License for `> 3` people—check `remotion.dev/license`). |
| Python | `3.10+` | Zero third-party deps required for `video_skills/`, `generate_procedural_assets.py`, `normalize_vo.py`, `align_captions.py`, `verify_render.py`. |
| Pillow *(optional)* | `pip install pillow` | Needed only for `--grid` overlay and `--contact-sheet` in `inspect_media.py`. |
| FFmpeg & FFprobe | Full FFmpeg OR Remotion `@remotion/compositor-*` binaries | Pass `--ffmpeg-dir` or run from a Remotion workspace with `node_modules/@remotion/compositor-*`. Check `LGPL` vs `GPL` build terms if redistributing binaries. |
| Optional Local Audio *(never auto-installed)* | `kokoro-onnx` (MIT wrapper / Apache-2.0 weights / transitive `GPL-3.0-or-later` eSpeak NG runtime deps), `FluidSynth` (`LGPL-2.1+`) + open `.sf2` | Discovered read-only via `python -m video_skills doctor --json` (`KOKORO_ONNX_PATH`, `KOKORO_VOICES_PATH`, `FLUIDSYNTH_BIN`, `SOUNDFONT_PATH`). |
| Offline ASR *(optional)* | `faster-whisper` or `whisper-cpp` (`--transcribe-tool`), or WhisperX via pre-computed `asrWords` JSON | Never auto-installed or auto-downloaded; invoke explicitly with local pre-cached models. |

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

1. **Before upgrading globally:** Copy your agent's active `cinematic-product-filmmaking/` folder (e.g., `~/.gemini/config/skills/`, `~/.claude/skills/`, `~/.codex/skills/`, or project `.agents/skills/`) to a timestamped backup **outside** active skill discovery directories.
2. **Validate in staging first:** Run `python -B -m unittest discover -s tests -p "test_*.py" -v` and `python -B evals/check_evals.py` on an isolated copy.
3. **Install or Rollback:** Atomically swap or restore your backed-up prior release (e.g., `v1.3.0`) into the active skill directory.
4. **Never auto-modify globally:** Keep post-project refinements in proposal notes until reviewed and approved by the user.

---

## License

Released under the [MIT License](LICENSE).

