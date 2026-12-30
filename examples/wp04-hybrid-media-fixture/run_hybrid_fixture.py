#!/usr/bin/env python3
"""WP04 Section 18 — Realistic Hybrid-Media Integration Fixture.

Generates 100% original, rights-cleared local media combining:
  1. Real VFR UI/screen recording (alternating 15ms/85ms PTS intervals via settb=1/1000)
  2. Fractional 30000/1001 (29.97 fps) trimmed clip (starting at 0.5s)
  3. Original procedural graphic/typography plate + PNG overlay graphic
  4. Overlapping xfade dissolve transition (0.5s)
  5. Continuous stereo audio track (48kHz PCM WAV) + SRT subtitle captions
  6. Targeted visual revision (preserving unaffected scenes from cache)
  7. Audio-only revision (0 video re-renders, pure remux)
  8. Full QA, ASWF OpenTimelineIO export + loss report, and portable editorial delivery package

Honest architecture boundary note:
  FilmProject selects one primary RenderAdapter per project (`remotion` or `ffmpeg_assembly`).
  This fixture exercises `FFmpegAssemblyAdapter` end-to-end with pre-rendered procedural graphics
  and real VFR + fractional footage; mixed live-TSX + raw-media timelines route pre-normalized CFR
  clips into Remotion `<Video>` or pre-rendered plates into `FFmpegAssemblyAdapter`.
"""

from __future__ import annotations

import argparse
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time
from typing import Any
import wave
import zlib

THIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = THIS_DIR.parents[1]
SKILL_ROOT = REPO_ROOT / "skills" / "cinematic-product-filmmaking"
sys.path.insert(0, str(SKILL_ROOT))

from video_skills.media_utils import find_media_bins, inspect_video_timing_vfr  # noqa: E402
from video_skills.schema import CoordinateSpace, FilmProject, GlobalAudioTrack, SceneSpec  # noqa: E402
from video_skills.security import atomic_write_bytes, run_subprocess_safe  # noqa: E402
from video_skills.state import ProjectStore  # noqa: E402
from video_skills.timing import FrameRate, RationalTime  # noqa: E402


def _cli(args_list: list[str], *, cwd: Path) -> tuple[int, dict[str, Any], str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SKILL_ROOT)
    r = subprocess.run(
        [sys.executable, "-m", "video_skills", *args_list],
        cwd=str(cwd), env=env, capture_output=True, text=True, timeout=300,
    )
    data = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {"raw_stdout": r.stdout, "raw_stderr": r.stderr}
    return r.returncode, data, r.stderr


