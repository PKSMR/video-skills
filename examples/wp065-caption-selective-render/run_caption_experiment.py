"""WP06.5 P1 Experiment — Actual Burned-In Caption Selective Rendering vs Clean Full Render.

Renders a real 3-scene 640x360 @ 30fps film with TWO 15-frame xfade transitions, continuous 48 kHz
stereo audio, and burned-in SRT captions via `FFmpegAssemblyAdapter`:
  1. Baseline v1 (populates all 5 segment cache entries).
  2. Revision 1: modify ONLY `s2.srt` -> selectively render affected dependencies vs clean full v2 ->
     compare native SSIM/PSNR, decoded 48 kHz stereo PCM equivalence, transition boundaries, and
     unaffected Scenes 1 & 3 cache hits!
  3. Revision 2: modify `project.extensions["global_caption_style"]` -> confirm ALL 5 segments
     invalidate (0 cache hits!).
"""

from __future__ import annotations

import argparse
from fractions import Fraction
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_ROOT = REPO_ROOT / "skills" / "cinematic-product-filmmaking"
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from video_skills.adapters.ffmpeg_assembly import FFmpegAssemblyAdapter
from video_skills.cache import LocalArtifactCache
from video_skills.dag import build_segment_cache_descriptor
from video_skills.media_utils import compare_audio_pcm_equivalence, compare_videos_native_ssim_psnr, find_media_bins
from video_skills.schema import AssetProvenance, AssetRecord, DeliverySpec, FilmProject, GlobalAudioTrack, SceneSpec
from video_skills.security import PermissionPolicy, run_subprocess_safe
from video_skills.segments import partition_render_segments
from video_skills.state import compute_audio_fingerprint, compute_file_sha256, compute_scene_fingerprint
from video_skills.timing import FrameRate, RationalTime


def _make_clip(ffmpeg: str, path: Path, color: str, dur_s: float = 2.5) -> None:
    run_subprocess_safe([
        ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c={color}:s=640x360:r=30:d={dur_s}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        str(path),
    ], timeout_s=30.0)


