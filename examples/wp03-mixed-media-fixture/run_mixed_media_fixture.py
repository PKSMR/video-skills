#!/usr/bin/env python3
"""WP03 Section 18 — Second Mixed-Media Integration Fixture (Screen Recording + Trimmed Clip + Narration + Captions + Transition + Revisions).

Exercises the unified `python -m video_skills` runtime (`ffmpeg_assembly` backend) on a realistic
9.000 s (270 frames @ 30/1 fps, 1280x720) mixed-media workflow distinct from VERNIER's procedural motion graphics:
  - Authentic/original synthetic 720p screen-recording UI clips (with moving cursor & state changes)
  - Explicit trimmed source clip (source_trim_before = 2.0 s)
  - Synchronized narration-like audio (normalized via scripts/normalize_vo.py) + alternate audio take
  - Synced captions (.srt generated via scripts/align_captions.py and burned onto Scene 1)
  - 15-frame (0.5 s) cross-scene wipe transition
  - Targeted caption/Scene-1 revision (preserving trimmed Scene 2 interior from cache!)
  - Audio-only revision (preserving 3/3 video segments from cache with remux-only!)
"""

from __future__ import annotations

import argparse
import array
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import wave
import zlib
from typing import Any

THIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = THIS_DIR.parents[1]
SKILL_ROOT = REPO_ROOT / "skills" / "cinematic-product-filmmaking"
SCRIPTS_DIR = SKILL_ROOT / "scripts"
sys.path.insert(0, str(SKILL_ROOT))

from video_skills.media_utils import find_media_bins  # noqa: E402
from video_skills.schema import CoordinateSpace, FilmProject, GlobalAudioTrack, SceneSpec  # noqa: E402
from video_skills.security import atomic_write_bytes, run_subprocess_safe  # noqa: E402
from video_skills.state import ProjectStore  # noqa: E402
from video_skills.timing import FrameRate, RationalTime  # noqa: E402


def _png_frame(w: int, h: int, bg: tuple[int, int, int], box_x: int, box_rgb: tuple[int, int, int]) -> bytes:
    """Fast pure-stdlib uncompressed-filter PNG depicting a minimal UI canvas with moving indicator."""
    bg_row = bytes(bg) * w
    rows: list[bytes] = []
    box_w = 140
    y0, y1 = h // 2 - 45, h // 2 + 45
    x0 = max(20, min(w - box_w - 20, box_x))
    box_bytes = bytes(box_rgb) * box_w
    left_bytes = bytes(bg) * x0
    right_bytes = bytes(bg) * (w - x0 - box_w)
    box_row = left_bytes + box_bytes + right_bytes
    for y in range(h):
        rows.append(b"\x00" + (box_row if y0 <= y < y1 else bg_row))
    raw = b"".join(rows)

    def ck(tag: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + tag + d + struct.pack(">I", zlib.crc32(tag + d) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + ck(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + ck(b"IDAT", zlib.compress(raw, 1))
        + ck(b"IEND", b"")
    )


def _generate_ui_clip(out_mp4: Path, ffmpeg: str, dur_s: float, bg: tuple[int, int, int], accent: tuple[int, int, int]) -> None:
    w, h, fps = 640, 360, 30
    n_frames = int(round(dur_s * fps))
    frames = b"".join(_png_frame(w, h, bg, 40 + int((i / max(1, n_frames - 1)) * 420), accent) for i in range(n_frames))
    proc = subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-v", "error",
            "-f", "image2pipe", "-c:v", "png", "-framerate", str(fps), "-i", "pipe:0",
            "-vf", "scale=1280:720:flags=neighbor",
            "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            str(out_mp4),
        ],
        input=frames,
        capture_output=True,
        timeout=60,
        check=True,
    )
    assert out_mp4.is_file() and proc.returncode == 0


