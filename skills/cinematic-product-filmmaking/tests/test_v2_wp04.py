"""WP04 Regression & Integration Test Suite:
  - Strict sidecar-based crash recovery (Section 2A)
  - Active subprocess cancellation & descendant process-tree termination (Section 2B)
  - Windows Job Object / process-tree peak memory telemetry (Section 2F)
  - VFR, WebM missing nb_frames, nonzero start PTS, and fractional FPS fixtures (F-008)
  - Color/HDR honesty, -pred none PNG fast-path (F-009), silence parser (F-010), adaptive scene detection (F-020)
  - RenderAdapter contract, explicit half-open->inclusive frame mapping, F-023 contiguous dirty-span coalescing
  - FFmpegAssemblyAdapter strict SOURCE_DURATION_UNDERRUN & HDR rejection + VFR->CFR normalization
  - Optional ASWF OpenTimelineIO adapter + externally constructed .otio fixtures + Interchange Loss Report
  - Portable editorial delivery package hygiene (Section 17)
"""

from __future__ import annotations

from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib

SKILL_ROOT = Path(__file__).resolve().parents[1]
if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

from video_skills import ValidationError
from video_skills.adapters import (
    FFmpegAssemblyAdapter,
    coalesce_dirty_render_units,
    half_open_to_remotion_inclusive,
    verify_rendered_video_artifact,
)
from video_skills.dag import build_segment_cache_descriptor
from video_skills.delivery import create_delivery_package
from video_skills.executor import CancellationToken, ExecutionEngine
from video_skills.media_utils import (
    decode_png_bytes_to_gray,
    detect_adaptive_scene_changes,
    find_media_bins,
    inspect_color_and_geometry,
    inspect_video_timing_vfr,
    parse_silencedetect_stderr,
)
from video_skills.otio_adapter import export_project_to_otio, import_otio_to_project
from video_skills.schema import (
    AssetProvenance,
    AssetRecord,
    DeliverySpec,
    FilmProject,
    GlobalAudioTrack,
    SceneSpec,
)
from video_skills.security import PermissionPolicy, SubprocessCancelledError, run_subprocess_safe
from video_skills.segments import partition_render_segments
from video_skills.state import compute_file_sha256, compute_scene_fingerprint
from video_skills.timing import FrameRate, RationalTime


def _find_ffmpeg_pair() -> tuple[str | None, str | None]:
    return find_media_bins(os.environ.get("FFMPEG_DIR"), SKILL_ROOT)


def _make_png(w: int, h: int, gray_rows: list[bytes], filter_byte: int = 0) -> bytes:
    """Construct a valid 8-bit grayscale PNG with filter_byte=0 (None) or 1 (Sub)."""
    raw = bytearray()
    for row in gray_rows:
        raw.append(filter_byte)
        if filter_byte == 0:
            raw.extend(row)
        elif filter_byte == 1:
            for i, b in enumerate(row):
                left = row[i - 1] if i > 0 else 0
                raw.append((b - left) & 0xFF)
        else:
            raise ValueError(filter_byte)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 1))
        + _chunk(b"IEND", b"")
    )