def _render_project_segments(
    proj: FilmProject, ws: Path, out_dir: Path, cache: LocalArtifactCache,
    adapter: FFmpegAssemblyAdapter, ffmpeg: str, tools: dict[str, str], *, crf: int = 18,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    seg_plan_obj = partition_render_segments(proj)
    pol = PermissionPolicy()
    hits = 0
    misses = 0
    seg_paths: list[Path] = []
    t0 = time.perf_counter()
    adapter_cfg = adapter.fingerprint_dependencies(proj, ws)

    for seg in seg_plan_obj.segments:
        s_fps = {sid: compute_scene_fingerprint(proj, sid, ws, tools) for sid in seg.dependent_scene_ids}
        desc = build_segment_cache_descriptor(
            proj, seg, s_fps,
            renderer_settings={"adapter": "ffmpeg_assembly", "crf": crf},
            tool_versions=tools,
            effective_policy=pol,
            trust_context="user_local",
            extra_code_hashes=adapter_cfg,
        )
        dst = out_dir / f"{seg.segment_id}.mp4"
        lookup = cache.get(desc, required_trust="user_local")
        if lookup.hit and lookup.artifact_path is not None:
            shutil.copy2(lookup.artifact_path, dst)
            hits += 1
        else:
            misses += 1
            adapter._render_single_atomic_span(
                proj, seg.frame_start, seg.frame_end, tuple(seg.dependent_scene_ids), dst,
                workspace_root=ws, policy=pol, cancel_token=None, crf=crf, telemetry={},
            )
            cache.put(desc, dst)
        seg_paths.append(dst)

    # Concat video + mux continuous 48 kHz audio master
    concat_txt = out_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.resolve().as_posix()}'" for p in seg_paths) + "\n", encoding="utf-8")
    audio_p = ws / "assets" / "music.wav"
    master = out_dir / "master.mp4"
    dur_s = float(seg_plan_obj.total_frames) / 30.0
    run_subprocess_safe([
        ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-i", str(audio_p), "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-t", f"{dur_s:.6f}", "-shortest", "-movflags", "+faststart", str(master),
    ], timeout_s=60.0)
    return {
        "master": str(master),
        "segments_total": len(seg_plan_obj.segments),
        "cache_hits": hits,
        "cache_misses": misses,
        "elapsed_s": round(time.perf_counter() - t0, 3),
        "total_frames": seg_plan_obj.total_frames,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ffmpeg-dir", default=os.environ.get("FFMPEG_DIR"))
    ap.add_argument("--out-dir", default=str(REPO_ROOT / "out" / "wp065-caption-experiment"))
    ap.add_argument("--stills-dir", default=None)
    args = ap.parse_args()

    ffmpeg, ffprobe = find_media_bins(args.ffmpeg_dir, REPO_ROOT)
    if not ffmpeg or not ffprobe:
        raise SystemExit("FFmpeg and FFprobe are required.")

    ws = Path(args.out_dir).resolve()
    if ws.exists():
        shutil.rmtree(ws)
    (ws / "assets").mkdir(parents=True, exist_ok=True)
    stills_out = Path(args.stills_dir).resolve() if args.stills_dir else (ws / "stills")
    stills_out.mkdir(parents=True, exist_ok=True)

    _make_clip(ffmpeg, ws / "assets" / "s1.mp4", "#1b2838")
    _make_clip(ffmpeg, ws / "assets" / "s2.mp4", "#2e4a3f")
    _make_clip(ffmpeg, ws / "assets" / "s3.mp4", "#3b2c35")
    run_subprocess_safe([
        ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=5.5",
        "-ac", "2", "-c:a", "pcm_s16le", str(ws / "assets" / "music.wav"),
    ], timeout_s=30.0)

    (ws / "assets" / "s1.srt").write_text("1\n00:00:00,100 --> 00:00:01,900\nScene One Baseline\n", encoding="utf-8")
    (ws / "assets" / "s2.srt").write_text("1\n00:00:00,100 --> 00:00:01,900\nScene Two Baseline\n", encoding="utf-8")
    (ws / "assets" / "s3.srt").write_text("1\n00:00:00,100 --> 00:00:01,900\nScene Three Baseline\n", encoding="utf-8")

    def _build_proj(style: str) -> FilmProject:
        assets = [
            AssetRecord(aid, f"assets/{fn}", compute_file_sha256(ws / "assets" / fn), kind, "user_local", AssetProvenance("original", "CC0-1.0"))
            for aid, fn, kind in [
                ("v1", "s1.mp4", "video"), ("v2", "s2.mp4", "video"), ("v3", "s3.mp4", "video"),
                ("c1", "s1.srt", "caption"), ("c2", "s2.srt", "caption"), ("c3", "s3.srt", "caption"),
                ("aud", "music.wav", "audio"),
            ]
        ]
        scenes = [
            SceneSpec("s1", "One", RationalTime(Fraction(2, 1)), transition_out_overlap=RationalTime(Fraction(1, 2)), transition_kind="dissolve", asset_ids=("v1",), caption_asset_ids=("c1",), scene_config={"burn_srt_asset_id": "c1"}),
            SceneSpec("s2", "Two", RationalTime(Fraction(2, 1)), transition_out_overlap=RationalTime(Fraction(1, 2)), transition_kind="wipeleft", asset_ids=("v2",), caption_asset_ids=("c2",), scene_config={"burn_srt_asset_id": "c2"}),
            SceneSpec("s3", "Three", RationalTime(Fraction(2, 1)), asset_ids=("v3",), caption_asset_ids=("c3",), scene_config={"burn_srt_asset_id": "c3"}),
        ]
        return FilmProject(
            project_id="wp065_cap_exp", title="Caption Selective Render", brief={"goal": "Verify burned-in caption selective render"},
            delivery=DeliverySpec(640, 360, FrameRate(30, 1)),
            assets=assets, scenes=scenes,
            global_audio_tracks=[GlobalAudioTrack("m1", "global_music", "aud", sample_rate=48000)],
            extensions={"global_caption_style": style},
        )

    tools = {"ffmpeg": run_subprocess_safe([ffmpeg, "-version"], timeout_s=10.0).stdout.splitlines()[0]}
    adapter = FFmpegAssemblyAdapter(ffmpeg=ffmpeg, ffprobe=ffprobe)
    sel_cache = LocalArtifactCache(ws / "cache_selective", ws)
    clean_cache = LocalArtifactCache(ws / "cache_clean_full", ws)

    style_v1 = "FontName=Arial,FontSize=24,PrimaryColour=&H00FFFFFF&,Alignment=2,MarginV=30"
    style_v2 = "FontName=Arial,FontSize=28,PrimaryColour=&H0000FFFF&,Alignment=2,MarginV=30"

    # 1. Baseline v1
    p_v1 = _build_proj(style_v1)
    r_v1 = _render_project_segments(p_v1, ws, ws / "out_v1", sel_cache, adapter, ffmpeg, tools)

    # 2. Mutate ONLY Scene 2 caption (`s2.srt`)
    (ws / "assets" / "s2.srt").write_text("1\n00:00:00,100 --> 00:00:01,900\nScene Two REVISED!\n", encoding="utf-8")
    p_v2 = _build_proj(style_v1)
    r_v2_sel = _render_project_segments(p_v2, ws, ws / "out_v2_selective", sel_cache, adapter, ffmpeg, tools)
    r_v2_full = _render_project_segments(p_v2, ws, ws / "out_v2_full_clean", clean_cache, adapter, ffmpeg, tools)

    ssim = compare_videos_native_ssim_psnr(Path(r_v2_sel["master"]), Path(r_v2_full["master"]), ffmpeg=ffmpeg)
    pcm = compare_audio_pcm_equivalence(Path(r_v2_sel["master"]), Path(r_v2_full["master"]), ffmpeg=ffmpeg, sample_rate=48000, channels=2)

    # Extract PNG stills for direct visual check via read_file
    for label, src_p, t_s in [
        ("v1_s2_mid.png", r_v1["master"], "2.5"),
        ("v2_selective_s2_mid.png", r_v2_sel["master"], "2.5"),
        ("v2_full_s2_mid.png", r_v2_full["master"], "2.5"),
        ("v2_t12_mid.png", r_v2_sel["master"], "1.75"),
    ]:
        run_subprocess_safe([ffmpeg, "-y", "-v", "error", "-ss", t_s, "-i", str(src_p), "-frames:v", "1", str(stills_out / label)], timeout_s=20.0)

    # 3. Mutate global caption style -> ALL segments MUST invalidate (0 hits)!
    p_v3 = _build_proj(style_v2)
    r_v3_global = _render_project_segments(p_v3, ws, ws / "out_v3_global_style", sel_cache, adapter, ffmpeg, tools)

    report = {
        "baseline_v1": r_v1,
        "revision_1_s2_caption_selective": r_v2_sel,
        "revision_1_s2_caption_clean_full": r_v2_full,
        "selective_vs_full_ssim_psnr": ssim,
        "selective_vs_full_audio_pcm": pcm,
        "revision_2_global_caption_style": r_v3_global,
        "stills_dir": str(stills_out),
    }
    (ws / "caption_experiment_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