def _generate_speech_like_wav(path: Path, dur_s: float, base_hz: float) -> None:
    sr = 48000
    n = int(round(dur_s * sr))
    arr = array.array("h")
    for i in range(n):
        t = i / sr
        # Realistic speech-like cadence & crest factor across 9.0s (smooth envelopes, zero hard edges)
        env = 0.0 if (t < 0.15 or t > dur_s - 0.25 or (4.65 < t < 4.95)) else (0.72 + 0.28 * math.sin(2 * math.pi * 2.8 * t))
        sig = 0.22 * env * (
            0.55 * math.sin(2 * math.pi * base_hz * t)
            + 0.30 * math.sin(2 * math.pi * (base_hz * 2.0) * t)
            + 0.15 * math.sin(2 * math.pi * (base_hz * 3.0) * t)
        )
        s = max(-32767, min(32767, int(round(sig * 32000))))
        arr.append(s)
    if sys.byteorder != "little":
        arr.byteswap()
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(arr.tobytes())


def _cli(args_list: list[str], *, cwd: Path) -> tuple[int, dict[str, Any]]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SKILL_ROOT)
    r = subprocess.run([sys.executable, "-m", "video_skills", *args_list], cwd=str(cwd), env=env, capture_output=True, text=True, timeout=180)
    data = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {"raw_stdout": r.stdout, "raw_stderr": r.stderr}
    return r.returncode, data