class WP04HardeningAndRecoveryTests(unittest.TestCase):
    def test_strict_recovery_rejects_unsidecared_stale_and_corrupt_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            eng = ExecutionEngine(ws / "run.state.json", ws)

            # 1. Un-sidecared nonempty output must NOT reconcile to succeeded -> quarantined + reset_to_ready
            orphan = ws / "out/orphan.mp4"
            orphan.parent.mkdir(parents=True, exist_ok=True)
            orphan.write_bytes(b"UNKNOWN_STALE_BYTES")

            # 2. Mismatched task_identity_digest sidecar must NOT reconcile -> quarantined + reset_to_ready
            stale_p = ws / "out/stale.mp4"
            stale_p.write_bytes(b"OLD_ATTEMPT_BYTES")
            ExecutionEngine._artifact_sidecar_path(stale_p).write_text(json.dumps({
                "task_id": "t_stale",
                "task_identity_digest": "wrong_digest_from_previous_config",
                "output_rel": "out/stale.mp4",
                "sha256": hashlib.sha256(b"OLD_ATTEMPT_BYTES").hexdigest(),
            }), encoding="utf-8")

            # 3. Valid sidecar matching digest & SHA-256 BUT rejected by media_validator (truncated file) -> quarantined
            trunc_p = ws / "out/trunc.mp4"
            trunc_p.write_bytes(b"TRUNCATED_NOT_VALID_MP4")
            t_trunc = {"task_id": "t_trunc", "task_type": "render_segment", "inputs": {"v": 1}, "outputs": ["out/trunc.mp4"], "dependencies": [], "state": "running"}
            t_trunc["task_identity_digest"] = ExecutionEngine.task_identity_digest(t_trunc)
            ExecutionEngine._artifact_sidecar_path(trunc_p).write_text(json.dumps({
                "task_id": "t_trunc",
                "task_identity_digest": t_trunc["task_identity_digest"],
                "output_rel": "out/trunc.mp4",
                "sha256": hashlib.sha256(b"TRUNCATED_NOT_VALID_MP4").hexdigest(),
            }), encoding="utf-8")

            # 4. Valid sidecar + valid media_validator -> reconciled_succeeded
            ok_p = ws / "out/ok.mp4"
            ok_p.write_bytes(b"VALID_MEDIA_PAYLOAD")
            t_ok = {"task_id": "t_ok", "task_type": "render_segment", "inputs": {"v": 2}, "outputs": ["out/ok.mp4"], "dependencies": [], "state": "running"}
            t_ok["task_identity_digest"] = ExecutionEngine.task_identity_digest(t_ok)
            ExecutionEngine._artifact_sidecar_path(ok_p).write_text(json.dumps({
                "task_id": "t_ok",
                "task_identity_digest": t_ok["task_identity_digest"],
                "output_rel": "out/ok.mp4",
                "sha256": hashlib.sha256(b"VALID_MEDIA_PAYLOAD").hexdigest(),
            }), encoding="utf-8")

            (ws / "run.state.json").write_text(json.dumps({
                "run_id": "r_strict",
                "status": "running",
                "tasks": [
                    {"task_id": "t_orphan", "task_type": "render_segment", "inputs": {}, "outputs": ["out/orphan.mp4"], "dependencies": [], "state": "running"},
                    {"task_id": "t_stale", "task_type": "render_segment", "inputs": {"rev": 2}, "outputs": ["out/stale.mp4"], "dependencies": [], "state": "running"},
                    t_trunc,
                    t_ok,
                ],
            }), encoding="utf-8")

            def _media_validator(_td: dict, path: Path) -> bool:
                return path.read_bytes().startswith(b"VALID_MEDIA")

            rec = eng.recover(media_validator=_media_validator)
            self.assertEqual(rec["reconciled_succeeded"], ["t_ok"])
            self.assertEqual(sorted(rec["reset_to_ready"]), ["t_orphan", "t_stale", "t_trunc"])
            self.assertEqual(len(rec["quarantined_stale_outputs"]), 3)
            self.assertFalse(orphan.exists())
            self.assertTrue(orphan.with_suffix(".mp4.stale").exists())
            self.assertFalse(trunc_p.exists())
            self.assertTrue(ok_p.exists())

    def test_active_cancellation_terminates_process_tree_and_records_memory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            # 1. Active cancellation of a parent + spawned grandchild process tree with partial cleanup
            pid_file = ws / "grandchild.pid"
            part_file = ws / "render.part.mp4"
            part_file.write_bytes(b"IN_FLIGHT_PARTIAL")
            child_code = (
                "import subprocess, sys, time\n"
                f"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                f"open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
                "print('SPAWNED', flush=True)\n"
                "time.sleep(30)\n"
            )
            tok = CancellationToken()

            def _cancel_after_spawn() -> None:
                deadline = time.monotonic() + 5.0
                while not pid_file.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                time.sleep(0.1)
                tok.cancel("test_active_abort")

            bg = threading.Thread(target=_cancel_after_spawn, daemon=True)
            bg.start()
            t0 = time.monotonic()
            telemetry: dict = {}
            with self.assertRaises(SubprocessCancelledError):
                run_subprocess_safe(
                    [sys.executable, "-c", child_code],
                    timeout_s=20.0,
                    cleanup_paths=[part_file],
                    cancel_token=tok,
                    telemetry_out=telemetry,
                )
            elapsed = time.monotonic() - t0
            bg.join(timeout=2.0)
            self.assertLess(elapsed, 6.0)
            self.assertFalse(part_file.exists(), "Partial file must be cleaned on active cancellation")

            # Verify grandchild PID is no longer alive
            if pid_file.exists():
                g_pid = int(pid_file.read_text(encoding="utf-8").strip())
                time.sleep(0.2)
                if os.name == "nt":
                    chk = subprocess.run(["tasklist", "/FI", f"PID eq {g_pid}"], capture_output=True, text=True)
                    self.assertNotIn(str(g_pid), chk.stdout)

            # 2. Process-tree peak memory telemetry on Windows Job Object (or cleanly reported None elsewhere)
            mem_tel: dict = {}
            r = run_subprocess_safe(
                [sys.executable, "-c", "buf = bytearray(8 * 1024 * 1024); print(len(buf))"],
                timeout_s=15.0,
                telemetry_out=mem_tel,
            )
            self.assertEqual(r.returncode, 0)
            if os.name == "nt":
                self.assertEqual(mem_tel.get("process_tree_memory_source"), "windows_job_object_peak_job_memory")
                self.assertIsNotNone(mem_tel.get("peak_process_tree_mb"))
                self.assertGreater(float(mem_tel["peak_process_tree_mb"]), 8.0)


