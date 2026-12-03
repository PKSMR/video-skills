# Video Skills

Curated, production-hardened Agent Skills for creating technical product films, hackathon demos, launch videos, social reels, and animated explainers with [Remotion](https://www.remotion.dev/).

This repository currently hosts **`cinematic-product-filmmaking` (`v1.1.0`)**.

---

## Included Skill: `cinematic-product-filmmaking` (`v1.1.0`)

An end-to-end orchestration workflow that pairs creative direction, rough animatics, foreground/midground/background composition, mathematical UI annotation tracking, loudness-normalized audio mixing, multilingual caption synchronization, and specification-verified FFmpeg/Remotion rendering.

See [cinematic-product-filmmaking/SKILL.md](cinematic-product-filmmaking/SKILL.md) and [cinematic-product-filmmaking/README.md](cinematic-product-filmmaking/README.md) for the full skill manual and changelog.

### Key Capabilities
- **Adaptable Art Direction:** Concept brief framing, visual metaphor design, typography & color hierarchy, shot continuity, rough animatics, and multi-archetype `FilmTheme` presets (`Technical Cartography`, `Minimalist Architectural`, `Field Documentary`, `Mixed-Media Collage`, plus optional *The Human Interface* tactile print preset) — preventing generic purple-gradient AI templates.
- **Forensic Footage Inspection (`scripts/inspect_media.py`):** Probes CFR/VFR timing via `ffprobe` packet PTS, rotation metadata, silence islands, localized region-of-interest (`--roi`) or full-frame motion spikes via `image2pipe`, and bounds-validated native coordinate grid extraction.
- **Mathematically Locked UI Overlays (`assets/remotion-primitives/`):** `ViewportFrame`, `TrackedAnnotation`, and synchronized `SourceMagnifier` lock native recording coordinates (`sourceWidth × sourceHeight`) across `objectFit="cover"` crops, zoom/pan camera keyframes, `trimBeforeSeconds`, non-unit `playbackRate`, and `landscape` / `portrait` / `square` safe areas (`designTokens.ts`).
- **Non-Destructive Audio & Captions (`scripts/normalize_vo.py`, `scripts/align_captions.py`):** Two-pass EBU R128 linear LUFS loudness normalization with collision/overwrite guards and silence handling, unified ducking targets (`16–20 LU` below speech under dialogue), optional local offline ASR integration (`faster-whisper`, `whisperx`, `whisper.cpp`), approximate RMS fallback, phrase-level fallback, bidirectional (`dir="auto"`) `WordCaptionBar`, and `.srt` / `.vtt` sidecar export.
- **Specification-Driven Export QA (`scripts/verify_render.py`):** Enforces dimensions, frame rate, frame count, duration tolerance, codecs, `pix_fmt`, sample rate, channels, LUFS range, true-peak ceiling, PCM clipping, black-frame detection, long-silence checks, SHA-256 digest, and strict decode verification.

---

## Production Modes

| Mode | Best For | Workflow Scope |
|---|---|---|
| **Express** | Urgent hackathons, `15–45s` social teasers | Minimal docs; audits footage, reuses `assets/remotion-primitives/`, verifies lint/`tsc`/render specs cleanly |
| **Standard** | Product launches, investor pitches, documentaries | Trust & repo/product audit -> creative direction -> storyboard & capture guide -> rough animatic / `MotionTest` -> measured narration timing -> synced annotations -> mixed & verified master |
| **Premium** | Flagship launch films, multi-revision productions | `2–3` divergent creative pitches, early final narration + animatic lock, custom motion/collage illustration, frame-by-frame annotation audits, multi-pass mix calibration |

Supports projects **with or without** a Git repository, **with or without** voiceover narration (instrumental + sound design + supers), and **with or without** live software recordings.

---

## Installation

### Antigravity (Global User Scope)
Copy the `cinematic-product-filmmaking/` folder into your Antigravity global skills directory:

- **macOS / Linux:** `~/.gemini/config/skills/cinematic-product-filmmaking/`
- **Windows (PowerShell):**
  ```powershell
  Copy-Item -Recurse .\cinematic-product-filmmaking "$env:USERPROFILE\.gemini\config\skills\cinematic-product-filmmaking"
  ```

### Workspace / Cross-Agent Scope
Copy `cinematic-product-filmmaking/` into `<your-video-project>/.agents/skills/cinematic-product-filmmaking/` (or `~/.agents/skills/cinematic-product-filmmaking/` for global agent ecosystems that read `.agents/skills`).

---

## Working With Official Remotion Skills

`cinematic-product-filmmaking` is the creative direction, editing, annotation, audio, and QA orchestration layer above official Remotion skills (`remotion-best-practices`, `remotion-create`, `remotion-markup`, `remotion-captions`, `remotion-render`, `remotion-studio`). Always install/keep Remotion's official skills enabled in the workspace so framework APIs and project scaffolding stay aligned with current Remotion conventions.

---

## Example Activation Prompts

- **Launch Film:** *"Direct and build a 75-second 16:9 launch film for our database migration CLI with a calm technical cartography visual style, narration, synced code terminal callouts, and normalized mix."*
- **Urgent Hackathon Demo:** *"We submit in 5 hours. Audit these three raw screen captures, trim out spinner waits, and produce a clean 60s Remotion demo video with word captions."*
- **Portrait Social Reel:** *"Turn our web app recording into a muted-first 25s 1080×1920 Shorts promo using cropped callouts and kinetic titles."*
- **Documentary Without Repo:** *"Create a 60s documentary-style explainer about our solar microgrid hardware from telemetry diagrams and voiceover."*
- **Existing Project Revision:** *"Our Remotion video has drifting highlight boxes on camera zooms and music drowning out dialogue—fix annotation alignment and audio staging."*

---

## Requirements

- **Node.js & Remotion:** Remotion `4.x`, React `18/19`, TypeScript `5.x` (components import `@remotion/media` and `remotion`).
- **Python:** Python `3.10+` (core utility scripts use Python standard library only).
- **FFmpeg & FFprobe:** System `ffmpeg`/`ffprobe` on `PATH` **or** bundled Remotion compositor binaries passed via `--ffmpeg-dir` (or auto-discovered from `node_modules/@remotion/compositor-*`).
- **Optional:**
  - `Pillow` (`pip install pillow`) for `inspect_media.py --grid` overlays and `--contact-sheet`.
  - Pre-downloaded offline ASR (`faster-whisper`, `whisperx`, or `whisper.cpp`) for word-level forced alignment.

---

## Testing & Validation

```powershell
# 1. Run Python unit tests, synthetic-media failure/overwrite regressions, and eval schema checks
python -m unittest discover -s .\cinematic-product-filmmaking\tests -p "test_*.py" -v
python .\cinematic-product-filmmaking\evals\check_evals.py

# 2. Run TypeScript checks & multi-aspect Remotion smoke renders (inside an existing Remotion project)
$env:REMOTION_WORKSPACE = "<path-to-remotion-project>"
$env:REMOTION_SMOKE = "1"
python .\cinematic-product-filmmaking\tests\run_remotion_qa.py
```

---

## Current Version & Honest Limitations

- **Current Version:** `v1.1.0` (see [cinematic-product-filmmaking/CHANGELOG.md](cinematic-product-filmmaking/CHANGELOG.md))
- **Known Limitations:**
  - **Caption Fallback Timing:** If local word-level ASR (`faster-whisper` / `whisperx` / `whisper.cpp`) is not installed, `align_captions.py` falls back to approximate RMS acoustic speech energy + syllable weighting (or clean `--phrase-fallback` blocks); non-ASR word highlights must still be visually spot-checked.
  - **Spatial Lock vs. Optical Tracking:** `ViewportFrame` + `TrackedAnnotation` lock coordinates mathematically across container crops and camera transforms, but do not perform optical object tracking on scrolling/moving DOM elements inside un-sliced clips.
  - **Technical vs. Visual QA:** `verify_render.py` certifies stream decodability, codecs, frame counts, loudness, and black/silence runs (`visual_quality_verified: false`); human frame review remains mandatory for typography and aesthetic composition.
  - **LLM Trigger Evals:** `evals/trigger_queries.json` (`22` prompts) and `evals/task_evals.json` (`7` scenarios) are validated structurally by `evals/check_evals.py`; automated live multi-turn LLM A/B routing harnesses are not executed here.

---

## License

No open-source license has been selected yet. All rights reserved by the repository owner until an explicit license is chosen.