def main() -> int:
    parser = argparse.ArgumentParser(description="WP03 Second Mixed-Media Integration Fixture")
    parser.add_argument("--ffmpeg-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "out" / "wp03-mixed-media-fixture")
    args = parser.parse_args()

    out_dir = args.out_dir.resolve()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    ffmpeg, _ = find_media_bins(args.ffmpeg_dir, REPO_ROOT)
    assert ffmpeg, "FFmpeg required"

    # 1. Prepare original rights-cleared mixed-media sources (UI captures + VO + captions)
    src_dir = out_dir / "sources"
    src_dir.mkdir(parents=True)
    clip1 = src_dir / "ui_dashboard_recording.mp4"
    clip2 = src_dir / "ui_detail_trimmed_source.mp4"
    _generate_ui_clip(clip1, ffmpeg, 6.0, bg=(242, 245, 248), accent=(15, 118, 110))
    _generate_ui_clip(clip2, ffmpeg, 7.0, bg=(18, 24, 34), accent=(217, 155, 38))

    vo_raw_dir = src_dir / "vo_raw"
    vo_norm_dir = src_dir / "vo_norm"
    _generate_speech_like_wav(vo_raw_dir / "vo_take1.wav", 9.0, 210.0)
    _generate_speech_like_wav(vo_raw_dir / "vo_take2.wav", 9.0, 245.0)
    r_nv = run_subprocess_safe(
        [sys.executable, str(SCRIPTS_DIR / "normalize_vo.py"), str(vo_raw_dir), str(vo_norm_dir), "--ffmpeg-dir", str(args.ffmpeg_dir)],
        timeout_s=60,
    )
    assert r_nv.returncode == 0, r_nv.stderr

    # Generate synced SRT captions via scripts/align_captions.py
    def _build_srt(text_s1: str, dst_srt: Path) -> None:
        mf = src_dir / "cap_manifest.json"
        mf.write_text(json.dumps({
            "fps": 30,
            "sources": {"vo": {"path": str(vo_norm_dir / "vo_take1.wav"), "duration_s": 9.0}},
            "clauses": [
                {"source": "vo", "scene_start_frame": 0, "t0": 0.3, "t1": 4.2, "text": text_s1},
            ],
        }), encoding="utf-8")
        r_ac = run_subprocess_safe(
            [sys.executable, str(SCRIPTS_DIR / "align_captions.py"), str(mf), "--ffmpeg-dir", str(args.ffmpeg_dir), "--srt", str(dst_srt)],
            timeout_s=60,
        )
        assert r_ac.returncode == 0 and dst_srt.is_file(), r_ac.stderr

    srt_v1 = src_dir / "captions_s1.srt"
    _build_srt("Live dashboard trace captured at native resolution", srt_v1)

    # 2. Initialize & ingest through `python -m video_skills`
    common = ["--workspace", str(out_dir), "--ffmpeg-dir", str(args.ffmpeg_dir)]
    proj_path = out_dir / "film.project.json"
    render_out = out_dir / "render_out"
    cache_dir = render_out / "cache"

    rc, _ = _cli(["init", "--project", str(proj_path), *common, "--project-id", "wp03_mixed_media", "--title", "Mixed-Media Trimmed & Captioned Fixture", "--width", "1280", "--height", "720", "--fps", "30/1", "--driver", "live_demo_led", "--renderer", "ffmpeg_assembly", "--overwrite"], cwd=out_dir)
    assert rc == 0

    for aid, ap, kind in [
        ("clip_dashboard", clip1, "video"),
        ("clip_detail", clip2, "video"),
        ("vo_v1", vo_norm_dir / "vo_take1.wav", "audio"),
        ("vo_v2", vo_norm_dir / "vo_take2.wav", "audio"),
        ("cap_s1", srt_v1, "caption"),
    ]:
        rc, ing = _cli(["ingest", "--project", str(proj_path), *common, "--asset-id", aid, "--asset", str(ap), "--kind", kind], cwd=out_dir)
        assert rc == 0, ing

    # Define 2 scenes: s01 (5.0s = 150f, wipe 15f) + s02 (4.5s = 135f, trimmed at 2.0s) = 270f = 9.000s exact
    store = ProjectStore(proj_path, out_dir)
    proj = store.load()
    fps = FrameRate(30, 1)
    c720 = CoordinateSpace(1280, 720, 0, "contain")

    def _set_scenes(p: FilmProject) -> None:
        p.global_audio_tracks = [
            GlobalAudioTrack("track_vo", "continuous_narration", "vo_v1", sample_rate=48000, drives_video_scenes=())
        ]
        p.scenes = [
            SceneSpec(
                scene_id="s01_dashboard",
                title="Dashboard UI With Burned Captions",
                duration=RationalTime.from_frames(150, fps),
                transition_out_overlap=RationalTime.from_frames(15, fps),
                transition_kind="wipe",
                asset_ids=("clip_dashboard",),
                caption_asset_ids=("cap_s1",),
                source_coordinates=c720,
                output_coordinates=c720,
                scene_config={"burn_srt_asset_id": "cap_s1"},
            ),
            SceneSpec(
                scene_id="s02_trimmed_detail",
                title="Trimmed Detail Clip (trim_before=2.0s)",
                duration=RationalTime.from_frames(135, fps),
                transition_out_overlap=RationalTime(Fraction(0)),
                transition_kind="cut",
                asset_ids=("clip_detail",),
                source_trim_before=RationalTime(Fraction(2, 1)),
                playback_rate=Fraction(1, 1),
                source_coordinates=c720,
                output_coordinates=c720,
            ),
        ]
    proj = store.update(proj.revision, _set_scenes, summary="Added mixed-media scenes with trim_before=2.0s, wipe overlap, and captions")

    # 3. Validate, plan, render Draft 1, QA
    rc, val = _cli(["validate", "--project", str(proj_path), *common], cwd=out_dir)
    assert rc == 0 and val["total_frames"] == 270, val

    rc, draft_r = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--crf", "18"], cwd=out_dir)
    assert rc == 0 and draft_r["ok"] and draft_r["cache_misses"] == 3, draft_r

    rc, draft_qa = _cli(["qa", str(render_out / "master.mp4"), *common, "--expected-width", "1280", "--expected-height", "720", "--expected-fps", "30", "--expected-frames", "270", "--expected-duration", "9.0", "--expected-color-space", "bt709", "--measure-loudness", "--no-clipping"], cwd=out_dir)
    assert rc == 0 and draft_qa["ok"], draft_qa

    # 4. Targeted Scene 1 Caption Revision -> MUST preserve s02_trimmed_detail interior (1 cache hit, 2 misses)
    snap_v1 = out_dir / "film.project.v1.json"
    shutil.copy2(proj_path, snap_v1)
    srt_v2 = src_dir / "captions_s1_v2.srt"
    _build_srt("Revised Scene 1 caption verifying selective clip reuse", srt_v2)
    rc, _ = _cli(["ingest", "--project", str(proj_path), *common, "--asset-id", "cap_s1", "--asset", str(srt_v2), "--kind", "caption", "--replace"], cwd=out_dir)
    assert rc == 0

    rc, cap_diff = _cli(["diff", "--project", str(proj_path), "--against", str(snap_v1), *common, "--cache-dir", str(cache_dir), "--crf", "18"], cwd=out_dir)
    assert rc == 0 and cap_diff["affected_scenes"] == ["s01_dashboard"] and cap_diff["unaffected_scenes"] == ["s02_trimmed_detail"], cap_diff

    rc, cap_r = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--crf", "18"], cwd=out_dir)
    assert rc == 0 and cap_r["ok"] and cap_r["cache_hits"] == 1 and cap_r["cache_misses"] == 2, cap_r

    # 5. Audio-Only Revision (vo_v1 -> vo_v2) -> MUST preserve 3/3 video segments!
    snap_v2 = out_dir / "film.project.v2.json"
    shutil.copy2(proj_path, snap_v2)
    proj = store.load()
    def _swap_vo(p: FilmProject) -> None:
        p.global_audio_tracks = [
            GlobalAudioTrack("track_vo", "continuous_narration", "vo_v2", sample_rate=48000, drives_video_scenes=())
        ]
    store.update(proj.revision, _swap_vo, summary="Swapped global narration to vo_v2")

    rc, aud_diff = _cli(["diff", "--project", str(proj_path), "--against", str(snap_v2), *common, "--cache-dir", str(cache_dir), "--crf", "18"], cwd=out_dir)
    assert rc == 0 and aud_diff["audio_only_revision"] is True and aud_diff["required_rerenders"] == [], aud_diff

    rc, aud_r = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir), "--crf", "18"], cwd=out_dir)
    assert rc == 0 and aud_r["ok"] and aud_r["cache_hits"] == 3 and aud_r["cache_misses"] == 0, aud_r

    # 6. Export + final QA
    final_mp4 = out_dir / "mixed_media_final_export.mp4"
    rc, exp_d = _cli(["export", "--project", str(proj_path), *common, "--input-video", str(render_out / "master.mp4"), "--output-video", str(final_mp4)], cwd=out_dir)
    assert rc == 0 and exp_d["ok"], exp_d

    report = {
        "fixture": "WP03_MIXED_MEDIA_INTEGRATION",
        "specs": {"resolution": "1280x720", "fps": "30/1", "frames": 270, "duration_s": 9.0, "trimmed_scene_2_offset_s": 2.0, "transition": "15f wipe", "captions": "burned SRT via align_captions.py"},
        "draft_v1": {"cache_hits": draft_r["cache_hits"], "cache_misses": draft_r["cache_misses"], "elapsed_s": draft_r["execution"]["elapsed_s"], "qa_ok": draft_qa["ok"]},
        "caption_revision": {"affected_scenes": cap_diff["affected_scenes"], "unaffected_scenes": cap_diff["unaffected_scenes"], "cache_hits": cap_r["cache_hits"], "cache_misses": cap_r["cache_misses"], "elapsed_s": cap_r["execution"]["elapsed_s"]},
        "audio_only_revision": {"audio_only": aud_diff["audio_only_revision"], "cache_hits": aud_r["cache_hits"], "cache_misses": aud_r["cache_misses"], "elapsed_s": aud_r["execution"]["elapsed_s"]},
        "export": exp_d,
    }
    atomic_write_bytes(out_dir / "mixed_media_report.json", (json.dumps(report, indent=2) + "\n").encode("utf-8"))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
