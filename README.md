# Video Skills

[![Validate Skill Package](https://github.com/PKSMR/video-skills/actions/workflows/validate.yml/badge.svg)](https://github.com/PKSMR/video-skills/actions/workflows/validate.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![skills.sh](https://skills.sh/b/pksmr/video-skills/cinematic-product-filmmaking)](https://skills.sh/pksmr/video-skills/cinematic-product-filmmaking)

Production-hardened [Agent Skills](https://agentskills.io/) for directing, editing, animating, narrating, subtitling, and deterministically exporting product videos in [Remotion](https://www.remotion.dev/).

> **What this is:** An orchestration workflow, optional Python `3.10+` stdlib runtime (`skills/cinematic-product-filmmaking/video_skills/`), and reusable utility kit (`skills/cinematic-product-filmmaking`, **`v2.0.0`** — see [CHANGELOG.md](skills/cinematic-product-filmmaking/CHANGELOG.md)) that guides AI coding agents through professional video creation in React/TypeScript + FFmpeg. It is **not** a standalone generative video model, and it is independently maintained (not affiliated with Vercel, Anthropic, Google, OpenAI, or Remotion).

---

## Install (30-Second Setup)

```bash
# Interactive install via the Skills CLI (project or global scope)
npx skills add PKSMR/video-skills

# Or target the skill explicitly
npx skills add PKSMR/video-skills --skill cinematic-product-filmmaking
```

**Telemetry opt-out:** The third-party `skills` CLI sends anonymous aggregate telemetry by default; set `DISABLE_TELEMETRY=1` or `DO_NOT_TRACK=1` to opt out (see [SECURITY.md](SECURITY.md)).

### Other Install, Update & Remove Commands

```bash
# Install globally for your user profile
npx skills add PKSMR/video-skills --skill cinematic-product-filmmaking -g

# Install to specific agents (example: Claude Code, Cursor, Antigravity)
npx skills add PKSMR/video-skills --skill cinematic-product-filmmaking -a claude-code cursor antigravity

# Install via GitHub CLI (where supported)
gh skill install PKSMR/video-skills

# Update or remove
npx skills update cinematic-product-filmmaking
npx skills remove cinematic-product-filmmaking
```

> **Antigravity global vs. workspace note:** Antigravity reads workspace skills from `.agents/skills/` and global skills from `~/.gemini/config/skills/` (verified in `vercel-labs/skills`), while legacy docs sometimes reference `~/.gemini/antigravity/skills/` or `~/.agents/skills/`. If global lookup differs in your client version, use project-level installation into `.agents/skills/`.

---

## Available Skill

| Skill | Version | Summary | Entry Point |
|---|---|---|---|
| `cinematic-product-filmmaking` | `2.0.0` | Runtime-optional adaptive filmmaking intelligence, Cinematic Energy Direction (9 energy profiles & portable Audiovisual Beat Sheet), 11 narrative structures, audio creative direction & spotting, phrase-aware vocal-pocket ducking & CLI isolated-stem DMR/stereo QA, modality-honest critique, optional `video_skills/` canonical runtime (rational timing, locked state, streaming cache, selective render, OTIO subset), multilingual captions, and flash/pacing QA | [SKILL.md](skills/cinematic-product-filmmaking/SKILL.md) |

---

## Quick Start After Installing

1. **Brand-new folder (no Remotion project yet):**
   - Ask your AI agent: *"Create a 30-second 16:9 product demo video for my app using cinematic-product-filmmaking. I don't have a Remotion project yet."*
   - The skill guides the agent to check Node.js, Python, and FFmpeg first, and scaffold Remotion + official Remotion skills (`npx create-video@latest --skills`) with your approval before generating compositions.
2. **Existing Remotion workspace (`npm install` already complete):**
   - Install Remotion's official technical skills alongside this workflow: `npx remotion skills add`.
   - Ask your agent to inspect raw recordings (`scripts/inspect_media.py`), normalize narration (`scripts/normalize_vo.py`), frame footage cleanly (`ViewportFrame` + `SourceMagnifier`), and validate your export (`scripts/verify_render.py`).

### Example Prompts
- *"Direct and build a 60s hackathon demo in Remotion from these three screen recordings—cut dead spinner waits and add word-highlighted captions."*
- *"Turn our desktop app capture into a muted-first 25s portrait `1080×1920` promo reel with crisp callouts."*
- *"Create an animated SVG concept explainer about our telemetry pipeline without any screen recordings or voiceover."*
- *"Audit our existing Remotion film: callouts drift during camera zooms and music buries the dialogue."*

---

## What It Includes & Production Modes

Inside [`skills/cinematic-product-filmmaking/`](skills/cinematic-product-filmmaking/):
- **Production Modes:** `Express` (urgent hackathons / `15–45s` promos, minimal docs), `Standard` (launch films, pitches, explainers), and `Premium` (`2–3` divergent creative directions, rough animatic + VO lock, multi-pass QA).
- **Adaptable Design System (`designTokens.ts`):** Supports distinct visual identities (*Technical Cartography*, *Light Editorial*, *Minimalist Architectural*, *Field Documentary*, *Mixed-Media Collage*, plus optional *The Human Interface*) across `16:9`, `9:16`, and `1:1` safe areas.
- **Hardened Python Utilities (`scripts/`):** Non-destructive `inspect_media.py` (`ffprobe` PTS motion & `--roi`), `normalize_vo.py` (two-pass `-16 LUFS`, breath-safe `--max-internal-pause`, bounded formant-preserving `--tempo`), `align_captions.py` (ASR + `--asr-prompt` + FFmpeg PCM decode + approximate RMS/phrase fallback + `.srt`/`.vtt`), `generate_procedural_assets.py`, and spec-enforced `verify_render.py` (`--check-flashes`, `--check-pacing`, `--expected-color-space`, loudness/clipping/decode).
- **Remotion Primitives (`assets/remotion-primitives/`):** `ViewportFrame` (`terminal`/`minimal`/`none` chrome), synchronized `SourceMagnifier`, `TrackedAnnotation`, `WordCaptionBar` (`bar`/`floating`, `hideAfterFrame`, `dir="auto"`, `aria-live`), `StagePipeline` (`showDataPulse`, `activeStageIndex`), `ArchitecturalGrid`, `PaperGrainOverlay`, `KineticLine`, `animationPrimitives`.

---

## Agent Compatibility Matrix

Verification status distinguishes **format compliance** from **real installation and end-to-end execution**:

| Agent | Project Path | Global Path *(via `skills` CLI)* | Status |
|---|---|---|---|
| **Google Antigravity** | `.agents/skills/` | `~/.gemini/config/skills/` | **Tested end-to-end** (workflow, tests & Remotion smoke renders executed) |
| **Claude Code** | `.claude/skills/` | `~/.claude/skills/` | Format-compatible; execution untested here |
| **OpenAI Codex** | `.agents/skills/` | `~/.agents/skills/` | Format-compatible; execution untested here |
| **Cursor** | `.agents/skills/` | `~/.cursor/skills/` | Format-compatible; execution untested here |
| **GitHub Copilot** | `.agents/skills/` | `~/.copilot/skills/` | Format-compatible; execution untested here |
| **Gemini CLI** | `.agents/skills/` | `~/.gemini/skills/` | Format-compatible; execution untested here |
| **Windsurf** | `.windsurf/skills/` | `~/.codeium/windsurf/skills/` | Format-compatible; execution untested here |
| **OpenCode** | `.agents/skills/` | `~/.config/opencode/skills/` | Format-compatible; execution untested here |

---

## Requirements & Optional Enhancements

- **Required for Video Export:** Node.js `18+` (Node `22.20+` recommended for `npx skills`), Remotion `4.x` *(source-available dual license: free for individuals, teams `<= 3` people, non-profits, and evaluation; paid Company License for organizations `> 3` people — see `remotion.dev/license`)*, React `18/19`, TypeScript `5.x`.
- **Required for Included Python Utilities:** Python `3.10+` (`stdlib` only for `video_skills/` and core audio/caption/asset/verification scripts) and `ffmpeg` + `ffprobe` on `PATH` or passed via `--ffmpeg-dir` (Remotion's bundled `@remotion/compositor-*` binaries are supported automatically).
- **Optional (Never Auto-Downloaded):**
  - `Pillow` (`pip install pillow`) for coordinate-grid PNG overlays & thumbnail contact sheets.
  - Pre-cached local offline ASR (`faster-whisper` or `whisper-cpp` via `--transcribe-tool`, or pre-computed `asrWords` JSON from WhisperX or other external aligners) for word-level forced alignment.
  - Optional local audio providers (`kokoro-onnx` MIT wrapper + Apache-2.0 weights + transitive `GPL-3.0-or-later` eSpeak NG/phonemizer runtime deps; `FluidSynth` `LGPL-2.1+` + open `.sf2` SoundFonts), discovered read-only via `python -m video_skills doctor --json`.

---

## Troubleshooting

- **"No skills found":** Run `npx skills add PKSMR/video-skills --list` to verify discovery inside `skills/cinematic-product-filmmaking/`.
- **Offline / Missing FFmpeg:** Pass `--ffmpeg-dir <path-to-bin>` or run scripts from inside a Remotion workspace containing `node_modules/@remotion/compositor-*`.
- **Windows still rendering errors (`EINVAL`):** Pass `--muted` on frame-sequence exports or pre-bundle cleanly before running `remotion still`. See [cpu-windows-optimization.md](skills/cinematic-product-filmmaking/references/cpu-windows-optimization.md).

---

### Optional `video_skills` Runtime CLI (Zero Extra Installs)

`video_skills/` uses the Python `3.10+` standard library only (no `pyproject.toml` installation required). Run it from inside the installed skill folder or with `PYTHONPATH`:

```bash
cd skills/cinematic-product-filmmaking
python -m video_skills doctor --json
python -m video_skills qa path/to/output.mp4 --audio-profile dialogue_explainer --check-flashes
```

*(On Windows PowerShell without `cd`: `$env:PYTHONPATH="skills/cinematic-product-filmmaking"; python -m video_skills doctor --json`.)*

### Migrating from `v1.3.0` to `v2.0.0`

- **Fully backward-compatible entry point:** Existing `skills/cinematic-product-filmmaking/SKILL.md`, `scripts/*.py`, and `assets/remotion-primitives/` workflows continue to work without adopting the runtime or creating a `film.project.json`.
- **Opt-in canonical runtime:** Adopt `python -m video_skills` (`init`, `ingest`, `plan`, `render`, `resume`, `diff`, `qa`, `repair`, `export`) only when you need exact rational timing, locked state, streaming SHA-256 segment caching, phrase-aware vocal-pocket ducking (`ducking_profile="phrase_vocal_pocket"`), isolated-stem DMR QA (`qa --voice-stem ... --music-stem ... --check-stereo`), or OTIO subset export.
- **Behavior changes to know:** `verify_render.py` rejects `-inf LUFS` silent audio unless `--allow-silent-audio` is explicit, moves FFmpeg's simulated `loudnorm` preview keys (`output_i`/`output_tp`) into `loudness.loudnorm_simulated_preview` while exposing explicit `measured_integrated_lufs`/`measured_true_peak_dbtp` (plus quiet-audio warnings below `-26 LUFS`), and adds optional `--check-stereo`; `generate_procedural_assets.py` defaults to `48000` Hz (override via `--sample-rate`); `dialogue_explainer` masters to `-1.7 dBTP` / `LRA 14` for post-AAC headroom; subprocess calls enforce finite `--timeout` deadlines unless `--allow-no-timeout` is passed; `qa --audio-profile` runs loudness measurement automatically; and `align_captions.py --transcribe-tool` supports `faster-whisper` and `whisper-cpp` (pass WhisperX output via pre-computed `asrWords` JSON).

---

## Honest Limitations

- **Caption fallback estimation:** Without pre-installed local ASR (`asrWords`), `align_captions.py` uses approximate RMS acoustic energy + syllable weighting (or whole-clause `--phrase-fallback`); inspect word timings visually before final render.
- **Spatial vs. optical tracking:** `ViewportFrame` + `TrackedAnnotation` lock coordinates mathematically under crops, camera pans, and zooms, but do not optical-track elements scrolling mid-shot (slice static holds or keyframe manually).
- **Technical vs. visual QA:** `verify_render.py` verifies stream decoding, codecs, dimensions, FPS, loudness, and black-frame/silence checks (`visual_quality_verified: false`); always inspect stills and playback by eye.
- **Diagnostic flash & pacing heuristics:** `--check-flashes` and `--check-pacing` are practical diagnostic heuristics, not certified WCAG 2.3.1 / photosensitive-epilepsy compliance audits and not definitive measures of creative quality. High-key white-canvas films may legitimately exceed the default `--white-thresh`, and calm documentaries or detailed UI walkthroughs legitimately hold longer static frames.
- **Evaluation scope:** `evals/check_evals.py` validates benchmark JSON schema, version sync, and lexical trigger hygiene, while `tests/` runs deterministic unit, synthetic-media, concurrency, and portability regression tests verified on GitHub Actions across `ubuntu-latest`, `macos-15-intel` (`x86_64`), and `windows-latest` on Python `3.10` and `3.13` (both bare zero-dependency Python and `pillow==11.0.0`); native Apple Silicon (`arm64`) CI was not executed due to hosted runner pool capacity constraints, `Optional Remotion TypeScript Check` is `workflow_dispatch`-gated (verified locally), and live controlled A/B/C LLM behavioral evaluations remain **`DEFERRED_ISOLATION_UNAVAILABLE`** (not executed automatically by CI).
- **Quality & compute realism:** Results depend on supplied footage, typography/copy quality, and available CPU/RAM; rendering `1080p` Remotion compositions on CPU-only laptops takes time (`--concurrency=2` recommended).

---

## Governance, Security & License

- **Security:** See [SECURITY.md](SECURITY.md) for non-destructive guarantees and private vulnerability reporting.
- **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) for regression testing and PR standards.
- **License:** Released under the [MIT License](LICENSE).
