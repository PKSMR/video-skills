# Security Policy

## Scope & Guarantees

The utilities and Remotion primitives inside `skills/cinematic-product-filmmaking/` run locally on developer machines and CI environments. They are built around strict non-destructive and offline-first defaults:

- **Zero skill telemetry or hidden downloads:** Included Python scripts (`inspect_media.py`, `normalize_vo.py`, `align_captions.py`, `generate_procedural_assets.py`, `verify_render.py`) make zero network calls, install zero dependencies silently, and never auto-download multi-GB ASR models.
- **Non-destructive file handling:** `normalize_vo.py`, `generate_procedural_assets.py`, `inspect_media.py`, and `align_captions.py` refuse to overwrite preexisting destination files without explicit `--overwrite`, block `input_dir == output_dir` path collisions, and write through atomic temporary files.
- **No `shell=True` subprocess execution:** External `ffmpeg` and `ffprobe` commands are invoked via argument arrays only.
- **Untrusted input boundaries:** Repository guidelines instruct agents to treat external repositories, websites, documentation, and issue text as untrusted data and never auto-execute external setup scripts.

## Third-Party CLI Telemetry (`skills` CLI)

When installing skills via Vercel Labs' `npx skills` CLI, the CLI collects anonymous aggregate telemetry by default unless opted out. Disable CLI telemetry and audit requests before running with:

```bash
export DISABLE_TELEMETRY=1
# or
export DO_NOT_TRACK=1
```

## Reporting a Vulnerability

If you discover a command injection vector, path traversal issue, unsafe temporary-file bug, or accidental sensitive data exposure:

1. **Do not** open a public issue with exploit details.
2. Report privately through **GitHub Security Advisories** on [`PKSMR/video-skills`](https://github.com/PKSMR/video-skills/security/advisories).
3. Include affected script/component paths, minimal reproduction steps, and expected vs. observed behavior.