def _write_badge_png(path: Path, w: int = 240, h: int = 54) -> None:
    """Create a crisp RGBA graphic badge PNG using stdlib zlib (zero external deps)."""
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            border = (x < 3 or x >= w - 3 or y < 3 or y >= h - 3)
            dot = ((x - 24) ** 2 + (y - h // 2) ** 2) <= 64
            if border:
                raw.extend((37, 99, 235, 255))
            elif dot:
                raw.extend((16, 185, 129, 255))
            else:
                raw.extend((17, 24, 39, 230))
    def _ck(tag: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + tag + d + struct.pack(">I", zlib.crc32(tag + d) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + _ck(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + _ck(b"IDAT", zlib.compress(bytes(raw), 6)) + _ck(b"IEND", b"")
    path.write_bytes(png)


def _write_stereo_wav(path: Path, dur_s: float, freq_hz: float, sr: int = 48000) -> None:
    n = int(round(dur_s * sr))
    frames = bytearray()
    for i in range(n):
        t = i / sr
        env = min(1.0, t / 0.15) * min(1.0, max(0.0, (dur_s - t) / 0.2))
        s = int(round(0.22 * env * math.sin(2.0 * math.pi * freq_hz * t) * 32767))
        frames.extend(struct.pack("<hh", s, s))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))


def main() -> int:
    parser = argparse.ArgumentParser(description="WP04 Realistic Hybrid-Media Integration Fixture")
    parser.add_argument("--ffmpeg-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "out" / "wp04-hybrid-fixture")
    args = parser.parse_args()

    out_dir = args.out_dir.resolve()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    media_dir = out_dir / "media"
    media_dir.mkdir(parents=True)

    ffmpeg, ffprobe = find_media_bins(args.ffmpeg_dir, REPO_ROOT)
    assert ffmpeg and ffprobe, "FFmpeg/FFprobe required"

    # 1. Generate realistic synthetic hybrid media inputs
    # Clip 1: Real VFR UI capture (1280x720, alternating 15ms/85ms PTS)
    clip1_vfr = media_dir / "ui_capture_vfr.mp4"
    r1 = run_subprocess_safe([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=20:d=4.5",
        "-vf", "settb=1/1000,setpts='if(eq(N,0),0,PREV_OUTPTS+if(mod(N,2),15,85))'",
        "-fps_mode", "vfr", "-enc_time_base", "1/1000",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709", str(clip1_vfr),
    ], timeout_s=60.0)
    assert r1.returncode == 0, r1.stderr
    vfr_check = inspect_video_timing_vfr(clip1_vfr, ffprobe=ffprobe)
    assert vfr_check["is_vfr"], f"Expected real VFR clip: {vfr_check}"

    # Clip 2: Fractional 30000/1001 trimmed product clip (4.5s source, we trim from 0.5s)
    clip2_ntsc = media_dir / "product_ntsc_2997.mp4"
    r2 = run_subprocess_safe([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", "smptebars=s=1280x720:r=30000/1001:d=4.5",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709", str(clip2_ntsc),
    ], timeout_s=60.0)
    assert r2.returncode == 0, r2.stderr

    # Clip 2 revised version (different color/content for targeted revision test)
    clip2_rev = media_dir / "product_ntsc_2997_rev2.mp4"
    r2b = run_subprocess_safe([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", "mandelbrot=s=1280x720:r=30000/1001", "-t", "4.5",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709", str(clip2_rev),
    ], timeout_s=60.0)
    assert r2b.returncode == 0, r2b.stderr

    # Clip 3: Procedural motion graphic / typography plate (3.0s @ 30000/1001) + PNG badge overlay
    clip3_gfx = media_dir / "procedural_plate.mp4"
    r3 = run_subprocess_safe([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", "color=c=#111827:s=1280x720:r=30000/1001:d=3.0",
        "-vf", "drawbox=x=96:y=280:w=1088:h=6:color=#38BDF8@1.0:t=fill,drawbox=x=96:y=320:w=640:h=40:color=#F8FAFC@0.9:t=fill",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709", str(clip3_gfx),
    ], timeout_s=60.0)
    assert r3.returncode == 0, r3.stderr

    badge_png = media_dir / "status_badge.png"
    _write_badge_png(badge_png)

    captions_srt = media_dir / "narration.srt"
    captions_srt.write_text(
        "1\n00:00:00,100 --> 00:00:02,400\nWP04 Hybrid Media: VFR normalized to exact 30000/1001 CFR.\n",
        encoding="utf-8",
    )

    audio_v1 = media_dir / "narration_bed_v1.wav"
    audio_v2 = media_dir / "narration_bed_v2.wav"
    _write_stereo_wav(audio_v1, 8.5, 220.0)
    _write_stereo_wav(audio_v2, 8.5, 330.0)

    # 2. Initialize & ingest via `python -m video_skills` at exact fractional 30000/1001
    common = ["--workspace", str(REPO_ROOT), "--ffmpeg-dir", str(args.ffmpeg_dir)]
    proj_path = out_dir / "film.project.json"
    render_out = out_dir / "render_out"
    cache_dir = render_out / "cache"

    rc, _, _ = _cli([
        "init", "--project", str(proj_path), *common,
        "--project-id", "wp04_hybrid_fixture", "--title", "WP04 Hybrid Media Integration",
        "--width", "1280", "--height", "720", "--fps", "30000/1001", "--renderer", "ffmpeg_assembly", "--overwrite",
    ], cwd=REPO_ROOT)
    assert rc == 0

    for aid, ap, kind in [
        ("v_ui_vfr", clip1_vfr, "video"),
        ("v_prod_ntsc", clip2_ntsc, "video"),
        ("v_prod_ntsc_rev2", clip2_rev, "video"),
        ("v_proc_plate", clip3_gfx, "video"),
        ("img_badge", badge_png, "image"),
        ("cap_srt", captions_srt, "caption"),
        ("aud_v1", audio_v1, "audio"),
        ("aud_v2", audio_v2, "audio"),
    ]:
        rc, ing, _ = _cli([
            "ingest", "--project", str(proj_path), *common,
            "--asset-id", aid, "--asset", str(ap), "--kind", kind, "--source-kind", "original", "--license", "MIT",
        ], cwd=REPO_ROOT)
        assert rc == 0, ing

    # Check if FFmpeg build supports subtitles filter (Full FFmpeg yes, Stripped no)
    f_chk = run_subprocess_safe([ffmpeg, "-hide_banner", "-filters"], timeout_s=10.0)
    has_subtitles = " subtitles " in f_chk.stdout

    store = ProjectStore(proj_path, REPO_ROOT)
    proj = store.load()
    fps = FrameRate(30000, 1001)
    canvas = CoordinateSpace(1280, 720, 0, "contain")
    def _setup(p: FilmProject) -> None:
        p.global_audio_tracks = [GlobalAudioTrack("main_bed", "continuous_narration", "aud_v1", 48000, drives_video_scenes=())]
        p.scenes = [
            # Scene 1: 90 frames (~3.003s) VFR UI clip, 15-frame dissolve out
            SceneSpec(
                "s1_vfr_ui", "VFR UI Recording", RationalTime.from_frames(90, fps),
                transition_out_overlap=RationalTime.from_frames(15, fps), transition_kind="dissolve",
                asset_ids=("v_ui_vfr", "cap_srt") if has_subtitles else ("v_ui_vfr",),
                caption_asset_ids=("cap_srt",),
                source_coordinates=canvas, output_coordinates=canvas,
                scene_config={"burn_srt_asset_id": "cap_srt"} if has_subtitles else {},
            ),
            # Scene 2: 90 frames (~3.003s) trimmed fractional 29.97 clip (trim_before=0.5s), hard cut out
            SceneSpec(
                "s2_ntsc_trim", "Trimmed 29.97 Clip", RationalTime.from_frames(90, fps),
                transition_out_overlap=RationalTime(Fraction(0)), transition_kind="cut",
                asset_ids=("v_prod_ntsc",),
                source_trim_before=RationalTime(Fraction(1, 2)),
                source_coordinates=canvas, output_coordinates=canvas,
            ),
            # Scene 3: 75 frames (~2.5025s) procedural typography plate + graphic badge overlay
            SceneSpec(
                "s3_procedural_overlay", "Procedural Plate + Overlay", RationalTime.from_frames(75, fps),
                transition_out_overlap=RationalTime(Fraction(0)), transition_kind="cut",
                asset_ids=("v_proc_plate", "img_badge"),
                source_coordinates=canvas, output_coordinates=canvas,
                scene_config={"overlay_asset_id": "img_badge", "overlay_x": 96, "overlay_y": 80},
            ),
        ]
    # Total frames = 90 + 90 - 15 + 75 = 240 frames @ 30000/1001 = 8.008s
    proj = store.update(proj.revision, _setup, summary="Configure 3-scene hybrid timeline (240f @ 30000/1001)")

    # 3. Initial Render (Draft 1)
    t0 = time.perf_counter()
    rc_r1, r1_d, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir)], cwd=REPO_ROOT)
    r1_wall = round(time.perf_counter() - t0, 3)
    assert rc_r1 == 0 and r1_d["ok"], r1_d

    # 4. Targeted visual revision on Scene 2 -> Scene 1 interior & Scene 3 MUST be cache hits!
    proj = store.load()
    def _rev_s2(p: FilmProject) -> None:
        p.scenes = [
            SceneSpec(**{**s.__dict__, "asset_ids": ("v_prod_ntsc_rev2",)}) if s.scene_id == "s2_ntsc_trim" else s
            for s in p.scenes
        ]
    proj = store.update(proj.revision, _rev_s2, summary="Revise s2_ntsc_trim to v_prod_ntsc_rev2")
    t1 = time.perf_counter()
    rc_r2, r2_d, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir)], cwd=REPO_ROOT)
    r2_wall = round(time.perf_counter() - t1, 3)
    assert rc_r2 == 0 and r2_d["ok"] and r2_d["cache_hits"] == 2 and r2_d["cache_misses"] == 2, r2_d

    # 5. Audio-only revision -> 100% video cache hits (4/4 segments cached, 0 video renders!)
    proj = store.load()
    proj = store.update(proj.revision, lambda p: setattr(p, "global_audio_tracks", [GlobalAudioTrack("main_bed", "continuous_narration", "aud_v2", 48000, drives_video_scenes=())]), summary="Audio-only revision to aud_v2")
    t2 = time.perf_counter()
    rc_r3, r3_d, _ = _cli(["render", "--project", str(proj_path), *common, "--out-dir", str(render_out), "--cache-dir", str(cache_dir)], cwd=REPO_ROOT)
    r3_wall = round(time.perf_counter() - t2, 3)
    assert rc_r3 == 0 and r3_d["ok"] and r3_d["renderer_invocations"] == 0 and r3_d["cache_hits"] == 4, r3_d

    # 6. Verify final master is CFR 30000/1001, 240 frames, export OTIO + delivery package
    final_vfr_chk = inspect_video_timing_vfr(render_out / "master.mp4", ffprobe=ffprobe)
    assert not final_vfr_chk["is_vfr"], f"Final master should be normalized CFR: {final_vfr_chk}"
    assert final_vfr_chk["decoded_packet_count"] == 240, final_vfr_chk

    rc_e, exp_d, _ = _cli([
        "export", "--project", str(proj_path), *common,
        "--input-video", str(render_out / "master.mp4"),
        "--output-video", str(out_dir / "hybrid_final_master.mp4"),
        "--otio-out", str(out_dir / "hybrid_timeline.otio"),
        "--package-dir", str(out_dir / "delivery_package"),
        "--qa-report", str(render_out / "qa_report.json"),
        "--overwrite",
    ], cwd=REPO_ROOT)
    assert rc_e == 0 and exp_d["ok"], exp_d

    report = {
        "fixture": "WP04_HYBRID_MEDIA_INTEGRATION",
        "fps_canonical": "30000/1001",
        "total_frames": 240,
        "subtitles_burned_in": has_subtitles,
        "source_vfr_detected": {"is_vfr": vfr_check["is_vfr"], "pts_delta_spread_s": vfr_check["pts_delta_spread_s"]},
        "final_output_cfr_verified": {
            "is_vfr": final_vfr_chk["is_vfr"],
            "avg_fps_exact": final_vfr_chk["avg_fps_exact"],
            "decoded_packet_count": final_vfr_chk["decoded_packet_count"],
        },
        "draft_1_render": {"wall_s": r1_wall, "invocations": r1_d["renderer_invocations"], "cache_hits": r1_d["cache_hits"], "peak_process_tree_mb": r1_d["peak_process_tree_mb"]},
        "targeted_visual_revision": {"wall_s": r2_wall, "invocations": r2_d["renderer_invocations"], "cache_hits": r2_d["cache_hits"], "cache_misses": r2_d["cache_misses"]},
        "audio_only_revision": {"wall_s": r3_wall, "invocations": r3_d["renderer_invocations"], "cache_hits": r3_d["cache_hits"]},
        "otio_interchange_loss_summary": {
            "backend": exp_d["otio_interchange"]["backend"],
            "approximately_preserved": exp_d["otio_interchange"]["approximately_preserved"],
            "nle_compatibility_note": exp_d["otio_interchange"]["nle_compatibility_note"],
        },
        "delivery_package_files": list(exp_d["delivery_package"]["manifest"]["files"].keys()),
        "human_approval_status": exp_d["delivery_package"]["manifest"]["human_approval_status"],
        "mixed_renderer_limitation": (
            "FilmProject selects one primary RenderAdapter per project (remotion or ffmpeg_assembly). "
            "Combining live TSX compositions with raw video clips requires either embedding CFR clips in Remotion <Video> "
            "or pre-rendering procedural plates for FFmpegAssemblyAdapter."
        ),
    }
    atomic_write_bytes(out_dir / "wp04_hybrid_report.json", (json.dumps(report, indent=2) + "\n").encode("utf-8"))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