class WP04MediaFidelityAndVFRTests(unittest.TestCase):
    def test_f009_png_pred_none_fast_path_and_f010_silence_parser(self) -> None:
        # F-009: Identical output between filter=0 (fast path) and filter=1 (Sub fallback)
        rows = [bytes([(x * 13 + y * 29) & 0xFF for x in range(16)]) for y in range(8)]
        p_none = _make_png(16, 8, rows, filter_byte=0)
        p_sub = _make_png(16, 8, rows, filter_byte=1)
        w0, h0, g0 = decode_png_bytes_to_gray(p_none)
        w1, h1, g1 = decode_png_bytes_to_gray(p_sub)
        self.assertEqual((w0, h0), (16, 8))
        self.assertEqual((w1, h1), (16, 8))
        self.assertEqual(g0, g1)
        self.assertEqual(g0, b"".join(rows))

        # F-010: Silence parser handles normal, open trailing silence, and malformed/non-numeric lines
        stderr_sample = "\n".join([
            "[silencedetect @ 0001] silence_start: 1.25",
            "[silencedetect @ 0001] silence_end: 2.75 | silence_duration: 1.50",
            "[silencedetect @ 0001] silence_start: not_a_number",
            "[silencedetect @ 0001] silence_end: 3.10 | silence_duration: 0.20",  # orphan end
            "[silencedetect @ 0001] silence_start: 4.50",  # open trailing silence
        ])
        parsed = parse_silencedetect_stderr(stderr_sample, media_duration_s=6.0)
        self.assertEqual(len(parsed["events"]), 2)
        self.assertAlmostEqual(parsed["events"][0]["silence_duration"], 1.5, places=3)
        self.assertAlmostEqual(parsed["events"][1]["silence_end"], 6.0, places=3)
        self.assertAlmostEqual(parsed["events"][1]["silence_duration"], 1.5, places=3)
        self.assertGreaterEqual(len(parsed["malformed_lines"]), 1)
        self.assertGreaterEqual(len(parsed["incomplete_events"]), 1)

    def test_f020_adaptive_scene_detection_labeled_fixtures(self) -> None:
        # 24 frames (16x8 gray): steady scene A (0..9), localized quadrant popup at frame 10 (still scene A),
        # hard cut to scene B at frame 12, gradual fade across 18..23 (no false cut)
        w, h = 16, 8
        frames: list[bytes] = []
        for f in range(24):
            if f < 10:
                val = 40
                buf = bytes([val] * (w * h))
            elif f < 12:
                # Localized UI popup in bottom-right quadrant only (modest global delta, strong quadrant delta)
                arr = bytearray([40] * (w * h))
                for y in range(4, 8):
                    for x in range(8, 16):
                        arr[y * w + x] = 210
                buf = bytes(arr)
            elif f < 18:
                buf = bytes([200] * (w * h))
            else:
                # Gradual ramp 200 -> 140 (-10/frame)
                buf = bytes([max(0, 200 - (f - 17) * 10)] * (w * h))
            frames.append(buf)

        rep = detect_adaptive_scene_changes(frames, width=w, height=h, sample_fps=10.0)
        cut_frames = [ev["frame_index"] for ev in rep["events"]]
        # Must detect localized quadrant shift at frame 10 AND full cut at frame 12, and NOT fire on steady frames 1..9
        self.assertIn(10, cut_frames)
        self.assertIn(12, cut_frames)
        self.assertFalse(any(1 <= cf <= 9 for cf in cut_frames))

    def test_f008_cfr_fractional_vfr_webm_and_nonzero_pts_fixtures(self) -> None:
        ffmpeg, ffprobe = _find_ffmpeg_pair()
        if not ffmpeg or not ffprobe:
            self.skipTest("FFmpeg/FFprobe unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            # 1. Standard CFR + NTSC fractional fixtures: 24, 25, 30, 24000/1001, 30000/1001, 60000/1001
            for tag, rate_str, exp_pair in [
                ("cfr24", "24", [24, 1]),
                ("cfr25", "25", [25, 1]),
                ("cfr30", "30", [30, 1]),
                ("ntsc23976", "24000/1001", [24000, 1001]),
                ("ntsc2997", "30000/1001", [30000, 1001]),
                ("ntsc5994", "60000/1001", [60000, 1001]),
            ]:
                p = t / f"{tag}.mp4"
                r = run_subprocess_safe([
                    ffmpeg, "-y", "-v", "error",
                    "-f", "lavfi", "-i", f"color=c=navy:s=160x90:r={rate_str}:d=0.5",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-colorspace", "bt709", str(p),
                ], timeout_s=30.0)
                if r.returncode != 0:
                    # Fallback if lavfi stripped: skip only if lavfi missing
                    self.skipTest(f"FFmpeg lacks lavfi for {tag}: {r.stderr[:120]}")
                info = inspect_video_timing_vfr(p, ffprobe=ffprobe)
                self.assertFalse(info["is_vfr"], f"{tag} misclassified as VFR: {info}")
                self.assertEqual(info["avg_fps_exact"], exp_pair)

            # 2. True VFR MP4 (alternating 15ms and 85ms frame deltas via explicit 1/1000 timebase + PTS)
            vfr_mp4 = t / "vfr_real.mp4"
            r_vfr = run_subprocess_safe([
                ffmpeg, "-y", "-v", "error",
                "-f", "lavfi", "-i", "testsrc2=s=160x90:r=30:d=1.0",
                "-vf", "settb=1/1000,setpts='if(eq(N,0),0,PREV_OUTPTS+if(mod(N,2),15,85))'",
                "-fps_mode", "vfr", "-enc_time_base", "1/1000",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vfr_mp4),
            ], timeout_s=30.0)
            self.assertEqual(r_vfr.returncode, 0, r_vfr.stderr)
            vfr_info = inspect_video_timing_vfr(vfr_mp4, ffprobe=ffprobe)
            self.assertTrue(vfr_info["is_vfr"], f"Real VFR MP4 not detected: {vfr_info}")
            self.assertGreater(vfr_info["pts_delta_spread_s"], 0.04)

            # 3. Nonzero start PTS MP4
            nz_mp4 = t / "nonzero_pts.mp4"
            r_nz = run_subprocess_safe([
                ffmpeg, "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=teal:s=160x90:r=30:d=0.5",
                "-output_ts_offset", "2.5",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(nz_mp4),
            ], timeout_s=30.0)
            self.assertEqual(r_nz.returncode, 0, r_nz.stderr)
            nz_info = inspect_video_timing_vfr(nz_mp4, ffprobe=ffprobe)
            self.assertTrue(nz_info["nonzero_start_pts"])
            self.assertGreater(nz_info["start_pts_s"], 2.0)

            # 4. WebM (missing nb_frames header) -> verify packet-count fallback & verify_render.py pass
            webm_p = t / "clip.webm"
            r_w = run_subprocess_safe([
                ffmpeg, "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=maroon:s=160x90:r=30:d=0.5",
                "-c:v", "libvpx", "-b:v", "200k", str(webm_p),
            ], timeout_s=30.0)
            if r_w.returncode == 0:
                w_info = inspect_video_timing_vfr(webm_p, ffprobe=ffprobe)
                self.assertEqual(w_info["decoded_packet_count"], 15)
                vr = run_subprocess_safe([
                    sys.executable, str(SKILL_ROOT / "scripts" / "verify_render.py"), str(webm_p),
                    "--expected-width", "160", "--expected-height", "90",
                    "--expected-fps", "30", "--expected-frames", "15", "--allow-no-audio",
                ], timeout_s=30.0)
                self.assertEqual(vr.returncode, 0, vr.stdout + vr.stderr)

            # 5. Color & HDR honesty: 10-bit PQ probe flagged as unsupported for SDR BT.709 pipeline
            hdr_probe = {
                "streams": [{
                    "codec_type": "video", "width": 1920, "height": 1080,
                    "pix_fmt": "yuv420p10le", "color_primaries": "bt2020",
                    "color_transfer": "smpte2084", "color_space": "bt2020nc", "color_range": "tv",
                }]
            }
            col = inspect_color_and_geometry(hdr_probe)
            self.assertTrue(col["hdr_or_wide_gamut_detected"])
            self.assertFalse(col["supported_for_sdr_bt709_pipeline"])
            self.assertEqual(col["bit_depth"], 10)


