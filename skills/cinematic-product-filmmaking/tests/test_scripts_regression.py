"""Reproducible unit and synthetic-media integration regression suite for all v1.1 Python tools."""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_ROOT / "scripts"


def find_ffmpeg_dir() -> str | None:
    env_dir = os.environ.get("FFMPEG_DIR") or os.environ.get("REMOTION_WORKSPACE")
    candidates = [Path.cwd()]
    if env_dir:
        p = Path(env_dir)
        if p.is_dir():
            if (p / "ffmpeg.exe").exists() or (p / "ffmpeg").exists():
                return str(p)
            candidates.insert(0, p)
    for ws in candidates:
        for match in ws.glob("node_modules/@remotion/compositor-*"):
            if match.is_dir():
                return str(match)
    return None


FFMPEG_DIR = find_ffmpeg_dir()


def ff_args() -> list[str]:
    return ["--ffmpeg-dir", FFMPEG_DIR] if FFMPEG_DIR else []


def make_wav(path: Path, dur_s: float = 1.5, freq: float = 220.0, amp: float = 0.25, sr: int = 44100, channels: int = 1, sampwidth: int = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(dur_s * sr)
    frames = bytearray()
    for i in range(n):
        t = i / sr
        env = 1.0 if (0.2 <= t <= dur_s - 0.2 or amp == 0.0) else 0.0
        val = amp * env * math.sin(2 * math.pi * freq * t)
        if sampwidth == 2:
            s = int(max(-0.99, min(0.99, val)) * 32767)
            packed = struct.pack("<h", s)
        else:
            s = int(max(-0.99, min(0.99, val)) * 8388607)
            packed = int(s).to_bytes(3, "little", signed=True)
        for _ in range(channels):
            frames.extend(packed)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sampwidth)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))