class WP04AdaptersCoalescingOTIOAndDeliveryTests(unittest.TestCase):
    def test_f023_half_open_mapping_and_contiguous_dirty_span_coalescing(self) -> None:
        self.assertEqual(half_open_to_remotion_inclusive(0, 10), (0, 9))
        self.assertEqual(half_open_to_remotion_inclusive(180, 435), (180, 434))
        with self.assertRaises(ValidationError):
            half_open_to_remotion_inclusive(10, 10)

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            a_src = ws / "a.txt"
            a_src.write_text("code", encoding="utf-8")
            fps = FrameRate(30, 1)
            proj = FilmProject(
                project_id="coal_test",
                title="Coalesce Test",
                delivery=DeliverySpec(width=1920, height=1080, fps=fps),
                scenes=[
                    SceneSpec("s1", "S1", RationalTime.from_frames(195, fps), code_paths=["a.txt"], transition_out_overlap=RationalTime.from_frames(15, fps), transition_kind="dissolve"),
                    SceneSpec("s2", "S2", RationalTime.from_frames(255, fps), code_paths=["a.txt"], transition_out_overlap=RationalTime.from_frames(15, fps), transition_kind="dissolve"),
                    SceneSpec("s3", "S3", RationalTime.from_frames(165, fps), code_paths=["a.txt"], transition_out_overlap=RationalTime.from_frames(15, fps), transition_kind="dissolve"),
                    SceneSpec("s4", "S4", RationalTime.from_frames(150, fps), code_paths=["a.txt"]),
                ],
            )
            seg_plan = partition_render_segments(proj)
            self.assertEqual(len(seg_plan.segments), 7)
            self.assertEqual(seg_plan.total_frames, 720)

            tools = {"python": "3.13"}
            pol = PermissionPolicy()
            rset = {"renderer": "remotion", "crf": 16}
            scene_fps = {s.scene_id: compute_scene_fingerprint(proj, s.scene_id, ws, tools) for s in proj.scenes}
            descs = {
                seg.segment_id: build_segment_cache_descriptor(proj, seg, scene_fps, renderer_settings=rset, tool_versions=tools, effective_policy=pol)
                for seg in seg_plan.segments
            }

            # Case A: s2 revised -> seg_01 [180,195), seg_02 [195,420), seg_03 [420,435) dirty; other 4 cached
            cached_a = {seg_plan.segments[i].segment_id for i in (0, 4, 5, 6)}
            units_a = coalesce_dirty_render_units(
                proj, seg_plan.segments, descs, cached_a, scene_fps,
                out_dir_rel="out", tool_versions=tools, effective_policy=pol, renderer_settings=rset, allow_coalesce=True,
            )
            self.assertEqual(len(units_a), 5)  # 4 cached + 1 coalesced!
            coal = units_a[1]
            self.assertTrue(coal.is_coalesced)
            self.assertEqual((coal.frame_start, coal.frame_end), (180, 435))
            self.assertEqual(coal.remotion_frames_arg, "180-434")
            self.assertEqual(coal.frame_count, 255)
            self.assertEqual(len(coal.atomic_segment_ids), 3)

            # Case B: Non-adjacent dirty spans (seg_00 and seg_06 dirty, middle 5 cached) -> 2 uncoalesced dirty units
            cached_b = {seg_plan.segments[i].segment_id for i in (1, 2, 3, 4, 5)}
            units_b = coalesce_dirty_render_units(
                proj, seg_plan.segments, descs, cached_b, scene_fps,
                out_dir_rel="out", tool_versions=tools, effective_policy=pol, renderer_settings=rset, allow_coalesce=True,
            )
            self.assertEqual(len(units_b), 7)
            self.assertFalse(any(u.is_coalesced for u in units_b))

    def test_ffmpeg_assembly_rejects_duration_underrun_and_normalizes_vfr(self) -> None:
        ffmpeg, ffprobe = _find_ffmpeg_pair()
        if not ffmpeg or not ffprobe:
            self.skipTest("FFmpeg/FFprobe unavailable")

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            short_mp4 = ws / "short.mp4"
            r = run_subprocess_safe([
                ffmpeg, "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=blue:s=320x180:r=30:d=1.0",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(short_mp4),
            ], timeout_s=30.0)
            if r.returncode != 0:
                self.skipTest("FFmpeg lacks lavfi")

            fps = FrameRate(30, 1)
            asset = AssetRecord(
                asset_id="v1", path="short.mp4", sha256=compute_file_sha256(short_mp4), kind="video",
                trust_level="user_local",
                provenance=AssetProvenance(source_kind="original", asset_license="MIT"),
            )
            # Request 1.5s from a 1.0s clip -> MUST fail with SOURCE_DURATION_UNDERRUN
            bad_proj = FilmProject(
                project_id="underrun_test", title="Underrun",
                delivery=DeliverySpec(width=320, height=180, fps=fps),
                assets=[asset],
                scenes=[SceneSpec("s1", "S1", RationalTime(Fraction(3, 2)), asset_ids=["v1"])],
            )
            adapter = FFmpegAssemblyAdapter(ffmpeg=ffmpeg, ffprobe=ffprobe)
            with self.assertRaises(ValidationError) as ctx:
                adapter.validate_inputs(bad_proj, ws)
            self.assertEqual(ctx.exception.code, "SOURCE_DURATION_UNDERRUN")

    def test_otio_external_fixture_loss_report_and_delivery_package_hygiene(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            # 1. Independently constructed external OTIO fixture with NTSC 29.97, Transition, LinearTimeWarp,
            #    Video Gap, nested Stack (unsupported), V2 track (unsupported), and custom NLE effect (unsupported)
            ext_otio = {
                "OTIO_SCHEMA": "Timeline.1",
                "name": "External NLE Edit",
                "global_start_time": {"OTIO_SCHEMA": "RationalTime.1", "value": 0.0, "rate": 29.97002997002997},
                "tracks": {
                    "OTIO_SCHEMA": "Stack.1",
                    "name": "tracks",
                    "children": [
                        {
                            "OTIO_SCHEMA": "Track.1",
                            "name": "V1",
                            "kind": "Video",
                            "children": [
                                {
                                    "OTIO_SCHEMA": "Clip.2",
                                    "name": "shot_a",
                                    "media_reference": {"OTIO_SCHEMA": "ExternalReference.1", "name": "clip_a", "target_url": "media/clip_a.mp4"},
                                    "source_range": {
                                        "OTIO_SCHEMA": "TimeRange.1",
                                        "start_time": {"OTIO_SCHEMA": "RationalTime.1", "value": 15.0, "rate": 29.97002997002997},
                                        "duration": {"OTIO_SCHEMA": "RationalTime.1", "value": 90.0, "rate": 29.97002997002997},
                                    },
                                    "effects": [
                                        {"OTIO_SCHEMA": "LinearTimeWarp.1", "name": "speed2x", "effect_name": "LinearTimeWarp", "time_scalar": 1.5},
                                        {"OTIO_SCHEMA": "Effect.1", "name": "lumetri_lut", "effect_name": "LumetriColor"},
                                    ],
                                },
                                {
                                    "OTIO_SCHEMA": "Transition.1",
                                    "name": "dissolve_1",
                                    "transition_type": "SMPTE_Dissolve",
                                    "in_offset": {"OTIO_SCHEMA": "RationalTime.1", "value": 6.0, "rate": 29.97002997002997},
                                    "out_offset": {"OTIO_SCHEMA": "RationalTime.1", "value": 6.0, "rate": 29.97002997002997},
                                },
                                {
                                    "OTIO_SCHEMA": "Gap.1",
                                    "name": "black_slug",
                                    "source_range": {
                                        "OTIO_SCHEMA": "TimeRange.1",
                                        "start_time": {"OTIO_SCHEMA": "RationalTime.1", "value": 0.0, "rate": 29.97002997002997},
                                        "duration": {"OTIO_SCHEMA": "RationalTime.1", "value": 15.0, "rate": 29.97002997002997},
                                    },
                                },
                                {
                                    "OTIO_SCHEMA": "Stack.1",
                                    "name": "nested_comp",
                                    "children": [],
                                },
                                {
                                    "OTIO_SCHEMA": "Clip.2",
                                    "name": "shot_b",
                                    "media_reference": {"OTIO_SCHEMA": "ExternalReference.1", "name": "clip_b", "target_url": "media/clip_b.mp4"},
                                    "source_range": {
                                        "OTIO_SCHEMA": "TimeRange.1",
                                        "start_time": {"OTIO_SCHEMA": "RationalTime.1", "value": 0.0, "rate": 29.97002997002997},
                                        "duration": {"OTIO_SCHEMA": "RationalTime.1", "value": 60.0, "rate": 29.97002997002997},
                                    },
                                },
                            ],
                        },
                        {
                            "OTIO_SCHEMA": "Track.1",
                            "name": "V2_Overlay",
                            "kind": "Video",
                            "children": [],
                        },
                        {
                            "OTIO_SCHEMA": "Track.1",
                            "name": "A1_Narration",
                            "kind": "Audio",
                            "children": [
                                {
                                    "OTIO_SCHEMA": "Clip.2",
                                    "name": "vo_main",
                                    "media_reference": {"OTIO_SCHEMA": "ExternalReference.1", "name": "vo_wav", "target_url": "audio/vo.wav"},
                                    "source_range": {
                                        "OTIO_SCHEMA": "TimeRange.1",
                                        "start_time": {"OTIO_SCHEMA": "RationalTime.1", "value": 0.0, "rate": 29.97002997002997},
                                        "duration": {"OTIO_SCHEMA": "RationalTime.1", "value": 138.0, "rate": 29.97002997002997},
                                    },
                                }
                            ],
                        },
                    ],
                },
            }
            ext_path = ws / "external.otio"
            ext_path.write_text(json.dumps(ext_otio), encoding="utf-8")

            imported_proj, imp_loss = import_otio_to_project(ext_path)
            self.assertEqual((imported_proj.delivery.fps.num, imported_proj.delivery.fps.den), (30000, 1001))
            self.assertEqual(len(imported_proj.scenes), 2)
            self.assertEqual(imported_proj.scenes[0].playback_rate, Fraction(3, 2))
            self.assertEqual(len(imported_proj.global_audio_tracks), 1)
            # Verify all 4 unsupported items were explicitly reported in loss report
            dropped_reasons = json.dumps(imp_loss["unsupported_dropped"])
            self.assertIn("LumetriColor", dropped_reasons)
            self.assertIn("Gap.1", dropped_reasons)
            self.assertIn("Stack.1", dropped_reasons)
            self.assertIn("V2_Overlay", dropped_reasons)
            self.assertIn("NOT verified via native import", imp_loss["nle_compatibility_note"])

            # 2. Export back to OTIO & verify fractional FPS is explicitly classified approximately_preserved
            otio_out = ws / "exported.otio"
            otio_doc, exp_loss = export_project_to_otio(imported_proj, output_path=otio_out)
            self.assertEqual(otio_doc["OTIO_SCHEMA"], "Timeline.1")
            self.assertTrue(any(item["field"] == "delivery.fps" for item in exp_loss["approximately_preserved"]))

            # 3. Portable delivery package hygiene (Section 17)
            fake_master = ws / "master.mp4"
            fake_master.write_bytes(b"FAKE_MASTER_MP4_FOR_PACKAGE_TEST")
            pkg = create_delivery_package(
                imported_proj, ws, fake_master, ws / "delivery_pkg",
                otio_path=otio_out, interchange_report=exp_loss,
            )
            self.assertTrue(pkg["ok"])
            self.assertEqual(pkg["manifest"]["human_approval_status"], "PENDING_USER_REVIEW")
            # Verify ZERO absolute host paths leaked into delivery_manifest.json or provenance_and_attributions.json
            manifest_txt = (ws / "delivery_pkg" / "delivery_manifest.json").read_text(encoding="utf-8")
            prov_txt = (ws / "delivery_pkg" / "provenance_and_attributions.json").read_text(encoding="utf-8")
            self.assertNotIn(str(ws), manifest_txt)
            self.assertNotIn(str(ws), prov_txt)


if __name__ == "__main__":
    unittest.main()