def make_solid_png_bytes(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    import zlib
    row = b"\x00" + (bytes(rgb) * width)
    raw = row * height
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(raw, level=1)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def make_synthetic_mp4(
    ffmpeg: str,
    path: Path,
    width: int = 320,
    height: int = 180,
    dur_s: float = 1.0,
    fps: int = 30,
    with_audio: bool = True,
    color: tuple[int, int, int] = (30, 80, 200),
    rotate: int | None = None,
    motion_split: bool = False,
    frame_colors: list[tuple[int, int, int]] | None = None,
    bt709: bool = False,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    n_frames = len(frame_colors) if frame_colors is not None else max(1, int(round(dur_s * fps)))
    if frame_colors is not None:
        pipe_stream = b"".join(make_solid_png_bytes(width, height, c) for c in frame_colors)
    else:
        png_a = make_solid_png_bytes(width, height, color)
        png_b = make_solid_png_bytes(width, height, (230, 95, 40)) if motion_split else png_a
        pipe_stream = b"".join(png_a if i < n_frames // 2 else png_b for i in range(n_frames))

    wav_tmp = None
    cmd = [ffmpeg, "-y", "-v", "error"]
    if rotate is not None:
        cmd += ["-display_rotation:v:0", str(rotate)]
    cmd += ["-f", "image2pipe", "-c:v", "png", "-framerate", str(fps), "-i", "pipe:0"]
    if with_audio:
        wav_tmp = path.with_suffix(".tmp.wav")
        make_wav(wav_tmp, dur_s=n_frames / fps)
        cmd += ["-i", str(wav_tmp), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"]
    else:
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    if bt709:
        cmd += ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    cmd.append(str(path))
    subprocess.run(cmd, input=pipe_stream, check=True)
    if wav_tmp:
        wav_tmp.unlink(missing_ok=True)


def make_gapped_wav(path: Path, sr: int = 44100) -> None:
    """Create a 2.4s WAV with two 0.55s tones separated by a 1.1s digital silence gap."""
    path.parent.mkdir(parents=True, exist_ok=True)
    total_n = int(2.4 * sr)
    frames = bytearray()
    for i in range(total_n):
        t = i / sr
        active = (0.10 <= t <= 0.65) or (1.75 <= t <= 2.30)
        val = 0.30 * math.sin(2 * math.pi * 240.0 * t) if active else 0.0
        frames.extend(struct.pack("<h", int(max(-0.99, min(0.99, val)) * 32767)))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))


def ffmpeg_bin() -> str | None:
    if FFMPEG_DIR:
        exe = Path(FFMPEG_DIR) / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        if exe.exists():
            return str(exe)
    return shutil.which("ffmpeg")


class ScriptRegressionTests(unittest.TestCase):
    def test_deterministic_asset_generation_and_overwrite_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            g1 = t / "g1.png"
            s1 = t / "sfx1"
            subprocess.run([sys.executable, str(SCRIPTS / "generate_procedural_assets.py"), "--grain-out", str(g1), "--sfx-dir", str(s1)], check=True)
            # Second run without --overwrite must fail cleanly
            r_dup = subprocess.run([sys.executable, str(SCRIPTS / "generate_procedural_assets.py"), "--grain-out", str(g1), "--sfx-dir", str(s1)], capture_output=True)
            self.assertNotEqual(r_dup.returncode, 0)
            # Identical seed produces byte-for-byte identical output
            g2 = t / "g2.png"
            s2 = t / "sfx2"
            subprocess.run([sys.executable, str(SCRIPTS / "generate_procedural_assets.py"), "--grain-out", str(g2), "--sfx-dir", str(s2)], check=True)
            self.assertEqual(hashlib.sha256(g1.read_bytes()).hexdigest(), hashlib.sha256(g2.read_bytes()).hexdigest())
            self.assertEqual(
                hashlib.sha256((s1 / "ui-confirm.wav").read_bytes()).hexdigest(),
                hashlib.sha256((s2 / "ui-confirm.wav").read_bytes()).hexdigest(),
            )

    def test_inspect_media_bounds_stale_files_and_pts(self) -> None:
        ff = ffmpeg_bin()
        if not ff:
            self.skipTest("FFmpeg unavailable in test environment")
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            clip = t / "one_sec.mp4"
            make_synthetic_mp4(ff, clip, width=640, height=360, dur_s=1.0, fps=30, with_audio=False, rotate=90, motion_split=True)

            # Negative & out-of-range timestamp (99s on 1s video) MUST fail non-zero
            r_bad_99 = subprocess.run(
                [sys.executable, str(SCRIPTS / "inspect_media.py"), str(clip), *ff_args(), "--timestamps", "99.0", "--out-dir", str(t / "f_bad")],
                capture_output=True, text=True,
            )
            self.assertNotEqual(r_bad_99.returncode, 0)

            r_bad_neg = subprocess.run(
                [sys.executable, str(SCRIPTS / "inspect_media.py"), str(clip), *ff_args(), "--timestamps", "-0.5", "--out-dir", str(t / "f_neg")],
                capture_output=True, text=True,
            )
            self.assertNotEqual(r_bad_neg.returncode, 0)

            # Motion scan on 1.0s video must never report events > 1.0s; audio-free --silences skips with warning
            import importlib.util
            has_pillow = importlib.util.find_spec("PIL") is not None
            base_cmd = [
                sys.executable, str(SCRIPTS / "inspect_media.py"), str(clip), *ff_args(),
                "--silences", "--scan-motion", "--timestamps", "0.4", "--out-dir", str(t / "f_ok"),
            ]
            if has_pillow:
                base_cmd.append("--grid")
            r_ok = subprocess.run(base_cmd, capture_output=True, text=True, check=True)
            rep = json.loads(r_ok.stdout)
            self.assertEqual(rep["probe"]["summary"]["display_dimensions"], [360, 640])
            self.assertFalse(rep["probe"]["summary"]["has_audio"])
            self.assertTrue(len(rep["warnings"]) >= 1)
            for ev in rep["motion_scan"]["events"]:
                self.assertLessEqual(ev["time_s"], 1.005)
            if has_pillow:
                frames = rep.get("extracted_frames") or []
                self.assertTrue(len(frames) >= 1)
                f0 = frames[0]["path"] if isinstance(frames[0], dict) else frames[0]
                self.assertTrue(Path(f0).exists())
            else:
                # Without optional Pillow installed, --grid must fail cleanly with dependency guidance
                r_no_pil = subprocess.run(
                    [sys.executable, str(SCRIPTS / "inspect_media.py"), str(clip), *ff_args(), "--timestamps", "0.4", "--out-dir", str(t / "f_nopil"), "--grid"],
                    capture_output=True, text=True,
                )
                self.assertNotEqual(r_no_pil.returncode, 0)
                self.assertIn("pillow", (r_no_pil.stdout + r_no_pil.stderr).lower())
            # Re-running same output path without --overwrite must refuse stale file reuse
            r_stale = subprocess.run(
                [sys.executable, str(SCRIPTS / "inspect_media.py"), str(clip), *ff_args(), "--timestamps", "0.4", "--out-dir", str(t / "f_ok")],
                capture_output=True, text=True,
            )
            self.assertNotEqual(r_stale.returncode, 0)

            # Corrupted input rejects cleanly
            bad_mp4 = t / "corrupt.mp4"
            bad_mp4.write_bytes(b"not a real mp4")
            r_corrupt = subprocess.run([sys.executable, str(SCRIPTS / "inspect_media.py"), str(bad_mp4), *ff_args()], capture_output=True)
            self.assertNotEqual(r_corrupt.returncode, 0)

    def test_normalize_vo_safety_silence_24bit_and_overwrite(self) -> None:
        if not ffmpeg_bin():
            self.skipTest("FFmpeg unavailable in test environment")
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            in_dir, out_dir = t / "in", t / "out"
            make_wav(in_dir / "tone24.wav", dur_s=2.0, amp=0.3, sampwidth=3)

            # Same-dir collision rejected
            r_col = subprocess.run([sys.executable, str(SCRIPTS / "normalize_vo.py"), str(in_dir), str(in_dir), *ff_args()], capture_output=True)
            self.assertNotEqual(r_col.returncode, 0)

            # First normalize succeeds cleanly on 24-bit WAV
            r1 = subprocess.run([sys.executable, str(SCRIPTS / "normalize_vo.py"), str(in_dir), str(out_dir), *ff_args()], capture_output=True, text=True, check=True)
            res = json.loads(r1.stdout)
            self.assertEqual(res["processed"][0]["status"], "normalized")

            # Re-run without --overwrite must fail to protect existing destination
            r_no_ow = subprocess.run([sys.executable, str(SCRIPTS / "normalize_vo.py"), str(in_dir), str(out_dir), *ff_args()], capture_output=True)
            self.assertNotEqual(r_no_ow.returncode, 0)

            # Silent audio fails cleanly by default, skips cleanly with --allow-silent
            sil_in, sil_out = t / "sil_in", t / "sil_out"
            make_wav(sil_in / "silent.wav", dur_s=1.0, amp=0.0)
            r_sil = subprocess.run([sys.executable, str(SCRIPTS / "normalize_vo.py"), str(sil_in), str(sil_out), *ff_args()], capture_output=True)
            self.assertNotEqual(r_sil.returncode, 0)
            r_allow = subprocess.run([sys.executable, str(SCRIPTS / "normalize_vo.py"), str(sil_in), str(sil_out), "--allow-silent", *ff_args()], capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(r_allow.stdout)["processed"][0]["status"], "skipped_silent")

    def test_align_captions_validation_whitespace_srt_vtt_and_lazy_audio(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            wav = t / "vo.wav"
            make_wav(wav, dur_s=2.0, amp=0.25)

            # Case A: ASR-only with missing fallback file path should NOT attempt FFmpeg/WAV read
            asr_only = {
                "fps": 30,
                "sources": {"v1": {"path": str(t / "does_not_exist.wav")}},
                "clauses": [{
                    "source": "v1",
                    "scene_start_frame": 10,
                    "cumulative_overlap_frames": 4,
                    "text": "Quick test.",
                    "asrWords": [
                        {"word": "Quick", "start": 0.1, "end": 0.4},
                        {"word": "test.", "start": 0.45, "end": 0.8},
                    ],
                }],
            }
            m_asr = t / "m_asr.json"
            m_asr.write_text(json.dumps(asr_only), encoding="utf-8")
            out_json, out_srt, out_vtt = t / "cap.json", t / "cap.srt", t / "cap.vtt"
            subprocess.run([sys.executable, str(SCRIPTS / "align_captions.py"), str(m_asr), "--out", str(out_json), "--srt", str(out_srt), "--vtt", str(out_vtt)], check=True)
            caps = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(caps[0]["words"][0]["startFrame"], (10 - 4) + round(0.1 * 30))
            self.assertIn("00:00:00,", out_srt.read_text(encoding="utf-8"))
            self.assertTrue(out_vtt.read_text(encoding="utf-8").startswith("WEBVTT"))

            # Case B: Repeated spaces + very short multi-word clause -> zero empty tokens, non-overlapping frames
            short_manifest = {
                "fps": 30,
                "sources": {"v": {"path": str(wav)}},
                "clauses": [{"source": "v", "scene_start_frame": 0, "t0": 0.2, "t1": 0.35, "text": "One   two    three."}],
            }
            m_short = t / "m_short.json"
            m_short.write_text(json.dumps(short_manifest), encoding="utf-8")
            r_short = subprocess.run([sys.executable, str(SCRIPTS / "align_captions.py"), str(m_short)], capture_output=True, text=True, check=True)
            words = json.loads(r_short.stdout)[0]["words"]
            self.assertTrue(all(w["text"] != "" for w in words))

            # Case C: Reject negative ASR, reversed interval, out-of-duration overrun, negative gf, trimmed out-of-bounds, and out-of-order clauses
            for bad_word in [
                {"word": "Neg", "start": -0.1, "end": 0.3},
                {"word": "Rev", "start": 0.6, "end": 0.4},
                {"word": "Late", "start": 1.8, "end": 4.0},
            ]:
                bad_m = {
                    "fps": 30,
                    "sources": {"v": {"path": str(wav)}},
                    "clauses": [{"source": "v", "scene_start_frame": 0, "text": "Bad", "asrWords": [bad_word]}],
                }
                mb = t / "m_bad.json"
                mb.write_text(json.dumps(bad_m), encoding="utf-8")
                rb = subprocess.run([sys.executable, str(SCRIPTS / "align_captions.py"), str(mb), *ff_args()], capture_output=True)
                self.assertNotEqual(rb.returncode, 0, f"Should have rejected invalid word {bad_word}")

            # Case D: Reject negative global frame offset & words outside trim_before_s / duration_s
            bad_cases = [
                {
                    "fps": 30,
                    "sources": {"v": {"path": str(wav)}},
                    "clauses": [{"source": "v", "scene_start_frame": 4, "cumulative_overlap_frames": 12, "t0": 0.1, "t1": 0.5, "text": "Neg offset"}],
                },
                {
                    "fps": 30,
                    "sources": {"v": {"path": str(wav), "trim_before_s": 0.8, "duration_s": 0.6}},
                    "clauses": [{"source": "v", "scene_start_frame": 0, "text": "Early", "asrWords": [{"word": "Early", "start": 0.4, "end": 0.9}]}],
                },
                {
                    "fps": 30,
                    "sources": {"v": {"path": str(wav), "trim_before_s": 0.8, "duration_s": 0.6}},
                    "clauses": [{"source": "v", "scene_start_frame": 0, "text": "Past trim", "asrWords": [{"word": "Past", "start": 1.0, "end": 1.65}]}],
                },
                {
                    "fps": 30,
                    "sources": {"v": {"path": str(wav)}},
                    "clauses": [
                        {"source": "v", "scene_start_frame": 90, "t0": 0.1, "t1": 0.4, "text": "Second first"},
                        {"source": "v", "scene_start_frame": 10, "t0": 0.1, "t1": 0.4, "text": "First second"},
                    ],
                },
                {
                    "fps": 30,
                    "sources": {"v": {"path": str(wav)}},
                    "clauses": [
                        {"source": "v", "scene_start_frame": 0, "t0": 0.0, "t1": 1.5, "text": "Long first clause"},
                        {"source": "v", "scene_start_frame": 12, "t0": 0.0, "t1": 0.5, "text": "Severe overlap"},
                    ],
                },
            ]
            for idx, payload in enumerate(bad_cases):
                mc = t / f"m_bad_extra_{idx}.json"
                mc.write_text(json.dumps(payload), encoding="utf-8")
                rc = subprocess.run([sys.executable, str(SCRIPTS / "align_captions.py"), str(mc), *ff_args()], capture_output=True)
                self.assertNotEqual(rc.returncode, 0, f"Should have rejected invalid manifest case {idx}")

    def test_verify_render_acceptance_and_projection_math(self) -> None:
        ff = ffmpeg_bin()
        if not ff:
            self.skipTest("FFmpeg unavailable in test environment")
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            vid_ok = t / "ok.mp4"
            make_synthetic_mp4(ff, vid_ok, width=640, height=360, dur_s=1.0, fps=24, with_audio=True)

            # Matching spec passes
            subprocess.run([
                sys.executable, str(SCRIPTS / "verify_render.py"), str(vid_ok), *ff_args(),
                "--expected-width", "640", "--expected-height", "360", "--expected-fps", "24",
                "--expected-frames", "24", "--expected-vcodec", "h264", "--expected-acodec", "aac",
            ], check=True)

            # Wrong width fails exit 1
            r_fail = subprocess.run([
                sys.executable, str(SCRIPTS / "verify_render.py"), str(vid_ok), *ff_args(), "--expected-width", "1280"
            ], capture_output=True)
            self.assertNotEqual(r_fail.returncode, 0)

            # Black frame detector works without FFmpeg blackdetect filter
            vid_black = t / "black.mp4"
            make_synthetic_mp4(ff, vid_black, width=320, height=180, dur_s=1.0, fps=24, with_audio=False, color=(0, 0, 0))
            r_blk = subprocess.run([
                sys.executable, str(SCRIPTS / "verify_render.py"), str(vid_black), *ff_args(),
                "--allow-no-audio", "--check-black-frames", "--max-black-s", "0.5"
            ], capture_output=True, text=True, check=True)
            blk_data = json.loads(r_blk.stdout)
            self.assertGreaterEqual(len(blk_data["black_frame_runs"]), 1)
            self.assertFalse(blk_data["visual_quality_verified"])

        # ViewportFrame aspect projection + SourceMagnifier timeline sync math across landscape/portrait/square
        # Independent expected values (replaces former tautological assertion)
        expected_cases = [
            # (vp_w, vp_h, src_w, src_h, rate, trim_s, parent_offset_f, fps, exp_cover, exp_ox, exp_oy, exp_trim_frames)
            (960, 720, 1440, 900, 1.5, 2.0, 0, 30, 0.8, -96.0, 0.0, 60),
            (960, 720, 1440, 900, 1.5, 2.0, 10, 30, 0.8, -96.0, 0.0, 75),
            (960, 540, 1080, 1920, 0.75, 1.0, 12, 24, 960 / 1080, 0.0, (540 - 1920 * (960 / 1080)) / 2, 33),
            (800, 800, 1920, 1080, 2.0, 0.5, 60, 60, 800 / 1080, (800 - 1920 * (800 / 1080)) / 2, 0.0, 150),
        ]
        for vp_w, vp_h, src_w, src_h, rate, trim_s, parent_off, fps, exp_cover, exp_ox, exp_oy, exp_trim in expected_cases:
            cover = max(vp_w / src_w, vp_h / src_h)
            ox = (vp_w - src_w * cover) / 2
            oy = (vp_h - src_h * cover) / 2
            self.assertAlmostEqual(cover, exp_cover, places=6)
            self.assertAlmostEqual(ox, exp_ox, places=6)
            self.assertAlmostEqual(oy, exp_oy, places=6)
            self.assertAlmostEqual(ox + (src_w / 2) * cover, vp_w / 2, places=6)
            self.assertAlmostEqual(oy + (src_h / 2) * cover, vp_h / 2, places=6)
            # SourceMagnifier inside ViewportFrame shares parent <Sequence> clock; only parentTimelineOffsetFrames advances trimBefore
            eff_trim = round(trim_s * fps) + round(parent_off * rate)
            self.assertEqual(eff_trim, exp_trim)

    def test_verify_render_flashes_pacing_and_color_space(self) -> None:
        ff = ffmpeg_bin()
        if not ff:
            self.skipTest("FFmpeg unavailable in test environment")
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)

            # 1. Every-frame white flash & spike detector (1-frame pure white flash at frame 10)
            flash_colors = [(25, 35, 45)] * 24
            flash_colors[10] = (255, 255, 255)
            vid_flash = t / "flash.mp4"
            make_synthetic_mp4(ff, vid_flash, width=160, height=90, fps=24, with_audio=False, frame_colors=flash_colors, bt709=True)

            # With --fail-on-flashes, MUST fail non-zero and report frame 10 + diagnostic_note
            r_fl_fail = subprocess.run([
                sys.executable, str(SCRIPTS / "verify_render.py"), str(vid_flash), *ff_args(),
                "--allow-no-audio", "--expected-color-space", "bt709", "--check-flashes", "--fail-on-flashes",
            ], capture_output=True, text=True)
            self.assertNotEqual(r_fl_fail.returncode, 0)
            fl_data = json.loads(r_fl_fail.stdout)
            self.assertIn(10, fl_data["flash_audit"]["white_flash_frames"])
            self.assertEqual(fl_data["flash_audit"]["white_flash_count"], 1)
            self.assertFalse(fl_data["flash_audit"]["passed_no_white_flash"])
            self.assertGreaterEqual(fl_data["flash_audit"]["abrupt_spike_count"], 1)
            self.assertIn("WCAG 2.3.1", fl_data["flash_audit"]["diagnostic_note"])

            # High-key all-white video caps reported frame list at 50 while recording exact count
            vid_white = t / "all_white_60f.mp4"
            make_synthetic_mp4(ff, vid_white, width=160, height=90, fps=30, with_audio=False, frame_colors=[(255, 255, 255)] * 60)
            r_wh = subprocess.run([
                sys.executable, str(SCRIPTS / "verify_render.py"), str(vid_white), *ff_args(),
                "--allow-no-audio", "--check-flashes",
            ], capture_output=True, text=True, check=True)
            wh_audit = json.loads(r_wh.stdout)["flash_audit"]
            self.assertEqual(wh_audit["white_flash_count"], 60)
            self.assertEqual(len(wh_audit["white_flash_frames"]), 50)
            self.assertTrue(wh_audit["samples_truncated"])

            # Invalid numeric args rejected cleanly with structured INVALID_ARGUMENT
            for bad_flags in (["--pacing-fps", "0"], ["--pacing-fps", "-2"], ["--static-hold-s", "0"], ["--white-thresh", "300"]):
                r_bad = subprocess.run([
                    sys.executable, str(SCRIPTS / "verify_render.py"), str(vid_flash), *ff_args(),
                    "--allow-no-audio", *bad_flags,
                ], capture_output=True, text=True)
                self.assertNotEqual(r_bad.returncode, 0)
                self.assertIn("INVALID_ARGUMENT", r_bad.stderr)

            # Wrong color space fails cleanly
            r_cs_fail = subprocess.run([
                sys.executable, str(SCRIPTS / "verify_render.py"), str(vid_flash), *ff_args(),
                "--allow-no-audio", "--expected-color-space", "bt2020nc",
            ], capture_output=True, text=True)
            self.assertNotEqual(r_cs_fail.returncode, 0)

            # 2. Visual pacing check: static 3.0s clip flags static hold vs dynamic alternating clip detects major shifts
            vid_static = t / "static_3s.mp4"
            make_synthetic_mp4(ff, vid_static, width=160, height=90, dur_s=3.0, fps=10, with_audio=False, color=(40, 60, 80))
            r_st = subprocess.run([
                sys.executable, str(SCRIPTS / "verify_render.py"), str(vid_static), *ff_args(),
                "--allow-no-audio", "--check-pacing", "--pacing-fps", "2.0", "--static-hold-s", "1.5",
            ], capture_output=True, text=True, check=True)
            st_pac = json.loads(r_st.stdout)["pacing_audit"]
            self.assertGreaterEqual(st_pac["static_hold_count"], 1)
            self.assertGreater(st_pac["static_hold_ratio"], 0.5)

            dyn_colors = [(20, 40, 60) if (i // 10) % 2 == 0 else (210, 190, 150) for i in range(30)]
            vid_dyn = t / "dyn_3s.mp4"
            make_synthetic_mp4(ff, vid_dyn, width=160, height=90, fps=10, with_audio=False, frame_colors=dyn_colors)
            r_dy = subprocess.run([
                sys.executable, str(SCRIPTS / "verify_render.py"), str(vid_dyn), *ff_args(),
                "--allow-no-audio", "--check-pacing", "--pacing-fps", "2.0", "--static-hold-s", "1.5",
            ], capture_output=True, text=True, check=True)
            dy_pac = json.loads(r_dy.stdout)["pacing_audit"]
            self.assertGreaterEqual(dy_pac["major_shifts"], 2)
            self.assertEqual(dy_pac["static_hold_count"], 0)
            self.assertIn("not a measure of creative quality", dy_pac["diagnostic_note"])

    def test_normalize_vo_pause_capping_and_tempo_guards(self) -> None:
        ff = ffmpeg_bin()
        if not ff:
            self.skipTest("FFmpeg unavailable in test environment")

        def _run_vo(label: str, vo_args: list[str], *, check: bool = False) -> subprocess.CompletedProcess[str]:
            cmd = [sys.executable, str(SCRIPTS / "normalize_vo.py"), *vo_args, "--timeout", "30"]
            t0 = time.monotonic()
            try:
                return subprocess.run(cmd, capture_output=True, text=True, check=check, timeout=45)
            except subprocess.TimeoutExpired as exc:
                elapsed = time.monotonic() - t0
                out_tail = (exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""))[-300:]
                err_tail = (exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or ""))[-300:]
                self.fail(
                    f"normalize_vo step '{label}' timed out after {elapsed:.2f}s (ffmpeg={ff}); "
                    f"stdout_tail={out_tail!r} stderr_tail={err_tail!r}"
                )

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            in_dir, out_dir = t / "in_gap", t / "out_gap"
            make_gapped_wav(in_dir / "gapped.wav")

            # Internal pause capping trims 1.1s internal silence to ~0.25s cleanly without clipping
            r_cap = _run_vo("pause_cap", [
                str(in_dir), str(out_dir), *ff_args(), "--max-internal-pause", "0.25",
            ], check=True)
            proc = json.loads(r_cap.stdout)["processed"][0]
            self.assertEqual(proc["status"], "normalized")
            self.assertGreaterEqual(proc["pause_capping"]["pauses_capped"], 1)
            self.assertLess(proc["duration_s"], 1.75)
            self.assertEqual(proc["clipped_samples"], 0)

            # No-op pause cap (threshold larger than gap) and tempo=1.0 should not emit pacing_note
            r_noop = _run_vo("noop_pause_cap", [
                str(in_dir), str(t / "out_noop"), *ff_args(), "--max-internal-pause", "2.0", "--tempo", "1.0",
            ], check=True)
            noop_proc = json.loads(r_noop.stdout)["processed"][0]
            self.assertEqual(noop_proc["pause_capping"]["pauses_capped"], 0)
            self.assertNotIn("pacing_note", noop_proc)

            # Out-of-bounds tempo (1.8x) MUST fail with INVALID_ARGUMENT
            r_bad_tempo = _run_vo("bad_tempo_1_8", [
                str(in_dir), str(t / "out_bad_t"), *ff_args(), "--tempo", "1.8",
            ])
            self.assertNotEqual(r_bad_tempo.returncode, 0)
            self.assertIn("INVALID_ARGUMENT", r_bad_tempo.stderr)

            # Valid tempo (1.15x) either succeeds when librubberband is built in or fails cleanly with MISSING_FILTER
            r_t = _run_vo("tempo_1_15", [
                str(in_dir), str(t / "out_tempo"), *ff_args(), "--tempo", "1.15",
            ])
            if r_t.returncode == 0:
                t_proc = json.loads(r_t.stdout)["processed"][0]
                self.assertEqual(t_proc["tempo"], 1.15)
                self.assertLess(t_proc["duration_s"], 2.15)
            else:
                self.assertIn("MISSING_FILTER", r_t.stderr)

    def test_align_captions_asr_prompt_flag_accepted(self) -> None:
        r = subprocess.run([
            sys.executable, str(SCRIPTS / "align_captions.py"),
            "--transcribe-tool", "faster-whisper",
            "--asr-prompt", "HiGHS, AWS Lambda, telemetry",
        ], capture_output=True, text=True)
        # Missing --asr-audio yields structured MISSING_ASR_AUDIO (proves --asr-prompt parsed cleanly)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("MISSING_ASR_AUDIO", r.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            empty_wav = Path(tmp) / "empty.wav"
            empty_wav.write_bytes(b"")
            r_empty = subprocess.run([
                sys.executable, str(SCRIPTS / "align_captions.py"),
                "--transcribe-tool", "faster-whisper",
                "--asr-audio", str(empty_wav),
            ], capture_output=True, text=True)
            self.assertNotEqual(r_empty.returncode, 0)
            self.assertIn("EMPTY_ASR_AUDIO", r_empty.stderr)

    def test_wp005_f001_source_magnifier_no_startframe_double_count(self) -> None:
        """F-001 static guard (paired with real pixel-sync Remotion still check in run_remotion_qa.py)."""
        src = (SKILL_ROOT / "assets" / "remotion-primitives" / "SourceMagnifier.tsx").read_text(encoding="utf-8")
        # Must NOT add startFrame into effectiveTrimFrames when <Video> shares the parent <Sequence> clock
        self.assertNotIn("startFrame + parentTimelineOffsetFrames", src)

    def test_wp005_f002_align_captions_trimmed_source_rms_envelope(self) -> None:
        """F-002: Trimmed source RMS envelope must index relative to trim_before_s, not source 0.0s."""
        if not ffmpeg_bin():
            self.skipTest("FFmpeg unavailable in test environment")
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            wav = t / "late_speech.wav"
            sr = 16000
            total_n = int(6.0 * sr)
            frames = bytearray()
            # Silence 0..5.4s, loud tone ONLY in 5.4..6.0s; trimmed slice is [4.0, 6.0]
            for i in range(total_n):
                sec = i / sr
                val = 0.45 * math.sin(2 * math.pi * 240.0 * sec) if sec >= 5.4 else 0.0
                frames.extend(struct.pack("<h", int(val * 32767)))
            with wave.open(str(wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(bytes(frames))

            manifest = {
                "fps": 30,
                "sources": {"v": {"path": str(wav), "trim_before_s": 4.0, "duration_s": 2.0}},
                "clauses": [{"source": "v", "scene_start_frame": 0, "t0": 4.0, "t1": 6.0, "text": "One Two"}],
            }
            mf = t / "m_trim.json"
            mf.write_text(json.dumps(manifest), encoding="utf-8")
            r = subprocess.run([sys.executable, str(SCRIPTS / "align_captions.py"), str(mf), *ff_args()], capture_output=True, text=True, check=True)
            words = json.loads(r.stdout)[0]["words"]
            # Uniform buggy fallback splits at midpoint frame 30 (5.0s); true shifted envelope splits near frame ~44 (5.45s)
            self.assertGreater(words[1]["startFrame"], 38, f"Expected RMS shift > 38, got {words}")

    def test_wp005_f003_verify_render_silent_audio_fails_lufs_bounds(self) -> None:
        """F-003: Silent audio (-inf LUFS) must fail --lufs-min unless --allow-silent-audio is explicit."""
        ff = ffmpeg_bin()
        if not ff:
            self.skipTest("FFmpeg unavailable in test environment")
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            sil_wav = t / "sil.wav"
            make_wav(sil_wav, dur_s=1.2, amp=0.0, sr=48000)
            mp4 = t / "silent_audio.mp4"
            pipe = b"".join(make_solid_png_bytes(160, 90, (40, 60, 80)) for _ in range(29))
            subprocess.run(
                [ff, "-y", "-v", "error", "-f", "image2pipe", "-c:v", "png", "-framerate", "24", "-i", "pipe:0",
                 "-i", str(sil_wav), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(mp4)],
                input=pipe, check=True,
            )
            r_fail = subprocess.run([
                sys.executable, str(SCRIPTS / "verify_render.py"), str(mp4), *ff_args(),
                "--measure-loudness", "--lufs-min", "-18", "--lufs-max", "-13", "--max-tp", "-1.0",
            ], capture_output=True, text=True)
            self.assertNotEqual(r_fail.returncode, 0, "Silent audio must NOT pass --lufs-min")
            data = json.loads(r_fail.stdout)
            self.assertFalse(data["ok"])
            self.assertTrue(any("silent" in f.lower() or "non-finite" in f.lower() for f in data["failures"]))

            # Explicit opt-in --allow-silent-audio allows pass with warning
            r_opt = subprocess.run([
                sys.executable, str(SCRIPTS / "verify_render.py"), str(mp4), *ff_args(),
                "--measure-loudness", "--lufs-min", "-18", "--allow-silent-audio",
            ], capture_output=True, text=True)
            self.assertEqual(r_opt.returncode, 0, r_opt.stdout + r_opt.stderr)

    def test_wp005_f004_verify_render_pcm_odd_chunks_riff_and_rc(self) -> None:
        """F-004: PCM clipping scanner must parse RIFF chunks properly, carry odd bytes, and check FFmpeg exit code."""
        sys.path.insert(0, str(SCRIPTS))
        import importlib
        vr = importlib.import_module("verify_render")
        self.assertTrue(hasattr(vr, "count_clipped_from_wav_stream"), "Missing testable RIFF PCM stream parser")

        # Build valid WAV with a LIST metadata chunk containing decoy ASCII 'data' + clipped bytes BEFORE real data chunk
        decoy_payload = b"INFOdata\x00\x00\x00\x00\xff\x7f\xff\x7f\x00"  # odd length 17 -> requires 1 pad byte in RIFF!
        decoy_chunk = b"LIST" + struct.pack("<I", len(decoy_payload)) + decoy_payload + b"\x00"
        fmt_payload = struct.pack("<HHIIHH", 1, 1, 48000, 96000, 2, 16)
        fmt_chunk = b"fmt " + struct.pack("<I", len(fmt_payload)) + fmt_payload
        # Real PCM: 20 samples of +1000 plus exactly 2 clipped samples (+32767, -32768)
        real_samples = [1000] * 10 + [32767, -32768] + [1000] * 10
        pcm_body = struct.pack(f"<{len(real_samples)}h", *real_samples)
        data_chunk = b"data" + struct.pack("<I", len(pcm_body)) + pcm_body
        riff_body = b"WAVE" + fmt_chunk + decoy_chunk + data_chunk
        wav_bytes = b"RIFF" + struct.pack("<I", len(riff_body)) + riff_body

        class OddSplitStream:
            def __init__(self, raw: bytes):
                self.raw = raw
                self.pos = 0
                self.steps = [7, 13, 19, 11, 5, 3, 7, 1024]
                self.i = 0
            def read(self, _n: int = 65536) -> bytes:
                if self.pos >= len(self.raw):
                    return b""
                step = self.steps[self.i] if self.i < len(self.steps) else 65536
                self.i += 1
                out = self.raw[self.pos:self.pos + step]
                self.pos += step
                return out

        clipped = vr.count_clipped_from_wav_stream(OddSplitStream(wav_bytes))
        self.assertEqual(clipped, 2, f"Expected exactly 2 clipped samples despite odd chunks & decoy metadata, got {clipped}")

        # Failing FFmpeg decode must raise RuntimeError rather than silently returning 0
        ff = ffmpeg_bin()
        if ff:
            with tempfile.TemporaryDirectory() as tmp:
                bad = Path(tmp) / "not_audio.mp4"
                bad.write_bytes(b"corrupted garbage")
                with self.assertRaises(RuntimeError):
                    vr.count_pcm_clipped_samples(ff, bad)

    def test_wp005_f005_normalize_vo_short_clip_and_low_memory_fade(self) -> None:
        """F-005: <400ms loud clip normalizes cleanly via short_clip_rms_fallback; fade uses low heap with exact samples."""
        if not ffmpeg_bin():
            self.skipTest("FFmpeg unavailable in test environment")
        import importlib
        import tracemalloc
        sys.path.insert(0, str(SCRIPTS))
        nv = importlib.import_module("normalize_vo")

        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            # 1. Short 0.35s loud clip (active 0.05..0.30s = 250ms < 400ms ITU-R BS.1770 gate)
            s_in, s_out = t / "short_in", t / "short_out"
            s_in.mkdir(parents=True, exist_ok=True)
            sr_s = 48000
            n_s = int(0.35 * sr_s)
            short_buf = bytearray()
            for i in range(n_s):
                sec = i / sr_s
                val = 0.30 * math.sin(2 * math.pi * 260.0 * sec) if (0.05 <= sec <= 0.30) else 0.0
                short_buf.extend(struct.pack("<h", int(val * 32767)))
            with wave.open(str(s_in / "yes.wav"), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr_s)
                wf.writeframes(bytes(short_buf))
            r_s = subprocess.run(
                [sys.executable, str(SCRIPTS / "normalize_vo.py"), str(s_in), str(s_out), *ff_args()],
                capture_output=True, text=True,
            )
            self.assertEqual(r_s.returncode, 0, r_s.stderr)
            item = json.loads(r_s.stdout)["processed"][0]
            self.assertEqual(item["status"], "normalized")
            self.assertEqual(item["normalization_mode"], "short_clip_rms_fallback")
            self.assertFalse(item["standards_compliant_lufs"])
            self.assertIsNone(item["out_lufs"])
            self.assertEqual(item["lufs_measurement_status"], "unavailable_short_clip_rms_fallback")
            self.assertEqual(item["clipped_samples"], 0)

            # 2. Streaming fade correctness across chunk boundaries (65535, 65536, 65537 frames), channels (1, 2), sample rates (16k, 44.1k, 48k)
            for n_frames, sr_c, ch_c in [(800, 16000, 1), (65535, 44100, 1), (65536, 48000, 2), (65537, 48000, 2)]:
                wp = t / f"chunk_{n_frames}_{sr_c}_{ch_c}.wav"
                import array as _arr
                buf = _arr.array("h")
                for i in range(n_frames):
                    val = int(0.3 * math.sin(2 * math.pi * 220.0 * (i / sr_c)) * 32767)
                    for _ in range(ch_c):
                        buf.append(val)
                if sys.byteorder != "little":
                    buf.byteswap()
                with wave.open(str(wp), "wb") as wf:
                    wf.setnchannels(ch_c)
                    wf.setsampwidth(2)
                    wf.setframerate(sr_c)
                    wf.writeframes(buf.tobytes())
                st_c = nv.apply_micro_fades_and_stats(wp, fade_in_s=0.012, fade_out_s=0.04)
                self.assertEqual(st_c["channels"], ch_c)
                self.assertEqual(st_c["sample_rate"], sr_c)
                self.assertEqual(st_c["clipped_samples"], 0)
                with wave.open(str(wp), "rb") as wf:
                    self.assertEqual(wf.getnframes(), n_frames)
                    raw_c = wf.readframes(n_frames)
                # First and last frame faded to 0 across all channels
                self.assertEqual(struct.unpack(f"<{ch_c}h", raw_c[:ch_c * 2]), tuple([0] * ch_c))
                self.assertEqual(struct.unpack(f"<{ch_c}h", raw_c[-ch_c * 2:]), tuple([0] * ch_c))

            # 3. Low-memory peak heap (< 25 MB on 10s stereo 48kHz WAV) + sample-level exact fade verification
            w_path = t / "stereo10.wav"
            make_wav(w_path, dur_s=10.0, freq=220.0, amp=0.25, sr=48000, channels=2)
            with wave.open(str(w_path), "rb") as wf:
                orig_raw = wf.readframes(wf.getnframes())
            orig_first_10 = struct.unpack("<20h", orig_raw[:40])
            orig_mid = struct.unpack("<2h", orig_raw[48000 * 4:48000 * 4 + 4])

            tracemalloc.start()
            stats = nv.apply_micro_fades_and_stats(w_path, fade_in_s=0.012, fade_out_s=0.04)
            _, peak_bytes = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            self.assertLess(peak_bytes / (1024 * 1024), 25.0, f"Peak Python heap too high: {peak_bytes / (1024 * 1024):.1f} MB")
            self.assertEqual(stats["channels"], 2)
            with wave.open(str(w_path), "rb") as wf:
                new_raw = wf.readframes(wf.getnframes())
            # Frame 0 must be faded to 0; mid frame must be bit-exact untouched; last frame must be faded to 0
            self.assertEqual(struct.unpack("<2h", new_raw[:4]), (0, 0))
            fi_frames = int(0.012 * 48000)
            f5_exp = tuple(int(orig_first_10[10 + c] * (5 / fi_frames)) for c in range(2))
            self.assertEqual(struct.unpack("<2h", new_raw[20:24]), f5_exp)
            self.assertEqual(struct.unpack("<2h", new_raw[48000 * 4:48000 * 4 + 4]), orig_mid)
            self.assertEqual(struct.unpack("<2h", new_raw[-4:]), (0, 0))

    def test_wp005_f006_subprocess_timeout_enforcement_and_cleanup(self) -> None:
        """F-006: Scripts must accept --timeout, reject negative values, and terminate hung FFmpeg cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            # Negative timeout AND unapproved --timeout 0 rejected cleanly across scripts
            dummy = t / "dummy.mp4"
            dummy.write_bytes(b"1234")
            for bad_t in ("-5", "0"):
                for script_name, extra in [
                    ("inspect_media.py", [str(dummy), "--timeout", bad_t]),
                    ("verify_render.py", [str(dummy), "--timeout", bad_t]),
                    ("normalize_vo.py", [str(t), str(t / "o"), "--timeout", bad_t]),
                    ("align_captions.py", [str(dummy), "--timeout", bad_t]),
                ]:
                    r = subprocess.run([sys.executable, str(SCRIPTS / script_name), *extra], capture_output=True, text=True)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn("INVALID_ARGUMENT", r.stderr, f"{script_name} did not reject --timeout {bad_t} cleanly: {r.stderr}")

            # Spawned child + descendant cleanup + blocked-pipe stdout flood + nonzero exit checks
            import importlib
            import time
            sys.path.insert(0, str(SCRIPTS))
            im = importlib.import_module("inspect_media")
            self.assertTrue(hasattr(im, "run_cmd_with_timeout"), "Missing timeout-enforced subprocess helper")

            pid_file = t / "grandchild.pid"
            parent_script = t / "spawn_tree.py"
            parent_script.write_text(
                "import pathlib, subprocess, sys, time\n"
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                f"pathlib.Path({str(pid_file)!r}).write_text(str(p.pid), encoding='utf-8')\n"
                "sys.stdout.write('X' * 262144)\n"
                "sys.stdout.flush()\n"
                "time.sleep(60)\n",
                encoding="utf-8",
            )
            t0 = time.perf_counter()
            with self.assertRaises(TimeoutError):
                im.run_cmd_with_timeout([sys.executable, str(parent_script)], timeout_s=0.9)
            elapsed = time.perf_counter() - t0
            self.assertLess(elapsed, 6.0, f"Hung process tree with flooded pipe not terminated promptly ({elapsed:.2f}s)")
            if pid_file.exists():
                gc_pid = int(pid_file.read_text(encoding="utf-8").strip())
                # Verify grandchild PID is also dead after process-tree cleanup
                time.sleep(0.25)
                if os.name == "nt":
                    chk = subprocess.run(["tasklist", "/FI", f"PID eq {gc_pid}"], capture_output=True, text=True)
                    self.assertNotIn(str(gc_pid), chk.stdout, f"Grandchild PID {gc_pid} survived process-tree kill!")
                else:
                    with self.assertRaises(ProcessLookupError):
                        os.kill(gc_pid, 0)

            # Nonzero exit code preserved cleanly
            r_nz = im.run_cmd_with_timeout([sys.executable, "-c", "import sys; sys.stderr.write('boom'); sys.exit(7)"], timeout_s=5.0)
            self.assertEqual(r_nz.returncode, 7)
            self.assertIn("boom", r_nz.stderr)

    def test_wp005_f007_align_captions_removes_broken_whisperx_choice(self) -> None:
        """F-007: Unsupported whisperx must not be advertised as an implemented --transcribe-tool choice."""
        r_help = subprocess.run([sys.executable, str(SCRIPTS / "align_captions.py"), "--help"], capture_output=True, text=True, check=True)
        self.assertNotIn("{faster-whisper,whisperx,whisper-cpp}", r_help.stdout)
        r_wx = subprocess.run(
            [sys.executable, str(SCRIPTS / "align_captions.py"), "--transcribe-tool", "whisperx"],
            capture_output=True, text=True,
        )
        self.assertEqual(r_wx.returncode, 2, f"Expected argparse invalid choice exit 2, got {r_wx.returncode}: {r_wx.stderr}")


if __name__ == "__main__":
    unittest.main()
